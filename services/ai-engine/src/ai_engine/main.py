"""
ai-engine's HTTP surface. core-api is the only caller (spec §1). The one
call back into core-api is the agent's tools, as the signed-in person with
the turn's agent token (ADR-0046); ai-engine holds no credentials to write
any business table (ADR-0004).

- `POST /v1/analyze`: the triage graph, on masked text.
- `POST /v1/embed`, `POST /v1/pii/detect`: ai-engine is the only vLLM
  client, so core-api's embeddings and PII NER come through here (ADR-0012).
  `/v1/pii/detect` is the one endpoint that receives RAW text: nothing here
  may log it, echo it or put the model's reply in an error.
- `POST /v1/agent/turn`: the agent graph (F15). Its agent token is never
  logged or echoed.
- `POST /v1/agent/ticket-draft`: drafts the ticket a chat turn offers when the
  turn wrote none (ADR-0073), on masked text.
"""

from __future__ import annotations

import logging
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from langchain_core.runnables import RunnableConfig

from ai_engine.schemas import (
    AgentOutcome,
    AgentTurnRequest,
    AgentTurnResponse,
    AIRunRequest,
    AIRunResponse,
    BriefRequest,
    BriefResponse,
    CategoryOptimizeRequest,
    CategoryOptimizeResponse,
    ClassifyBatchRequest,
    ClassifyBatchResponse,
    EmbedRequest,
    EmbedResponse,
    GenerateCategorySeedsRequest,
    GenerateCategorySeedsResponse,
    KbSearchHit,
    KbSearchRequest,
    KbSearchResponse,
    PiiDetectRequest,
    PiiDetectResponse,
    PlanDraftRequest,
    PlanDraftResponse,
    ReplyDraftRequest,
    ReplyDraftResponse,
    TicketDraftRequest,
    TicketDraftResponse,
)
from ai_engine.agent.ticket_draft import TicketDraftError, ticket_drafter
from ai_engine.plan_draft import PlanDraftError, plan_drafter
from ai_engine.reply_draft import ReplyDraftError, reply_drafter
from ai_engine.ticket_brief import TicketBriefError, ticket_briefer
from ai_engine.graph.agent import agent_graph, recursion_limit
from ai_engine.graph.agent_state import AgentState, AgentStopReason
from ai_engine.graph.nodes.classify_category.optimizer import (
    classify_batch as run_classify_batch,
    generate_category_seeds as run_generate_category_seeds,
    optimize_category_description as run_optimize_category_description,
)
from ai_engine.graph.nodes.mask_guard import UNREADABLE_LEVELS
from ai_engine.graph.search import search_graph
from ai_engine.graph.state import TriageState
from ai_engine.graph.ticket import TicketMasked

from ai_engine.core.config import settings
from ai_engine.core.providers.embeddings import embedder
from ai_engine.core.providers.pii import pii_detector
from ai_engine.core.providers.spend import metered
from ai_engine.graph.triage import triage_graph

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


app = FastAPI(title="Smart Ticket Triage — ai-engine", version="1.0.0")


@app.exception_handler(RequestValidationError)
async def _validation_error_without_input(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """FastAPI's default 422 echoes the offending `input` back, which for
    `/v1/pii/detect` is raw PII. Keep where and why, drop what."""

    errors = [{k: v for k, v in e.items() if k != "input"} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})


@app.get("/healthz")
def healthz():
    return {"status": "ok", "graph_version": settings.graph_version}


@app.post("/v1/analyze", response_model=AIRunResponse)
def analyze(req: AIRunRequest) -> AIRunResponse:
    started_at = time.time()

    initial_state = TriageState(
        ticket=req.ticket,
        request_id=req.request_id,
        retrieval_floor=req.retrieval_floor,
        categories=req.categories,
        min_tag_score=req.min_tag_score,
        max_tags=req.max_tags,
        runbooks=req.runbooks,
    )

    with metered() as jev:
        final_state = TriageState.model_validate(triage_graph.invoke(initial_state))

    if final_state.signals is None:
        raise RuntimeError("triage graph finished without emitting signals")

    latency_ms = int((time.time() - started_at) * 1000)
    reranked = final_state.reranked

    return AIRunResponse(
        request_id=req.request_id,
        graph_version=settings.graph_version,
        # The prompt InferNode loaded, not the request's field.
        prompt_version=settings.prompt_version,
        model=final_state.model_used or "n/a",
        proposal=final_state.proposal,
        signals=final_state.signals,
        retrieved_chunks=[
            {
                "chunk_id": r.chunk_id,
                "kb_slug": r.article_slug,
                "rerank_score": r.final_score(),
                "shortlist_score": r.shortlist_score,
                "origin": r.origin.value,
            }
            for r in reranked
        ],
        tokens_in=final_state.tokens_in,
        tokens_out=final_state.tokens_out,
        cost_usd=final_state.cost_usd + jev.usd,
        latency_ms=latency_ms,
        degraded_reason=final_state.degraded_reason,
    )


@app.post("/v1/kb/search", response_model=KbSearchResponse)
def kb_search(req: KbSearchRequest) -> KbSearchResponse:
    """Runs the triage graph's retrieval on a masked query and returns Jev's top passages."""
    initial_state = TriageState(
        ticket=TicketMasked(
            ticket_public_id=req.request_id,
            subject_masked=req.query_masked,
            body_masked="",
            pii_level=req.pii_level,
        ),
        request_id=req.request_id,
        retrieval_floor=req.retrieval_floor,
        categories=[],
    )
    final_state = TriageState.model_validate(search_graph.invoke(initial_state))
    if final_state.injection_detected:
        return KbSearchResponse(request_id=req.request_id, stopped="injection")
    if req.pii_level in UNREADABLE_LEVELS:
        return KbSearchResponse(request_id=req.request_id, stopped="mask_failed")
    return KbSearchResponse(
        request_id=req.request_id,
        hits=[
            KbSearchHit(
                chunk_id=r.chunk_id,
                article_id=r.article_id,
                kb_slug=r.article_slug,
                content=r.content,
                rerank_score=r.final_score(),
            )
            for r in final_state.reranked
        ],
        rerank_total=final_state.rerank_total,
    )


@app.post("/v1/embed", response_model=EmbedResponse)
def embed(req: EmbedRequest) -> EmbedResponse:
    """A 502 on any embedder failure, never an empty or zero vector: core-api
    sends the ticket to HITL as `embedding_unavailable`."""

    try:
        vector = embedder.embed(req.text)
    except Exception as e:
        logger.warning("embedder failed: %s", e)
        raise HTTPException(status_code=502, detail=f"embedder failed: {type(e).__name__}") from e
    return EmbedResponse(vector=vector, model=embedder.model)


@app.post("/v1/pii/detect", response_model=PiiDetectResponse)
def detect_pii(req: PiiDetectRequest) -> PiiDetectResponse:
    """A 502 on any NER failure, never []: core-api resolves it to
    `mask_failed`, not "no PII found". Logs and the 502 carry the error
    class only, because the text and the model's reply are both PII."""

    try:
        spans = pii_detector.detect(req.text)
    except Exception as e:
        logger.warning("PII NER failed: %s", type(e).__name__)
        raise HTTPException(status_code=502, detail="PII NER failed") from e
    return PiiDetectResponse(spans=spans)


@app.post("/v1/agent/turn", response_model=AgentTurnResponse)
def agent_turn(req: AgentTurnRequest) -> AgentTurnResponse:
    """Runs one agent turn. A failure inside the graph is a 500: core-api
    hands the turn off as `agent_engine_unavailable`."""

    seconds = req.limits.max_seconds
    deadline = None if seconds is None else time.monotonic() + seconds
    initial_state = AgentState.model_validate({**req.model_dump(), "deadline": deadline})
    config = RunnableConfig(recursion_limit=recursion_limit(req.limits.max_steps))
    with metered() as jev:
        final_state = AgentState.model_validate(agent_graph.invoke(initial_state, config=config))

    outcome: AgentOutcome = "replied"
    if final_state.awaiting_confirmation and final_state.stop_reason in (
        None,
        AgentStopReason.STEP_LIMIT,
        AgentStopReason.TOOL_LIMIT,
        AgentStopReason.BUDGET,
    ):
        outcome = "awaiting_confirmation"
    elif final_state.stop_reason is not None:
        outcome = "handed_off"
    needs_staff = final_state.stop_reason in (
        AgentStopReason.NEEDS_STAFF,
        AgentStopReason.UNRESOLVED,
    )
    return AgentTurnResponse(
        outcome=outcome,
        reply="" if outcome == "handed_off" and not needs_staff else final_state.reply,
        stop_reason=final_state.stop_reason,
        steps=final_state.steps,
        choices=final_state.choices if outcome == "replied" else [],
        proposed_handoff_summary=final_state.proposed_handoff_summary if needs_staff else None,
        proposed_ticket_subject=final_state.proposed_ticket_subject if needs_staff else None,
        proposed_ticket_body=final_state.proposed_ticket_body if needs_staff else None,
        decisions=final_state.decisions,
        guard_refusals=final_state.refusals,
        rejection=final_state.rejection,
        model=final_state.model_used or "n/a",
        prompt_version=settings.agent_prompt_version,
        tokens_in=final_state.tokens_in,
        tokens_out=final_state.tokens_out,
        cost_usd=final_state.cost_usd + jev.usd,
    )


@app.post("/v1/agent/ticket-draft", response_model=TicketDraftResponse)
def ticket_draft(req: TicketDraftRequest) -> TicketDraftResponse:
    """A 502 when the model writes no valid draft, never a blank one: core-api offers the
    turn's message instead (ADR-0073). Logs carry the error class only."""
    try:
        draft = ticket_drafter.draft(req.language, req.turns)
    except TicketDraftError as e:
        logger.warning("ticket draft failed: %s", e)
        raise HTTPException(status_code=502, detail="ticket draft failed") from e
    return TicketDraftResponse(subject=draft.subject, body=draft.body)


@app.post("/v1/tickets/brief", response_model=BriefResponse)
def ticket_brief(req: BriefRequest) -> BriefResponse:
    """The catch-up brief for a ticket's masked record (F21, ADR-0077); a 502 when the model
    writes no valid brief. Logs carry the error class only."""
    try:
        return ticket_briefer.brief(req)
    except TicketBriefError as e:
        logger.warning("ticket brief failed: %s", e)
        raise HTTPException(status_code=502, detail="ticket brief failed") from e


@app.post("/v1/tickets/reply-draft", response_model=ReplyDraftResponse)
def reply_draft(req: ReplyDraftRequest) -> ReplyDraftResponse:
    """The reply draft for a ticket's masked items (F22, ADR-0078); a 502 when the model
    writes no valid draft. Logs carry the error class only."""
    try:
        return reply_drafter.draft(req)
    except ReplyDraftError as e:
        logger.warning("reply draft failed: %s", e)
        raise HTTPException(status_code=502, detail="reply draft failed") from e


@app.post("/v1/classify-batch", response_model=ClassifyBatchResponse)
def classify_batch_endpoint(req: ClassifyBatchRequest) -> ClassifyBatchResponse:
    """Stateless batch Jev category classification on masked ticket items."""
    try:
        results, jev_calls = run_classify_batch(req.items, req.categories)
    except Exception as e:
        logger.warning("classify batch failed: %s", type(e).__name__)
        raise HTTPException(status_code=502, detail="classify batch failed") from e
    return ClassifyBatchResponse(results=results, jev_calls=jev_calls)


@app.post("/v1/plans/draft", response_model=PlanDraftResponse)
def plan_draft(req: PlanDraftRequest) -> PlanDraftResponse:
    """A proposed context for a runbook plan from its training cases (F23, ADR-0079); a 502
    when the model wrote no valid draft."""
    try:
        return plan_drafter.draft(req)
    except PlanDraftError as e:
        logger.warning("plan draft failed: %s", e)
        raise HTTPException(status_code=502, detail="plan draft failed") from e


@app.post("/v1/optimize-category-description", response_model=CategoryOptimizeResponse)
def optimize_category_description_endpoint(
    req: CategoryOptimizeRequest,
) -> CategoryOptimizeResponse:
    """Stateless category-description eval and reflective improvement against Jev."""
    try:
        with metered() as jev:
            result = run_optimize_category_description(req)
        return result.model_copy(update={"cost_usd": result.cost_usd + jev.usd})
    except Exception as e:
        logger.warning("category optimize failed: %s", type(e).__name__)
        raise HTTPException(status_code=502, detail="category optimize failed") from e


@app.post("/v1/generate-category-seeds", response_model=GenerateCategorySeedsResponse)
def generate_category_seeds_endpoint(
    req: GenerateCategorySeedsRequest,
) -> GenerateCategorySeedsResponse:
    """Stateless synthetic seed ticket generator for testing a category."""
    try:
        return run_generate_category_seeds(req)
    except Exception as e:
        logger.warning("category seed generation failed: %s", type(e).__name__)
        raise HTTPException(status_code=502, detail="category seed generation failed") from e
