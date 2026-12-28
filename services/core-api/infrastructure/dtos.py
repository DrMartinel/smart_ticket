"""
The wire schema core-api speaks to ai-engine (spec §6, ADR-0012): request
and response bodies of `/v1/analyze`, `/v1/embed`, `/v1/pii/detect`,
`/v1/agent/turn` (F15), `/v1/agent/ticket-draft` (ADR-0073) and `/v1/tickets/brief` (F21).
`AIEngineClient` in `infrastructure/ai_engine.py` sends and parses these;
the router, trust scorer and pipeline read them.

Data only: no I/O, no settings, no decisions. `Branch`, `ReasonCode` and
the other routing types stay in `router.py` (CLAUDE.md rule 4).
"""

from __future__ import annotations


from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    SecretStr,
    field_serializer,
    model_validator,
)

from apps.tickets.domain.patterns import PIILevel


# --- Wire schema of POST /v1/analyze (spec §6) --------------------------
#
# ai-engine defines the same shapes in ai_engine/schemas.py. There is no
# shared package: each service is deployed on its own, so change both sides
# in the same PR. Cross-service integration tests are meant to catch drift;
# until they exist, nothing does (ADR-0010).
#
# Every LLM-authored field carries a `proposed_` (or `self_`) prefix. When the
# router reads `proposal.proposed_intent`, the name itself is the reminder
# that it is a suggestion, not a decision (ADR-0001, ADR-0003). Proposals
# carry no category since propose.v8: Jev chooses it (ADR-0017), and only
# router.py may write the non-prefixed `category` column on `tickets`.
# `InsufficientContext` is a legitimate variant, not an error path: the
# model needs a lawful way to say "I don't know", or it fabricates.


class CategoryOption(BaseModel):
    """A category Jev may choose: its slug and what it means (ADR-0049)."""

    model_config = ConfigDict(frozen=True)

    slug: str = Field(min_length=1, max_length=20)
    description: str = Field(min_length=1)


class RunbookOption(BaseModel):
    """An active, approved catalog runbook the triage LLM may propose (F12)."""

    model_config = ConfigDict(frozen=True)

    code: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    required_fields: list[str] = Field(default_factory=list)
    target_rule: str = "any"
    risk: str = "low"
    allowed_groups: list[str] = Field(default_factory=list)


class PriorTurn(BaseModel):
    """An earlier turn of the same chat conversation, masked as stored (ADR-0034)."""

    model_config = ConfigDict(frozen=True)

    question_masked: str


class TicketMasked(BaseModel):
    """The only thing allowed to flow into the AI engine.

    `frozen=True` is deliberate: once masked, nothing downstream may edit the
    content. `placeholder_keys` carries keys only ("[EMAIL_1]"), never
    values — recovering a real value requires the quarantine endpoint and
    is logged (`pii_access_log`).
    """

    model_config = ConfigDict(frozen=True)

    ticket_public_id: str
    subject_masked: str
    body_masked: str
    pii_level: PIILevel
    placeholder_keys: list[str] = Field(default_factory=list)
    # Context for the draft and the proposal only; never a trust signal or router input.
    prior_turns: list[PriorTurn] = Field(default_factory=list)


class NoRunbookProposal(BaseModel):
    """No runbook applies and the ticket says enough to work on."""

    proposed_intent: Literal["no_runbook"]
    rationale: str


class RunbookProposal(BaseModel):
    proposed_intent: Literal["runbook"]
    runbook_id: str
    draft_payload: dict[str, Any]  # NEVER executed directly


class InsufficientContext(BaseModel):
    proposed_intent: Literal["insufficient_context"]
    missing_information: str


LLMProposal = Annotated[
    NoRunbookProposal | RunbookProposal | InsufficientContext,
    Field(discriminator="proposed_intent"),
]


class LLMProposalEnvelope(RootModel[LLMProposal]):
    """
    RootModel because the LLM's output *is* the union, not a wrapper around
    it. `.root` gives back the narrowed instance. The discriminator lets
    Pydantic dispatch by lookup table instead of trying each member in
    turn — faster, and error messages point at the right variant.
    """

    root: LLMProposal


class RetrievalSignals(BaseModel):
    # Jev's probabilities, the reranker's (ADR-0026): the scale retrieval.floor is set on.
    rerank_top1: float = Field(ge=0, le=1)
    rerank_margin: float = Field(ge=0, le=1)  # top1 - top2
    docs_above_floor: int = Field(ge=0)
    # Chunks the cross-encoder scored: fused candidates plus link expansion (ADR-0018).
    pool_size: int = Field(default=0, ge=0)
    # Jev's confidence in its rerank choice (ADR-0026); 0.0: not asked.
    rerank_confidence: float = Field(default=0.0, ge=0, le=1)
    # Jev chose `none` over the shortlist: refused before the LLM (ADR-0026).
    rerank_chose_none: bool = False
    # Jev's probability that some passage fixes the ticket; the floor reads it (ADR-0026).
    rerank_total: float = Field(default=0.0, ge=0, le=1)


# The reasons a ticket the agent handed off may carry: router.py's AGENT_HANDOFF_REASONS.
AgentHandoffReason = Literal[
    "agent_step_limit",
    "agent_tool_limit",
    "agent_budget_exceeded",
    "agent_tool_failed",
    "agent_tool_outcome_unknown",
    "agent_injection_detected",
    "agent_injection_in_result",
    "agent_model_unavailable",
    "agent_schema_invalid",
    "agent_mask_failed",
    "agent_pii_critical",
    "agent_engine_unavailable",
    "agent_needs_staff",
    "agent_decision_low_confidence",
    "agent_unresolved",
    "agent_guard_unmet",
]


class PolicySignals(BaseModel):
    """Hard gates. Boolean logic — deliberately NOT part of the trust score."""

    pii_level: PIILevel
    injection_detected: bool
    mass_incident: bool
    # The agent's reason for handing this ticket to a person (F15).
    agent_handoff_reason: AgentHandoffReason | None = None


class TagScoreOut(BaseModel):
    slug: str
    score: float = Field(ge=0, le=1)


class ClassificationSignals(BaseModel):
    """Jev's chosen category (ADR-0017), and the ticket's tags: that choice first, then the
    extra tags its yes/no questions scored high enough (ADR-0080)."""

    category_choice: str | None
    category_confidence: float = Field(ge=0, le=1)
    tags: list[TagScoreOut] = Field(default_factory=list)


class EngineSignals(BaseModel):
    """What ai-engine found about one ticket: the wire shape of
    `AIRunResponse.signals`. core-api adds what it knows itself (the PII
    level, mass incidents, the agent's hand-off) to build `TrustSignals`
    (`apps/tickets/services/pipeline.py::trust_signals`)."""

    retrieval: RetrievalSignals
    classification: ClassificationSignals
    injection_detected: bool


class TrustSignals(BaseModel):
    """Everything the router reads about one run, and
    what `ai_runs.trust_signals` stores. Built by core-api: ai-engine's
    findings plus `policy`, which is core-api's own."""

    retrieval: RetrievalSignals
    policy: PolicySignals
    classification: ClassificationSignals


class AIRunRequest(BaseModel):
    """POST /v1/analyze body. Carries only the threshold the graph needs to
    make a refuse-before-LLM decision (retrieval floor) — routing thresholds
    stay in core-api."""

    request_id: str
    ticket: TicketMasked
    # thresholds.yaml `retrieval.floor`, on Jev's scale (ADR-0015).
    retrieval_floor: float = Field(ge=0, le=1)
    # The active categories Jev chooses among (ADR-0049).
    categories: list[CategoryOption] = Field(min_length=1)
    # thresholds.yaml `classification`: the extra tags beside Jev's choice (ADR-0080).
    min_tag_score: float = Field(ge=0, le=1)
    max_tags: int = Field(ge=1)
    # The active, approved catalog runbooks the LLM may propose (F12).
    runbooks: list[RunbookOption] = Field(default_factory=list)
    prompt_version: str = "propose.v12"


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


# --- Wire schema of POST /v1/embed and POST /v1/pii/detect (ADR-0012) ---

# The width of every `vector(1024)` column (bge-m3; ADR-0009). A property of
# the schema, so not configuration: changing it needs a migration.
EMBED_DIM = 1024


class EmbedRequest(BaseModel):
    text: str


class EmbedResponse(BaseModel):
    """`model` is what produced the vector, stored with each ticket
    embedding, so core-api keeps no copy of the embedding model name."""

    vector: list[float]
    model: str


class PiiDetectRequest(BaseModel):
    """RAW, unmasked text: the one exception to "only masked text enters
    ai-engine" (ADR-0012)."""

    text: str


class PiiDetectResponse(BaseModel):
    spans: list[str]


# --- Wire schema of POST /v1/agent/turn (F15, ADR-0046) ---------------------
#
# ai-engine defines the same shapes in ai_engine/schemas.py and
# graph/agent_state.py. `AgentStopReason` is ai-engine's vocabulary; core-api
# maps each to a `ReasonCode` in router.py, never the other way round.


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
    # Why the search stopped before retrieving; None when it ran (ADR-0053).
    stopped: Literal["injection", "mask_failed"] | None = None
    hits: list[KbSearchHit] = Field(default_factory=list)
    rerank_total: float = 0.0


class AgentLimits(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_steps: int = Field(ge=1)
    max_tool_calls: int = Field(ge=0)
    # Reads count against this when it is set, and writes against max_tool_calls (FR-F17-011).
    max_read_calls: int | None = Field(default=None, ge=0)
    max_model_tokens: int = Field(ge=1)
    max_choices: int = Field(ge=1)
    max_handoff_summary_chars: int = Field(ge=1)
    # The probability below which Jev's choice of a step hands the turn off; None for none (ADR-0052).
    min_decision_confidence: float | None = Field(default=None, ge=0, le=1)
    # The probability at which Jev's yes/no puts a ref on a reply's card; None for the model's own (ADR-0052).
    min_choice_confidence: float | None = Field(default=None, ge=0, le=1)
    # The guard refusals a turn may take before the next one hands it off (ADR-0054).
    max_guard_refusals: int = Field(ge=0)
    # Pending confirm changes one turn may propose as a group (ADR-0047).
    max_actions: int = Field(default=1, ge=1)
    # Seconds after which the turn makes no further step; None for no limit.
    max_seconds: float | None = Field(default=None, gt=0)


class AgentStopReason(StrEnum):
    STEP_LIMIT = "step_limit"
    TOOL_LIMIT = "tool_limit"
    BUDGET = "budget"
    TOOL_FAILED = "tool_failed"
    TOOL_OUTCOME_UNKNOWN = "tool_outcome_unknown"
    INJECTION = "injection"
    INJECTION_IN_RESULT = "injection_in_result"
    MODEL_UNAVAILABLE = "model_unavailable"
    SCHEMA_INVALID = "schema_invalid"
    TOKEN_REFUSED = "token_refused"
    NEEDS_STAFF = "needs_staff"
    UNRESOLVED = "unresolved"
    DECISION_LOW_CONFIDENCE = "decision_low_confidence"
    GUARD_UNMET = "guard_unmet"


class AgentChoice(BaseModel):
    """An item a turn's tool results offered, as a button: what it is, its id and its label."""

    model_config = ConfigDict(frozen=True)

    kind: str
    id: str
    label: str


class AgentEarlierTurn(BaseModel):
    model_config = ConfigDict(frozen=True)

    message_masked: str
    reply: str
    # The choices the turn's card offered, without "Something else" (BR-F15-21).
    choices: list[AgentChoice] = Field(default_factory=list)


class AgentStep(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int
    tool: str
    arguments: dict[str, Any]
    method: str
    path: str
    status_code: int | None
    outcome: Literal["ok", "refused", "confirmation_required", "drafted", "failed", "unknown"]
    action_id: UUID | None = None
    injection_flagged: bool = False
    # Whether the step's tool is `read` tier, whatever its method (F17).
    read: bool = False


class AgentCatalogMetric(BaseModel):
    """A metric a query may name: its kind, what it shows and the labels it may be filtered by."""

    model_config = ConfigDict(frozen=True)

    name: str
    kind: str
    help: str
    labels: list[str] = []


class AgentCatalogEntry(BaseModel):
    """A log dataset or a log or trace field a query may name, and what it holds."""

    model_config = ConfigDict(frozen=True)

    name: str
    help: str


class AgentCatalog(BaseModel):
    """The query catalog of the turn's surface: what a metric, log or trace query may name,
    and its caps (ADR-0052 decision 10)."""

    model_config = ConfigDict(frozen=True)

    metrics: list[AgentCatalogMetric] = []
    range_functions: dict[str, str] = {}
    aggregations: list[str] = []
    log_datasets: list[AgentCatalogEntry] = []
    log_fields: list[AgentCatalogEntry] = []
    trace_fields: list[AgentCatalogEntry] = []
    promql_functions: list[str] = []
    promql_aggregations: list[str] = []
    caps: dict[str, int] = {}


class AgentPageContext(BaseModel):
    """Structured non-PII UI context of the console page the person has open."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str
    page_label: str = ""
    entity_kind: (
        Literal[
            "ticket",
            "review_item",
            "incident",
            "kb_draft",
            "kb_entity",
            "server",
            "volume",
            "network",
            "security_group",
            "team",
            "security_alert",
        ]
        | None
    ) = None
    entity_id: str | None = None
    query: dict[str, str] = Field(default_factory=dict)
    visible_ids: list[str] = Field(default_factory=list)
    summary: dict[str, str] = Field(default_factory=dict)


class AgentTurnRequest(BaseModel):
    """The surface's tools, never the person's access (BR-F15-16)."""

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
    # The surface's query catalog, for a person who may query it.
    catalog: AgentCatalog | None = None
    page_context: AgentPageContext | None = None

    @field_serializer("token", when_used="json")
    def reveal_token(self, token: SecretStr) -> str:
        """The token itself, in the body sent to ai-engine."""
        return token.get_secret_value()


class GuardRefusal(BaseModel):
    """One refusal of the agent's guard: its step, rule and what was missing (ADR-0054)."""

    model_config = ConfigDict(frozen=True)

    step: int = Field(ge=1)
    rule: Literal["R1", "R2"]
    subject: str


class AgentDecision(BaseModel):
    """Jev's choice of one step: the step, the option it chose and that option's probability
    (ADR-0052)."""

    model_config = ConfigDict(frozen=True)

    step: int = Field(ge=1)
    option: str
    confidence: float = Field(ge=0, le=1)
    # For a reply Jev chose: its probability, per item the turn offered, that the card shows it.
    offers: dict[str, float] = Field(default_factory=dict)
    # For a reply Jev chose: its probability that the results answer the person.
    answered: float | None = None
    # The option Jev chose when code took `option` instead.
    instead_of: str | None = None


class AgentTurnResponse(BaseModel):
    outcome: Literal["replied", "awaiting_confirmation", "handed_off"]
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


# --- POST /v1/optimize-category-description ----------------------------------


class LabeledMaskedCase(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    subject_masked: str
    body_masked: str
    category: str = Field(default="", max_length=20)
    tags: list[str] = Field(default_factory=list)
    page_title: str | None = None

    @model_validator(mode="after")
    def _sync_tags_and_category(self) -> LabeledMaskedCase:
        cleaned = [t.strip() for t in self.tags if t and t.strip()]
        if not cleaned and self.category:
            cleaned = [self.category.strip()]
        if not cleaned:
            raise ValueError("LabeledMaskedCase requires at least one tag or category")
        self.tags = list(dict.fromkeys(cleaned))
        if not self.category:
            self.category = self.tags[0]
        return self


class CategoryOptimizeRequest(BaseModel):
    target_slug: str = Field(min_length=1, max_length=20)
    initial_description: str = Field(min_length=1, max_length=2000)
    categories: list[CategoryOption] = Field(min_length=1)
    min_confidence: float = Field(ge=0, le=1)
    min_tag_score: float = Field(ge=0, le=1)
    max_tags: int = Field(ge=1)
    train_cases: list[LabeledMaskedCase] = Field(default_factory=list)
    val_cases: list[LabeledMaskedCase] = Field(min_length=1)
    test_cases: list[LabeledMaskedCase] = Field(default_factory=list)
    mode: Literal["eval_and_improve", "eval_only", "test_wording"] = "eval_and_improve"
    # The person's own wording, scored beside `initial_description` in `test_wording` mode.
    candidate_description: str = Field(default="", max_length=2000)
    rounds: int = Field(default=2, ge=1, le=5)
    candidates_per_round: int = Field(default=2, ge=1, le=4)
    max_description_chars: int = Field(default=1000, ge=100, le=2000)


class CategoryMetricsOut(BaseModel):
    precision: float
    recall: float
    f1: float
    tp: int
    fp: int
    fn: int
    support: int


class SampleMisclassificationOut(BaseModel):
    id: str
    subject_masked: str
    truth: str
    predicted: str
    confidence: float


class EvalMetricsOut(BaseModel):
    target_f1: float | None = None
    min_f1: float
    macro_f1: float
    micro_f1: float = 0.0
    stolen_count: int
    missed_count: int
    border_overlap_count: int = 0
    border_overlap_pairs: dict[str, int] = Field(default_factory=dict)
    mean_truth_prob: float
    above_threshold_rate: float
    per_category: dict[str, CategoryMetricsOut]
    sample_misclassifications: list[SampleMisclassificationOut] = Field(default_factory=list)


class OptimizeCandidateOut(BaseModel):
    round_index: int
    candidate_index: int
    diagnosis: str
    description: str
    accepted: bool
    skipped_reason: str | None = None
    val_score: float | None = None
    val_metrics: EvalMetricsOut | None = None


class OptimizeRoundOut(BaseModel):
    round_index: int
    candidates: list[OptimizeCandidateOut]
    best_val_score: float


class CategoryOptimizeResponse(BaseModel):
    target_slug: str
    mode: Literal["eval_and_improve", "eval_only", "regression_only", "test_wording"]
    initial_description: str
    suggested_description: str
    improved: bool
    baseline_metrics: EvalMetricsOut
    suggested_metrics: EvalMetricsOut
    # Tickets only the suggested description tags correctly, and only the initial one.
    fixed: list[SampleMisclassificationOut] = Field(default_factory=list)
    broken: list[SampleMisclassificationOut] = Field(default_factory=list)
    rounds: list[OptimizeRoundOut] = Field(default_factory=list)
    jev_calls: int = 0
    llm_calls: int = 0
    cost_usd: float = 0.0


# --- POST /v1/generate-category-seeds ----------------------------------------


class GenerateCategorySeedsRequest(BaseModel):
    target_slug: str = Field(min_length=1, max_length=20)
    target_name: str = Field(min_length=1, max_length=100)
    target_description: str = Field(min_length=1, max_length=2000)
    other_categories: list[CategoryOption] = Field(default_factory=list)
    count: int = Field(default=16, ge=3, le=20)
    max_review_rounds: int = Field(default=2, ge=0, le=3)


class SyntheticSeedOut(BaseModel):
    subject: str
    body: str
    difficulty: Literal["clear", "borderline"] = "clear"
    review_status: Literal["passed", "auto_fixed", "needs_review"] = "passed"
    review_note: str = ""


class SeedReviewSummaryOut(BaseModel):
    total_generated: int
    passed_first_try: int
    auto_fixed: int
    rejected_and_replaced: int
    review_rounds: int


class GenerateCategorySeedsResponse(BaseModel):
    examples: list[SyntheticSeedOut]
    review_summary: SeedReviewSummaryOut | None = None
    llm_calls: int = 1
    cost_usd: float = 0.0


# --- Runbook plan drafting (F23, ADR-0079) ---------------------------------
# Mirrored in ai-engine `schemas.py`; change both in the same PR (hard rule 4).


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
