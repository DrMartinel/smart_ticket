"""
Model clients (ADR-0007, ADR-0009, ADR-0015). Each client owns its server's
protocol: the request format and the validated reply shape (`dtos.py`).
The providers that call them own the task's rules (vector width, PII-safe
errors, ordering).

- `VLLMClient` (on `HttpClient`, httpx): one self-hosted vLLM server, with
  `embed()`, `rerank()` and `complete_json()`. `embed`, `rerank` and `ner`.
- `JevClient` (on `HttpClient`): TypeSafe's hosted Jev, `ask()` (one
  yes/no question) and `choose()` (one choice question). `jev`.
- `ChatClient`: the triage chat model through LangChain (whose OpenAI SDK
  runs on httpx2), for `chat` and `draft`. `ChatClient.for_provider` builds it.
- `ChatClient.deepseek_model()` / `ChatClient.on_deepseek()`: DeepSeek's hosted API (ADR-0019)
  on the `CLOUD_*` settings, for whichever job's provider names `deepseek`
  and for the offline entity_graph build (ADR-0018).

No retries anywhere, SDK ones included (`max_retries=0`): a failed call goes
straight to HITL. Every client is built at import and opens no socket until
its first call.
"""

from __future__ import annotations

import json
import logging
from functools import cached_property
from typing import TYPE_CHECKING, Any, NamedTuple

import httpx
import httpx2
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from ai_engine.core.config import settings
from ai_engine.core.providers import spend
from ai_engine.core.providers.dtos import (
    ChatReply,
    ChatRequest,
    EmbeddingsReply,
    EmbeddingsRequest,
    JevAnswer,
    JevChoiceAnswer,
    JevNoulAnswer,
    JevReply,
    JevRequest,
    JevUsage,
    JsonSchema,
    Message,
    RerankReply,
    RerankRequest,
    ResponseFormat,
)

if TYPE_CHECKING:
    from langchain_openai import ChatOpenAI

logger = logging.getLogger(__name__)


class AllLLMDownError(Exception):
    """The chat call failed, for any reason → HITL as `all_llm_down`."""


class BlankReplyError(AllLLMDownError):
    """The model answered with no text, with what the call used."""

    def __init__(
        self,
        message: str,
        *,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
        model: str = "",
    ):
        super().__init__(message)
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out
        self.cost_usd = cost_usd
        self.model = model


class LLMResult(BaseModel):
    """Validated, so a malformed reply fails in the client, not in infer."""

    model_config = ConfigDict(frozen=True)

    text: str
    tokens_in: int
    tokens_out: int
    model: str
    cost_usd: float


# The response_format that makes an OpenAI-compatible provider emit a bare
# JSON object. infer.py does `json.loads(result.text)`, so losing this does
# not fail loudly — it just raises the HITL rate as prose stops parsing.
_JSON_OBJECT = {"type": "json_object"}


class TokenRate(NamedTuple):
    """A model's price in USD per million tokens."""

    input_usd: float
    output_usd: float

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self.input_usd + tokens_out * self.output_usd) / 1_000_000


SELF_HOSTED = TokenRate(0.0, 0.0)


def cloud_rate() -> TokenRate:
    """The price of `CLOUD_MODEL`."""
    return TokenRate(settings.cloud_input_cost_per_1m_usd, settings.cloud_output_cost_per_1m_usd)


def _split_timeout(http_module: Any) -> Any:
    """Short connect, long read: an unreachable server fails fast, a cold
    model load still gets time. Takes the module because the OpenAI SDK runs
    on httpx2, whose Timeout is its own class."""
    return http_module.Timeout(
        settings.model_timeout_sec, connect=settings.model_connect_timeout_sec
    )


class HttpClient:
    """JSON POSTs to one server, the transport under `VLLMClient` and
    `JevClient`. `api_key`, when set, goes as a bearer token. The connection
    opens on the first request and is reused after."""

    def __init__(self, *, base_url: str, api_key: SecretStr | None = None) -> None:
        self.base_url = base_url
        self.api_key = api_key

    def request(self, path: str, payload: BaseModel) -> Any:
        """POST `payload` as JSON to `path`; raises on any failure, a 429
        included."""
        response = self._http.post(path, json=payload.model_dump(by_alias=True))
        response.raise_for_status()
        return response.json()

    @cached_property
    def _http(self) -> httpx.Client:
        headers = {}
        if self.api_key is not None:
            headers["Authorization"] = f"Bearer {self.api_key.get_secret_value()}"
        return httpx.Client(base_url=self.base_url, headers=headers, timeout=_split_timeout(httpx))


class VLLMClient(HttpClient):
    """One self-hosted vLLM server serving `model`, and the request and
    reply format of each endpoint vLLM serves. Every reply is validated
    here; a malformed one raises `ValueError`, never a default."""

    def __init__(self, *, base_url: str, model: str) -> None:
        super().__init__(base_url=base_url)
        self.model = model

    def embed(self, text: str) -> list[float]:
        """`/embeddings`: one vector for one input."""
        body = self.request("/embeddings", EmbeddingsRequest(model=self.model, input=text))
        try:
            return EmbeddingsReply.model_validate(body).data[0].embedding
        except ValidationError as e:
            raise ValueError(f"unusable embeddings reply: {body!r}") from e

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """`/rerank` (Cohere-style): one score per document, in INPUT order.
        No request for no documents."""
        if not documents:
            return []
        body = self.request(
            "/rerank", RerankRequest(model=self.model, query=query, documents=documents)
        )
        try:
            results = RerankReply.model_validate(body).results
        except ValidationError as e:
            raise ValueError(f"unusable rerank reply: {body!r}") from e
        by_index = {r.index: r.relevance_score for r in results}
        expected = len(documents)
        if len(results) != expected or sorted(by_index) != list(range(expected)):
            raise ValueError(
                f"rerank returned indices {sorted(by_index)}, expected 0..{expected - 1}"
            )
        return [by_index[i] for i in range(expected)]

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        schema_name: str,
        schema: dict[str, Any],
        temperature: float,
    ) -> Any:
        """`/chat/completions` constrained to a JSON Schema; returns the
        parsed JSON. Errors never quote the reply: for PII NER, the reply
        IS the PII."""
        payload = ChatRequest(
            model=self.model,
            messages=[
                Message(role="system", content=system_prompt),
                Message(role="user", content=user_prompt),
            ],
            response_format=ResponseFormat(json_schema=JsonSchema(name=schema_name, schema=schema)),
            temperature=temperature,
        )
        body = self.request("/chat/completions", payload)
        try:
            content = ChatReply.model_validate(body).choices[0].message.content
            return json.loads(content)
        except (ValidationError, ValueError):
            raise ValueError("unusable chat reply") from None


class JevClient(HttpClient):
    """TypeSafe's hosted System One API, where Jev runs (ADR-0015). It
    leaves the deployment: only masked ticket text and KB text may go
    through it."""

    def __init__(self, *, base_url: str, api_key: SecretStr | None, model: str) -> None:
        super().__init__(base_url=base_url, api_key=api_key)
        self.model = model

    def ask(self, state: dict[str, Any], question_id: str, question: dict[str, Any]) -> float:
        """One yes/no question: the probability that it is true."""
        answer = self._answers(state, {question_id: question})[question_id]
        if not isinstance(answer, JevNoulAnswer):
            raise ValueError(f"Jev answered a yes/no question otherwise: {answer!r}")
        return answer.noul

    def ask_many(
        self, state: dict[str, Any], questions: dict[str, dict[str, Any]]
    ) -> dict[str, float]:
        """Batch multiple yes/no (`noul`) questions in a single `POST /systemone` request."""
        if not questions:
            return {}
        answers = self._answers(state, questions)
        out: dict[str, float] = {}
        for qid, answer in answers.items():
            if not isinstance(answer, JevNoulAnswer):
                raise ValueError(f"Jev answered yes/no question {qid!r} otherwise: {answer!r}")
            out[qid] = answer.noul
        return out

    def choose(
        self, state: dict[str, Any], question_id: str, question: dict[str, Any]
    ) -> JevChoice:
        """One choice question. Raises when the choice, or the options the
        probabilities are given for, are not the question's options."""
        answer = self._answers(state, {question_id: question})[question_id]
        if not isinstance(answer, JevChoiceAnswer):
            raise ValueError(f"Jev answered a choice question otherwise: {answer!r}")
        if answer.choice not in question["criteria"]:
            raise ValueError(f"Jev chose {answer.choice!r}, not an option of {question_id!r}")
        if set(answer.probabilities) != set(question["criteria"]):
            raise ValueError(f"Jev's probabilities are not {question_id!r}'s options: {answer!r}")
        return JevChoice(
            choice=answer.choice,
            confidence=answer.confidence,
            probabilities=answer.probabilities,
        )

    def _answers(self, state: dict[str, Any], questions: dict[str, Any]) -> dict[str, JevAnswer]:
        body = self.request(
            "/systemone", JevRequest(model=self.model, state=state, questions=questions)
        )
        try:
            reply = JevReply.model_validate(body)
        except ValidationError as e:
            raise ValueError(f"unusable Jev reply: {body!r}") from e
        try:
            tokens = JevUsage.model_validate(reply.usage).input_tokens
            spend.record(tokens * settings.jev_input_cost_per_1m_usd / 1_000_000)
        except ValidationError:
            logger.warning("Jev's reply has no usable usage: its cost is not counted")
        if reply.model != self.model:
            raise ValueError(f"Jev answered as {reply.model!r}, expected {self.model!r}")
        if set(reply.answers) != set(questions):
            raise ValueError(f"unusable Jev reply: {body!r}")
        return reply.answers


class JevChoice(NamedTuple):
    """A choice question's answer, as callers use it."""

    choice: str
    confidence: float
    probabilities: dict[str, float]


class ChatClient:
    """The triage chat model (InferNode), on whichever provider
    `chat_client_provider` selects: see `for_provider`.

    `constrains_schema`: whether the server decodes against a JSON Schema
    (vLLM's guided decoding). Where it does, a reply can only take the
    caller's shape; elsewhere the client asks for plain JSON, and the caller
    validates the reply either way."""

    def __init__(
        self,
        *,
        model: str,
        chat_model: BaseChatModel,
        rate: TokenRate,
        constrains_schema: bool,
    ) -> None:
        self.model = model
        self.chat_model = chat_model
        self.rate = rate
        self.constrains_schema = constrains_schema

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        schema_name: str,
        schema: dict[str, Any],
        temperature: float | None = None,
    ) -> LLMResult:
        """One call, no retry, its reply decoded against `schema` where the
        server can. Any failure raises `AllLLMDownError`; a blank reply raises
        its subclass `BlankReplyError`."""
        constrained: dict[str, Any] = {}
        if temperature is not None:
            constrained["temperature"] = temperature
        if self.constrains_schema:
            constrained["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": schema},
            }
        try:
            message = self.chat_model.invoke(
                [SystemMessage(system_prompt), HumanMessage(user_prompt)], **constrained
            )
            text = message.content
            usage = message.usage_metadata
            tokens_in = usage["input_tokens"] if usage else 0
            tokens_out = usage["output_tokens"] if usage else 0
            cost_usd = self.rate.cost(tokens_in, tokens_out)
            if not isinstance(text, str) or not text.strip():
                raise BlankReplyError(
                    f"LLM returned unusable content: {text!r}",
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    cost_usd=cost_usd,
                    model=self.model,
                )

            return LLMResult(
                text=text,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                model=self.model,
                cost_usd=cost_usd,
            )
        except BlankReplyError as e:
            logger.warning("LLM call failed: %s", e)
            raise
        except Exception as e:
            logger.warning("LLM call failed: %s", e)
            raise AllLLMDownError(str(e)) from e

    @classmethod
    def on_vllm(cls, *, model: str, base_url: str) -> ChatClient:
        """Chat on a self-hosted vLLM server: JSON replies, Qwen's thinking off,
        SDK retries off, billed as free."""
        from langchain_openai import ChatOpenAI

        return cls(
            model=model,
            chat_model=ChatOpenAI(
                model=model,
                api_key=SecretStr("EMPTY"),
                base_url=base_url,
                model_kwargs={"response_format": _JSON_OBJECT},
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
                timeout=_split_timeout(httpx2),
                max_retries=0,
            ),
            rate=SELF_HOSTED,
            constrains_schema=True,
        )

    @classmethod
    def on_openai(cls) -> ChatClient:
        """Chat on OpenAI's cloud API: JSON replies, SDK retries off, output
        capped. A missing key or model fails the boot."""
        from langchain_openai import ChatOpenAI

        if not settings.cloud_api_key:
            raise ValueError("openai chat requires CLOUD_API_KEY")
        if not settings.cloud_model:
            raise ValueError("openai chat requires CLOUD_MODEL")
        return cls(
            model=settings.cloud_model,
            chat_model=ChatOpenAI(
                model=settings.cloud_model,
                api_key=SecretStr(settings.cloud_api_key),
                base_url=settings.cloud_base_url,
                model_kwargs={"response_format": _JSON_OBJECT},
                max_completion_tokens=settings.cloud_max_output_tokens,
                timeout=_split_timeout(httpx2),
                max_retries=0,
            ),
            rate=cloud_rate(),
            # OpenAI's json_schema mode takes only a strict subset of JSON Schema
            # (every property required, no oneOf), which the proposal union isn't.
            # Plain JSON mode, and infer.py's validation catches the rest.
            constrains_schema=False,
        )

    @classmethod
    def on_deepseek(cls) -> ChatClient:
        """Builds a chat client on DeepSeek (ADR-0019)."""
        chat_model = cls.deepseek_model(json_mode=True)
        return cls(
            model=chat_model.model_name,
            chat_model=chat_model,
            rate=cloud_rate(),
            constrains_schema=False,
        )

    @classmethod
    def for_provider(cls, provider: str) -> ChatClient:
        """Builds the chat client for `provider`."""
        match provider:
            case "openai":
                return cls.on_openai()
            case "vllm":
                return cls.on_vllm(model=settings.chat_model, base_url=settings.chat_base_url)
            case "deepseek":
                return cls.on_deepseek()
        raise ValueError(f"unknown chat provider {provider!r}")

    @staticmethod
    def deepseek_model(*, json_mode: bool, temperature: float | None = None) -> ChatOpenAI:
        """Builds a chat model on DeepSeek's API from the `CLOUD_*` settings (ADR-0019)."""
        from langchain_openai import ChatOpenAI

        if not settings.cloud_api_key or not settings.cloud_model or not settings.cloud_base_url:
            raise ValueError("deepseek chat requires CLOUD_API_KEY, CLOUD_MODEL and CLOUD_BASE_URL")
        return ChatOpenAI(
            model=settings.cloud_model,
            api_key=SecretStr(settings.cloud_api_key),
            base_url=settings.cloud_base_url,
            model_kwargs={"response_format": _JSON_OBJECT} if json_mode else {},
            extra_body={"thinking": {"type": "disabled"}},
            max_completion_tokens=settings.cloud_max_output_tokens,
            temperature=temperature,
            timeout=_split_timeout(httpx2),
            max_retries=0,
        )


# --- Clients, built at import (no I/O) ----------------------------------------

embed = VLLMClient(base_url=settings.embed_base_url, model=settings.embed_model)
rerank = VLLMClient(base_url=settings.rerank_base_url, model=settings.reranker_model)
ner = VLLMClient(base_url=settings.chat_base_url, model=settings.chat_model)
jev = JevClient(
    base_url=settings.jev_base_url, api_key=settings.jev_api_key, model=settings.jev_model
)


# The proposal's model (InferNode) and the drafted answer's (DraftAnswerNode, ADR-0021).
chat = ChatClient.for_provider(settings.chat_client_provider)
draft = ChatClient.for_provider(settings.draft_client_provider)
# The F15 agent's model (ChooseActionNode).
agent = ChatClient.for_provider(settings.agent_client_provider)
# The catch-up brief's model (F21).
brief = ChatClient.for_provider(settings.brief_client_provider)
# The reply draft's model (F22).
reply_draft = ChatClient.for_provider(settings.reply_draft_client_provider)
# The offline loop's plan drafter (F23).
plan_draft = ChatClient.for_provider(settings.plan_draft_client_provider)
