"""
ai-engine's HTTP bodies: the requests and responses of POST /v1/analyze,
/v1/embed, /v1/pii/detect, /v1/agent/turn and /v1/agent/ticket-draft, and
nothing else. What they
carry is the graphs': the ticket (graph/ticket.py), the proposal
(graph/nodes/infer/proposals.py), the signals
(graph/nodes/emit_signals/signals.py) and the agent's steps
(graph/agent_state.py). The graph never imports this module.
Mirrored in core-api's infrastructure/dtos.py, with no shared package:
change both in the same PR (ADR-0010).
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr, field_validator

from ai_engine.graph.agent_state import (
    AgentCatalog,
    AgentChoice,
    AgentDecision,
    AgentEarlierTurn,
    AgentLimits,
    AgentPageContext,
    AgentStep,
    AgentStopReason,
    GuardRefusal,
)

from ai_engine.graph.nodes.emit_signals.signals import EngineSignals
from ai_engine.graph.nodes.infer.proposals import LLMProposalEnvelope
from ai_engine.graph.ticket import CategoryOption, PIILevel, RunbookOption, TicketMasked


# --- POST /v1/analyze (spec §6) ------------------------------------------


class AIRunRequest(BaseModel):
    """Carries only the refuse-before-LLM floor; routing thresholds stay in
    core-api. `categories` are the active categories Jev chooses among;
    `runbooks` are the active, approved catalog runbooks the LLM may propose."""

    request_id: str
    ticket: TicketMasked
    retrieval_floor: float = Field(ge=0, le=1)
    categories: list[CategoryOption] = Field(min_length=1)
    min_tag_score: float = Field(ge=0, le=1)
    max_tags: int = Field(ge=1)
    runbooks: list[RunbookOption] = Field(default_factory=list)
    prompt_version: str = "propose.v12"

    @field_validator("categories")
    @classmethod
    def _one_option_per_slug(cls, categories: list[CategoryOption]) -> list[CategoryOption]:
        slugs = [c.slug for c in categories]
        if len(set(slugs)) != len(slugs):
            raise ValueError(f"a category is sent twice: {slugs}")
        return categories

    @field_validator("runbooks")
    @classmethod
    def _one_option_per_code(cls, runbooks: list[RunbookOption]) -> list[RunbookOption]:
        codes = [r.code for r in runbooks]
        if len(set(codes)) != len(codes):
            raise ValueError(f"a runbook is sent twice: {codes}")
        return runbooks


class AIRunResponse(BaseModel):
    request_id: str
    graph_version: str
    prompt_version: str
    model: str
    proposal: LLMProposalEnvelope | None
    signals: EngineSignals
    retrieved_chunks: list[dict[str, Any]] = []
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    degraded_reason: str | None = None


# --- POST /v1/kb/search (ADR-0053) -------------------------------------------
# A knowledge-base search for the agent: the triage graph's retrieval, nothing after it.


class KbSearchRequest(BaseModel):
    request_id: str
    query_masked: str = Field(min_length=1, max_length=2000)
    pii_level: PIILevel
    retrieval_floor: float = Field(ge=0, le=1)


class KbSearchHit(BaseModel):
    chunk_id: UUID
    article_id: UUID
    kb_slug: str
    content: str
    rerank_score: float


class KbSearchResponse(BaseModel):
    request_id: str
    # Why the search stopped before retrieving; None when it ran.
    stopped: Literal["injection", "mask_failed"] | None = None
    hits: list[KbSearchHit] = Field(default_factory=list)
    # Jev's probability that some passage fixes the problem.
    rerank_total: float = 0.0


# --- POST /v1/embed and POST /v1/pii/detect (ADR-0012) ---------------------
# core-api's own model calls.


class EmbedRequest(BaseModel):
    text: str


class EmbedResponse(BaseModel):
    vector: list[float]
    model: str


class PiiDetectRequest(BaseModel):
    """RAW text, the one exception to masked-only input (ADR-0012). Never
    logged, stored or passed into the graph."""

    text: str


class PiiDetectResponse(BaseModel):
    """`[]` means nothing found; a failure is a 502, never `[]`."""

    spans: list[str]


# --- POST /v1/agent/turn (F15, ADR-0046) -------------------------------------


class AgentTurnRequest(BaseModel):
    """One agent turn. Carries the surface's tool set, never the person's
    permissions (BR-F15-16). `actor_id` and `actor_username` let code show
    the person as `you`; they never reach the model."""

    turn_id: UUID
    surface: Literal["chat", "console"]
    language: Literal["vi", "en"]
    message_masked: str
    earlier_turns: list[AgentEarlierTurn] = Field(default_factory=list)
    limits: AgentLimits
    chat_conversation_id: UUID | None = None
    actor_id: UUID | None = None
    actor_username: str = ""
    token: SecretStr
    # The surface's query catalog, for a person who may query it (ADR-0052 decision 10).
    catalog: AgentCatalog | None = None
    page_context: AgentPageContext | None = None


AgentOutcome = Literal["replied", "awaiting_confirmation", "handed_off"]


class AgentTurnResponse(BaseModel):
    outcome: AgentOutcome
    reply: str = ""
    stop_reason: AgentStopReason | None = None
    steps: list[AgentStep] = Field(default_factory=list)
    model: str
    prompt_version: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    # A reply's choices, resolved from the turn's own results (BR-F15-21).
    choices: list[AgentChoice] = Field(default_factory=list)
    # The model's summary of a `needs_staff` request, for staff only (BR-F15-25).
    proposed_handoff_summary: str | None = None
    # The ticket a `needs_staff` or `unresolved` hand-off drafts for its person (ADR-0059).
    proposed_ticket_subject: str | None = None
    proposed_ticket_body: str | None = None
    # Jev's choice of each step, under AGENT_DECIDER=jev (ADR-0052).
    decisions: list[AgentDecision] = Field(default_factory=list)
    # The guard's refusals in the turn (ADR-0054).
    guard_refusals: list[GuardRefusal] = Field(default_factory=list)
    # Why the model's last written action was invalid, on a `schema_invalid` hand-off.
    rejection: str | None = None


# --- POST /v1/agent/ticket-draft (ADR-0073) ---------------------------------


class TicketDraftRequest(BaseModel):
    """The conversation a chat turn offers a ticket for, oldest first, its last turn the one
    offering it: masked messages and replies, never a tool result."""

    language: Literal["vi", "en"]
    turns: list[AgentEarlierTurn] = Field(min_length=1)


class TicketDraftResponse(BaseModel):
    subject: str
    body: str


# --- POST /v1/tickets/brief (F21, ADR-0077) --------------------------------


class BriefItem(BaseModel):
    """One item of a ticket's masked record, as core-api projected it."""

    ref: str = Field(min_length=1, max_length=12)
    kind: Literal["ticket", "comment", "event"]
    at: str
    author: str
    text: str


class BriefRequest(BaseModel):
    """A ticket's record, oldest first, and how many lines each section may hold."""

    items: list[BriefItem] = Field(min_length=1)
    max_lines_per_section: int = Field(ge=1)
    truncated: bool = False


class BriefLine(BaseModel):
    text: str
    refs: list[str] = Field(default_factory=list)


class BriefResponse(BaseModel):
    """The model's three sections as written, and the refs the injection screen withheld."""

    happened: list[BriefLine] = Field(default_factory=list)
    tried: list[BriefLine] = Field(default_factory=list)
    waiting: list[BriefLine] = Field(default_factory=list)
    withheld_refs: list[str] = Field(default_factory=list)
    prompt_version: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0


# --- POST /v1/tickets/reply-draft (F22, ADR-0078) ---------------------------


class ReplyDraftItem(BaseModel):
    """One item a reply draft may read: the ticket's own record, or a source the resolver ticked."""

    ref: str = Field(min_length=1, max_length=12)
    kind: Literal["ticket", "comment", "kb", "cue", "similar"]
    label: str
    text: str


class ReplyDraftRequest(BaseModel):
    """What to draft (a reply or the resolve message), the items, and how much the draft may hold."""

    target: Literal["reply", "resolve"]
    items: list[ReplyDraftItem] = Field(min_length=1)
    max_statements: int = Field(ge=1)
    max_questions: int = Field(ge=0)
    truncated: bool = False


class ReplyDraftLine(BaseModel):
    text: str
    refs: list[str] = Field(default_factory=list)


class ReplyDraftResponse(BaseModel):
    """The model's statements and questions as written, and the refs the injection screen withheld."""

    statements: list[ReplyDraftLine] = Field(default_factory=list)
    questions: list[ReplyDraftLine] = Field(default_factory=list)
    withheld_refs: list[str] = Field(default_factory=list)
    prompt_version: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0


from ai_engine.graph.nodes.classify_category.schemas import (  # noqa: E402, F401
    CategoryMetricsOut,
    CategoryOptimizeRequest,
    CategoryOptimizeResponse,
    ClassifyBatchItem,
    ClassifyBatchRequest,
    ClassifyBatchResponse,
    ClassifyBatchResult,
    EvalMetricsOut,
    GenerateCategorySeedsRequest,
    GenerateCategorySeedsResponse,
    LabeledMaskedCase,
    OptimizeCandidateOut,
    OptimizeRoundOut,
    SampleMisclassificationOut,
    SeedReviewSummaryOut,
    SyntheticSeedOut,
)


# --- Runbook plan drafting (F23, ADR-0079) ---------------------------------
# Mirrored in core-api `infrastructure/dtos.py`; change both in the same PR (hard rule 4).


class PlanBeliefOption(BaseModel):
    """One verified belief a plan's context may read."""

    name: str
    kind: Literal["enum", "bool", "number"]
    values: list[str] = Field(default_factory=list)
    ops: list[str] = Field(default_factory=list)
    meaning: str = ""


class PlanFailure(BaseModel):
    """A training case the current context got wrong: the beliefs about each linked resource."""

    kind: Literal["false_fire", "miss"]
    resources: list[dict[str, Any]] = Field(default_factory=list)


class PlanSuccess(BaseModel):
    """Training cases the current context got right, as the beliefs about the resource it chose."""

    cases: int = Field(ge=1)
    beliefs: dict[str, Any] = Field(default_factory=dict)


class PlanDraftRequest(BaseModel):
    goal: str
    goal_meaning: str
    beliefs: list[PlanBeliefOption] = Field(min_length=1)
    bounds: list[str] = Field(default_factory=list)
    max_predicates: int = Field(ge=1)
    current_context: list[dict[str, Any]] = Field(default_factory=list)
    train_score: dict[str, Any] = Field(default_factory=dict)
    failures: list[PlanFailure] = Field(default_factory=list)
    successes: list[PlanSuccess] = Field(default_factory=list)
    lint_problems: list[str] = Field(default_factory=list)


class PlanDraftResponse(BaseModel):
    proposed_context: list[dict[str, Any]] = Field(default_factory=list)
    proposed_rationale: str = ""
    prompt_version: str = ""
    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
