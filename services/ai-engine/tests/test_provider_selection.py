"""
Provider selection tests. These are about failure modes at startup, not about which
provider is "right" — the point is that a misconfiguration is loud.
"""

from __future__ import annotations

import pytest
from langchain_openai import ChatOpenAI
from pydantic import SecretStr, ValidationError

from ai_engine.core.config import Settings, settings
from ai_engine.core.providers.clients import (
    DEEPSEEK_COST_PER_1K_TOKENS,
    OPENAI_COST_PER_1K_TOKENS,
    VLLM_COST_PER_1K_TOKENS,
    AllLLMDownError,
    BlankReplyError,
    ChatClient,
)
from ai_engine.core.db import client as db_client
from ai_engine.core.db.client import SqlAlchemySessionSource


def test_unknown_reranker_provider_raises_rather_than_falling_back_to_lexical(
    monkeypatch, reload_shortlister
):
    """A typo'd SHORTLIST_PROVIDER must not fall back to lexical — a different
    calibration from the one `retrieval.floor` is fitted against
    (ADR-0005). The refuse-before-LLM rate would be wrong with everything
    green.
    """

    monkeypatch.setattr(settings, "shortlist_provider", "cross-encoder")
    with pytest.raises(ValueError, match="unknown shortlist_provider"):
        reload_shortlister()


def test_unknown_embedding_provider_raises(monkeypatch, reload_embeddings):
    """Same failure shape as above: silently embedding with the wrong
    provider produces plausible-looking vectors and quietly bad recall."""

    monkeypatch.setattr(settings, "embedding_provider", "stubb")
    with pytest.raises(ValueError, match="unknown embedding_provider"):
        reload_embeddings()


def test_default_reranker_is_the_vllm_cross_encoder(env_template, monkeypatch, reload_shortlister):
    """Pins the shipped default: the cross-encoder `retrieval.floor` is
    specified against (ADR-0005), served by vLLM (ADR-0009). `lexical` is for
    CI and must be selected explicitly.

    Reads the template, `.env.example`, not the `settings` instance: CI
    exports SHORTLIST_PROVIDER=lexical, so the instance reflects the job's
    env.

    Does NOT assert calibration — see docs/TODO.md item 4.
    """

    default = env_template["SHORTLIST_PROVIDER"]
    assert default == "vllm"
    monkeypatch.setattr(settings, "shortlist_provider", default)
    m = reload_shortlister()
    assert type(m.shortlister) is m.CrossEncoderShortlister


def test_building_providers_opens_no_connections(monkeypatch, reload_shortlister):
    """graph/build.py imports the modules that build the providers, and
    test_build.py imports it with no database. A constructor that opens a socket breaks
    both.
    """

    monkeypatch.setattr(settings, "shortlist_provider", "lexical")
    m = reload_shortlister()

    assert isinstance(m.shortlister, m.LexicalShortlister)
    assert isinstance(db_client.db, SqlAlchemySessionSource)  # constructed, not connected


@pytest.mark.parametrize(
    ("provider", "expected"),
    [("stub", "StubEmbedder"), ("vllm", "LexicalEmbedder")],
)
def test_embedding_provider_selection(provider, expected, monkeypatch, reload_embeddings):
    monkeypatch.setattr(settings, "embedding_provider", provider)
    m = reload_embeddings()
    assert type(m.embedder) is getattr(m, expected)


@pytest.mark.parametrize(
    ("provider", "expected"),
    [("lexical", "LexicalShortlister"), ("vllm", "CrossEncoderShortlister")],
)
def test_reranker_provider_selection(provider, expected, monkeypatch, reload_shortlister):
    monkeypatch.setattr(settings, "shortlist_provider", provider)
    m = reload_shortlister()
    assert type(m.shortlister) is getattr(m, expected)


def test_each_vllm_client_is_built_from_config_for_its_own_server(monkeypatch, reload_clients):
    """vLLM serves one model per server, so chat, embeddings and reranking
    each have their own client — built from config, pointing at their own
    base URL."""

    monkeypatch.setattr(settings, "chat_client_provider", "vllm")
    monkeypatch.setattr(settings, "draft_client_provider", "vllm")
    m = reload_clients()

    assert m.embed.base_url == settings.embed_base_url
    assert m.rerank.base_url == settings.rerank_base_url
    assert str(m.chat.chat_model.root_client.base_url).rstrip("/") == (
        settings.chat_base_url.rstrip("/")
    )
    assert m.chat.model == settings.chat_model


# --- LLM chain wiring (ADR-0007) -------------------------------------------
#
# Provider selection for the LLM happens once, when clients.py is imported, so
# these are startup tests like the ones above: the point is that a
# misconfiguration is loud.


@pytest.fixture
def cloud_key(monkeypatch):
    """ChatClient.on_openai refuses to build without a key and a model."""

    monkeypatch.setattr(settings, "cloud_api_key", "k")
    monkeypatch.setattr(settings, "cloud_model", "test-model")
    monkeypatch.setattr(settings, "cloud_base_url", None)


def _chat_on(monkeypatch, provider, cloud_base_url=None):
    monkeypatch.setattr(settings, "chat_client_provider", provider)
    # The draft, the agent, the brief and the reply draft build at the same reload: pinned local, so these
    # tests read the proposal's provider and not a developer's .env settings.
    monkeypatch.setattr(settings, "draft_client_provider", "vllm")
    monkeypatch.setattr(settings, "agent_client_provider", "vllm")
    monkeypatch.setattr(settings, "brief_client_provider", "vllm")
    monkeypatch.setattr(settings, "reply_draft_client_provider", "vllm")
    monkeypatch.setattr(settings, "cloud_api_key", "key")
    monkeypatch.setattr(settings, "cloud_model", "test-model")
    monkeypatch.setattr(settings, "cloud_base_url", cloud_base_url)


def test_default_chat_runs_on_deepseek(env_template, monkeypatch, reload_clients):
    """Reads the template, not the `settings` instance, which reflects the
    job's env."""
    default = env_template["CHAT_CLIENT_PROVIDER"]
    assert default == "deepseek"
    _chat_on(monkeypatch, default, env_template["CLOUD_BASE_URL"])
    m = reload_clients()
    assert m.chat.cost_per_1k_tokens == DEEPSEEK_COST_PER_1K_TOKENS


@pytest.mark.parametrize(
    ("provider", "model", "cost"),
    [
        ("vllm", lambda: settings.chat_model, VLLM_COST_PER_1K_TOKENS),
        ("openai", lambda: "test-model", OPENAI_COST_PER_1K_TOKENS),
    ],
)
def test_chat_client_provider_selects_the_chat_model(
    provider, model, cost, monkeypatch, reload_clients
):
    _chat_on(monkeypatch, provider)
    m = reload_clients()

    assert (m.chat.model, m.chat.cost_per_1k_tokens) == (model(), cost)


@pytest.mark.parametrize("removed", ["anthropic", "gemini", "vLLM"])
def test_unknown_chat_provider_is_rejected_by_settings(removed):
    """A typo — or a provider that no longer exists — must fail the boot,
    not quietly select some default."""

    with pytest.raises(ValidationError):
        Settings(chat_client_provider=removed)


def test_openai_accepts_an_optional_base_url(monkeypatch, reload_clients):
    """CLOUD_BASE_URL is a proxy setting, and it must actually be used."""

    _chat_on(monkeypatch, "openai", "https://proxy.example")
    m = reload_clients()

    assert str(m.chat.chat_model.root_client.base_url).startswith("https://proxy.example")


@pytest.mark.parametrize("missing", ["cloud_api_key", "cloud_model"])
def test_openai_without_its_key_or_model_is_fatal(missing, monkeypatch, reload_clients):
    """Either one missing must fail the boot, not every ticket."""

    _chat_on(monkeypatch, "openai")
    monkeypatch.setattr(settings, missing, None)

    with pytest.raises(ValueError, match=f"requires {missing.upper()}"):
        reload_clients()


def test_building_the_openai_chat_model_opens_no_connections(monkeypatch, reload_clients):
    """clients.py builds its clients at import time, so constructing a chat
    model must configure an HTTP client, not use one."""

    import socket

    _chat_on(monkeypatch, "openai")

    opened = []
    real_connect = socket.socket.connect
    monkeypatch.setattr(
        socket.socket,
        "connect",
        lambda self, addr, *a: (opened.append(addr), real_connect(self, addr, *a))[1],
    )

    reload_clients()

    assert opened == []


def test_openai_asks_for_json_without_sdk_retries_and_capped_output(cloud_key):
    """infer.py does `json.loads(result.text)`: a lost JSON flag fails quietly,
    as every ticket degrading to HITL. The SDK retries internally unless told
    not to, and this system does not retry. The output cap stops a runaway
    generation from running until the read timeout."""

    chat = ChatClient.on_openai().chat_model
    assert isinstance(chat, ChatOpenAI)

    assert chat.model_kwargs["response_format"] == {"type": "json_object"}
    assert chat.max_retries == 0
    assert chat.max_tokens == settings.cloud_max_output_tokens
    assert ChatClient.on_openai().constrains_schema is False


def test_provider_attributes_are_resolved_at_construction(cloud_key):
    """`model` and `cost_per_1k_tokens` are resolved in __init__, not
    lazily. They feed `ai_runs.model_used` / `cost_usd` whether or not the
    call succeeds.
    """

    vllm = ChatClient.on_vllm(model="Qwen/Qwen3-8B-AWQ", base_url="http://localhost:8100/v1")
    openai = ChatClient.on_openai()

    assert vllm.model == "Qwen/Qwen3-8B-AWQ"
    assert vllm.cost_per_1k_tokens == VLLM_COST_PER_1K_TOKENS
    assert openai.model == "test-model"
    assert openai.cost_per_1k_tokens == OPENAI_COST_PER_1K_TOKENS


# --- Self-hosted LLM (ADR-0009) --------------------------------------------


def test_vllm_llm_asks_for_json_without_thinking_or_sdk_retries():
    """JSON mode keeps `json.loads` in infer.py working; a thinking trace
    would add minutes of latency; SDK retries would silently retry. Self-hosted,
    so billed as free."""

    llm = ChatClient.on_vllm(model="Qwen/Qwen3-8B-AWQ", base_url="http://localhost:8100/v1")
    chat = llm.chat_model
    assert isinstance(chat, ChatOpenAI)

    assert chat.model_kwargs["response_format"] == {"type": "json_object"}
    assert chat.extra_body == {"chat_template_kwargs": {"enable_thinking": False}}
    assert chat.max_retries == 0
    assert llm.model == "Qwen/Qwen3-8B-AWQ"
    assert llm.cost_per_1k_tokens == VLLM_COST_PER_1K_TOKENS
    assert llm.constrains_schema is True


def test_all_vllm_providers_open_no_connections(monkeypatch, reload_clients):
    """clients.py builds its clients at import time, so pointing every capability at
    a vLLM server that is not running must still boot."""

    import socket

    monkeypatch.setattr(settings, "embedding_provider", "vllm")
    monkeypatch.setattr(settings, "shortlist_provider", "vllm")

    opened = []
    real_connect = socket.socket.connect
    monkeypatch.setattr(
        socket.socket,
        "connect",
        lambda self, addr, *a: (opened.append(addr), real_connect(self, addr, *a))[1],
    )

    reload_clients()

    assert opened == []


# --- ChatClient.on_openai ---------------------------------------------------------------


def test_openai_client_authenticates_with_its_api_key(cloud_key, monkeypatch):
    monkeypatch.setattr(settings, "cloud_api_key", "secret")
    chat = ChatClient.on_openai().chat_model
    assert isinstance(chat, ChatOpenAI)
    assert isinstance(chat.openai_api_key, SecretStr)
    assert chat.openai_api_key.get_secret_value() == "secret"


# --- DeepSeek (ADR-0019) -----------------------------------------------------


def test_deepseek_is_selected_and_billed_at_its_rate(monkeypatch, reload_clients):
    _chat_on(monkeypatch, "deepseek", "https://api.deepseek.com")
    m = reload_clients()

    assert (m.chat.model, m.chat.cost_per_1k_tokens) == ("test-model", DEEPSEEK_COST_PER_1K_TOKENS)
    assert str(m.chat.chat_model.root_client.base_url).startswith("https://api.deepseek.com")


def test_deepseek_turns_thinking_off_asks_for_json_and_never_retries(monkeypatch):
    _chat_on(monkeypatch, "deepseek", "https://api.deepseek.com")
    llm = ChatClient.on_deepseek()
    chat = llm.chat_model
    assert isinstance(chat, ChatOpenAI)

    assert chat.extra_body == {"thinking": {"type": "disabled"}}
    assert chat.model_kwargs["response_format"] == {"type": "json_object"}
    assert chat.max_retries == 0
    assert chat.max_tokens == settings.cloud_max_output_tokens
    assert llm.constrains_schema is False


@pytest.mark.parametrize("missing", ["cloud_api_key", "cloud_model", "cloud_base_url"])
def test_deepseek_without_its_key_model_or_url_is_fatal(missing, monkeypatch, reload_clients):
    _chat_on(monkeypatch, "deepseek", "https://api.deepseek.com")
    monkeypatch.setattr(settings, missing, None)

    with pytest.raises(ValueError, match="deepseek chat requires"):
        reload_clients()


def test_the_draft_and_the_proposal_each_follow_their_own_provider(monkeypatch, reload_clients):
    _chat_on(monkeypatch, "openai")
    monkeypatch.setattr(settings, "draft_client_provider", "vllm")
    m = reload_clients()

    assert m.chat.cost_per_1k_tokens == OPENAI_COST_PER_1K_TOKENS
    assert m.draft.model == settings.chat_model
    assert m.draft.cost_per_1k_tokens == VLLM_COST_PER_1K_TOKENS


@pytest.mark.parametrize(
    ("field", "value"), [("draft_client_provider", "qwen"), ("ner_client_provider", "openai")]
)
def test_an_unknown_draft_or_ner_provider_fails_the_boot(field, value):
    with pytest.raises(ValidationError, match=field):
        Settings(**{field: value})


def test_an_unknown_chat_provider_raises_rather_than_falling_back():
    with pytest.raises(ValueError, match="unknown chat provider"):
        ChatClient.for_provider("bogus")


class _BlankModel:
    """A chat model whose reply is only whitespace, with its usage."""

    def invoke(self, messages, **kwargs):
        from langchain_core.messages import AIMessage

        return AIMessage(
            content="\n\n      \n   ",
            usage_metadata={"input_tokens": 100, "output_tokens": 40, "total_tokens": 140},
        )


def test_a_blank_reply_raises_blank_reply_error_with_its_usage():
    client = ChatClient(
        model="m", chat_model=_BlankModel(), cost_per_1k_tokens=1.0, constrains_schema=False
    )

    with pytest.raises(BlankReplyError) as raised:
        client.complete("system", "user", schema_name="s", schema={})

    assert (raised.value.tokens_in, raised.value.tokens_out) == (100, 40)
    assert raised.value.cost_usd == pytest.approx(0.14)
    assert raised.value.model == "m"


def test_a_blank_reply_is_still_an_all_llm_down_error_for_triage():
    client = ChatClient(
        model="m", chat_model=_BlankModel(), cost_per_1k_tokens=1.0, constrains_schema=False
    )

    with pytest.raises(AllLLMDownError):
        client.complete("system", "user", schema_name="s", schema={})
