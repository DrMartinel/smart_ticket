"""
core-api's client for ai-engine; the wire schema it speaks is in
`infrastructure/dtos.py`. core-api is the only caller; ai-engine never calls
back into core-api (spec §1: ai-engine has no DB credentials to write
business tables and no routing authority).

ai-engine is also the only vLLM client (ADR-0012), so every model call
core-api makes goes through `AIEngineClient`: triage (`analyze`),
embeddings (`embed`) and Tier-2 PII NER (`detect_pii`). This module is
transport only. What a failure means is decided by the caller, and it is
always toward a human.
"""

from __future__ import annotations

from typing import Any

import httpx
from django.conf import settings
from pydantic import BaseModel

from infrastructure.dtos import (
    EMBED_DIM,
    AgentTurnRequest,
    AgentTurnResponse,
    AIRunRequest,
    AIRunResponse,
    CategoryOptimizeRequest,
    CategoryOptimizeResponse,
    CategoryOption,
    EmbedRequest,
    EmbedResponse,
    GenerateCategorySeedsRequest,
    GenerateCategorySeedsResponse,
    KbSearchRequest,
    KbSearchResponse,
    PiiDetectRequest,
    PiiDetectResponse,
    PlanDraftRequest,
    PlanDraftResponse,
    ReplyDraftRequest,
    ReplyDraftResponse,
    RunbookOption,
    BriefRequest,
    BriefResponse,
    TicketDraftRequest,
    TicketDraftResponse,
    TicketMasked,
)


class AIEngineUnavailable(Exception):
    """Raised by `analyze` on any transport failure. Callers MUST treat this
    as fail-open-to-human (spec §10.3: "ai-engine down → tất cả vào HITL"),
    never as "skip the AI step and auto-approve"."""


class AIEngineModelFailed(AIEngineUnavailable):
    """ai-engine answered, but its model wrote nothing it could return (a 502)."""


class AIEngineClient:
    """Every call to ai-engine. Builds the URL from `AI_ENGINE_URL` and the
    request from the wire schema; no caller does either by hand.

    Settings are read on each call, not at construction, so tests and
    `override_settings` apply without rebuilding the client. Construction
    opens no socket.

    Connect and read are budgeted separately on purpose — see
    MODEL_CONNECT_TIMEOUT_SEC in settings. An unreachable ai-engine is
    knowable in seconds; only a reachable but busy one (a cold model load)
    deserves the full read budget.
    """

    def analyze(
        self,
        ticket: TicketMasked,
        request_id: str,
        categories: list[CategoryOption],
        runbooks: list[RunbookOption] | None = None,
    ) -> AIRunResponse:
        """Raises `AIEngineUnavailable` on any failure."""
        th = settings.THRESHOLDS
        # Read: the whole run's latency budget, plus a little slack so a run
        # that finishes right at the budget still delivers its response.
        read = th.budget.max_latency_sec + settings.AI_ENGINE_ANALYZE_GRACE_SEC
        try:
            req = AIRunRequest(
                request_id=request_id,
                ticket=ticket,
                retrieval_floor=th.retrieval_floor,
                categories=categories,
                min_tag_score=th.classification.min_tag_score,
                max_tags=th.classification.max_tags,
                runbooks=runbooks or [],
            )
            return AIRunResponse(**self._post("/v1/analyze", req, read_timeout=read))
        except (httpx.HTTPError, ValueError) as e:
            raise AIEngineUnavailable(str(e)) from e

    def kb_search(self, request: KbSearchRequest) -> KbSearchResponse:
        """Runs the triage graph's retrieval on a masked query (ADR-0053). Raises
        `AIEngineUnavailable` on any failure."""
        try:
            return KbSearchResponse.model_validate(
                self._post("/v1/kb/search", request, read_timeout=settings.MODEL_TIMEOUT_SEC)
            )
        except (httpx.HTTPError, ValueError) as e:
            raise AIEngineUnavailable(str(e)) from e

    def embed(self, text: str) -> EmbedResponse:
        """The vector and the model that produced it, for tickets, KB chunks
        and few-shot examples alike, so every vector in the system comes
        from ai-engine's one embedder (ADR-0012).

        Raises `httpx.HTTPError` or `ValueError` on any failure — the two
        types `process_ticket` turns into an `embedding_unavailable` HITL
        route. Anything else would escape the Celery task and leave the
        ticket stuck at status="new", invisible to every queue. ai-engine
        answers 502 rather than an empty vector."""
        body = self._post(
            "/v1/embed", EmbedRequest(text=text), read_timeout=settings.MODEL_TIMEOUT_SEC
        )
        embedding = EmbedResponse.model_validate(body)
        # A wrong width would otherwise fail far away, as a database error.
        if len(embedding.vector) != EMBED_DIM:
            raise ValueError(
                f"embedding model {embedding.model!r} returned {len(embedding.vector)}, "
                f"expected {EMBED_DIM} dims — check ai-engine's EMBED_MODEL"
            )
        return embedding

    async def detect_pii(self, text: str) -> list[str]:
        """Raises `httpx.HTTPError` or `ValueError` on any failure. Callers
        MUST treat that as MASK_FAILED, never as "no PII found". Async so
        masking can run subject and body concurrently."""
        body = await self._apost(
            "/v1/pii/detect", PiiDetectRequest(text=text), read_timeout=settings.MODEL_TIMEOUT_SEC
        )
        return PiiDetectResponse.model_validate(body).spans

    def agent_turn(self, request: AgentTurnRequest) -> AgentTurnResponse:
        """Runs one agent turn (F15). Raises `AIEngineUnavailable` on any failure."""
        try:
            return AgentTurnResponse.model_validate(
                self._post(
                    "/v1/agent/turn",
                    request,
                    read_timeout=settings.AI_ENGINE_AGENT_READ_TIMEOUT_SEC,
                )
            )
        except (httpx.HTTPError, ValueError) as e:
            raise AIEngineUnavailable(str(e)) from e

    def draft_ticket(self, request: TicketDraftRequest) -> TicketDraftResponse:
        """Drafts the ticket a chat turn offers (ADR-0073). Raises `AIEngineUnavailable` on any
        failure."""
        try:
            return TicketDraftResponse.model_validate(
                self._post(
                    "/v1/agent/ticket-draft", request, read_timeout=settings.MODEL_TIMEOUT_SEC
                )
            )
        except (httpx.HTTPError, ValueError) as e:
            raise AIEngineUnavailable(str(e)) from e

    def brief(self, request: BriefRequest) -> BriefResponse:
        """The catch-up brief for a ticket's masked record (F21). Raises `AIEngineUnavailable` on
        any failure; `AIEngineModelFailed` when the model wrote no valid brief."""
        try:
            return BriefResponse.model_validate(
                self._post("/v1/tickets/brief", request, read_timeout=settings.MODEL_TIMEOUT_SEC)
            )
        except httpx.HTTPStatusError as e:
            if e.response.status_code == httpx.codes.BAD_GATEWAY:
                raise AIEngineModelFailed(str(e)) from e
            raise AIEngineUnavailable(str(e)) from e
        except (httpx.HTTPError, ValueError) as e:
            raise AIEngineUnavailable(str(e)) from e

    def reply_draft(self, request: ReplyDraftRequest) -> ReplyDraftResponse:
        """The reply draft for a ticket's masked items (F22). Raises `AIEngineUnavailable` on any
        failure; `AIEngineModelFailed` when the model wrote no valid draft."""
        try:
            return ReplyDraftResponse.model_validate(
                self._post(
                    "/v1/tickets/reply-draft", request, read_timeout=settings.MODEL_TIMEOUT_SEC
                )
            )
        except httpx.HTTPStatusError as e:
            if e.response.status_code == httpx.codes.BAD_GATEWAY:
                raise AIEngineModelFailed(str(e)) from e
            raise AIEngineUnavailable(str(e)) from e
        except (httpx.HTTPError, ValueError) as e:
            raise AIEngineUnavailable(str(e)) from e

    def plan_draft(self, request: PlanDraftRequest) -> PlanDraftResponse:
        """A drafted plan context from training cases (F23). Raises `AIEngineUnavailable` on
        any failure; `AIEngineModelFailed` when the model wrote no valid draft."""
        try:
            return PlanDraftResponse.model_validate(
                self._post("/v1/plans/draft", request, read_timeout=settings.MODEL_TIMEOUT_SEC)
            )
        except httpx.HTTPStatusError as e:
            if e.response.status_code == httpx.codes.BAD_GATEWAY:
                raise AIEngineModelFailed(str(e)) from e
            raise AIEngineUnavailable(str(e)) from e
        except (httpx.HTTPError, ValueError) as e:
            raise AIEngineUnavailable(str(e)) from e

    def optimize_category_description(
        self, request: CategoryOptimizeRequest
    ) -> CategoryOptimizeResponse:
        """Evaluates and optionally improves a category description via Jev. Raises
        `AIEngineUnavailable` on any failure."""
        try:
            return CategoryOptimizeResponse.model_validate(
                self._post(
                    "/v1/optimize-category-description",
                    request,
                    read_timeout=300.0,
                )
            )
        except (httpx.HTTPError, ValueError) as e:
            raise AIEngineUnavailable(str(e)) from e

    def generate_category_seeds(
        self, request: GenerateCategorySeedsRequest
    ) -> GenerateCategorySeedsResponse:
        """Generates synthetic seed tickets for a category. Raises `AIEngineUnavailable`
        on any failure."""
        try:
            return GenerateCategorySeedsResponse.model_validate(
                self._post(
                    "/v1/generate-category-seeds",
                    request,
                    read_timeout=120.0,
                )
            )
        except (httpx.HTTPError, ValueError) as e:
            raise AIEngineUnavailable(str(e)) from e

    def _post(self, path: str, body: BaseModel, *, read_timeout: float) -> Any:
        with httpx.Client(
            base_url=settings.AI_ENGINE_URL, timeout=self._timeout(read_timeout)
        ) as client:
            resp = client.post(path, json=body.model_dump(mode="json"))
            resp.raise_for_status()
            return resp.json()

    async def _apost(self, path: str, body: BaseModel, *, read_timeout: float) -> Any:
        async with httpx.AsyncClient(
            base_url=settings.AI_ENGINE_URL, timeout=self._timeout(read_timeout)
        ) as client:
            resp = await client.post(path, json=body.model_dump(mode="json"))
            resp.raise_for_status()
            return resp.json()

    @staticmethod
    def _timeout(read: float) -> httpx.Timeout:
        return httpx.Timeout(float(read), connect=float(settings.MODEL_CONNECT_TIMEOUT_SEC))


# --- The client, built once at import. Opens no socket. ----------------------

ai_engine = AIEngineClient()
