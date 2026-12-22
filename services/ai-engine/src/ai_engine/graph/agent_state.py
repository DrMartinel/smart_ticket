"""
AgentState (spec F15 §g, §h.6) and the value types the agent graph carries.
Mirrored in core-api's infrastructure/dtos.py, with no shared package:
change both in the same PR (ADR-0010).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class AgentLimits(BaseModel):
    """The turn's caps, from core-api's `thresholds.yaml` `agent:` section. With
    `max_read_calls` set, reads count against it and writes against `max_tool_calls`;
    without it, every call counts against `max_tool_calls` (F17 FR-F17-011)."""

    model_config = ConfigDict(frozen=True)

    max_steps: int = Field(ge=1)
    max_tool_calls: int = Field(ge=0)
    max_read_calls: int | None = Field(default=None, ge=0)
    max_model_tokens: int = Field(ge=1)
    max_choices: int = Field(ge=1)
    max_handoff_summary_chars: int = Field(ge=1)
    # The probability below which Jev's choice of a step hands the turn off (ADR-0052).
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
    """Why a turn handed off. core-api maps each to a `ReasonCode`."""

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
    # The person asked for a change none of their tools makes (BR-F15-23).
    NEEDS_STAFF = "needs_staff"
    # The tools and the knowledge base could not resolve the person's problem (ADR-0053).
    UNRESOLVED = "unresolved"
    # Jev chose the step with a probability below `min_decision_confidence` (ADR-0052).
    DECISION_LOW_CONFIDENCE = "decision_low_confidence"
    # The guard refused the turn's reply or change more often than `max_guard_refusals` (ADR-0054).
    GUARD_UNMET = "guard_unmet"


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


class GuardRefusal(BaseModel):
    """One refusal of the guard: the step it refused, the rule and what was missing (ADR-0054)."""

    model_config = ConfigDict(frozen=True)

    step: int = Field(ge=1)
    rule: Literal["R1", "R2"]
    # The item a reply had not read (R1), or the target id no result issued (R2).
    subject: str


class AgentChoice(BaseModel):
    """An item a tool result offered the person to pick: what it is, its id and its label."""

    model_config = ConfigDict(frozen=True)

    kind: str
    id: str
    label: str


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


class AgentEarlierTurn(BaseModel):
    """An earlier turn of the same agent conversation: the masked message, the
    reply core-api built for it and the choices its card offered."""

    model_config = ConfigDict(frozen=True)

    message_masked: str
    reply: str
    choices: list[AgentChoice] = []


StepOutcome = Literal["ok", "refused", "confirmation_required", "drafted", "failed", "unknown"]


class AgentStep(BaseModel):
    """One tool call: what was sent and what core-api answered. No result body."""

    model_config = ConfigDict(frozen=True)

    seq: int
    tool: str
    arguments: dict[str, Any]
    method: str
    path: str
    status_code: int | None
    outcome: StepOutcome
    action_id: UUID | None = None
    injection_flagged: bool = False
    # Whether the step's tool is `read` tier, whatever its method (F17).
    read: bool = False


class Exchange(BaseModel):
    """One tool call as the model reads it on its next step: the call and the
    projected result."""

    model_config = ConfigDict(frozen=True)

    tool: str
    arguments: dict[str, Any]
    status: int
    result: Any


class PendingCall(BaseModel):
    """The tool call `choose_action` validated for `call_tool` to make."""

    model_config = ConfigDict(frozen=True)

    tool: str
    arguments: dict[str, Any]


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


class AgentState(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # Input
    turn_id: UUID
    surface: Literal["chat", "console"]
    language: Literal["vi", "en"]
    message_masked: str
    earlier_turns: list[AgentEarlierTurn] = []
    limits: AgentLimits
    chat_conversation_id: UUID | None = None
    actor_id: UUID | None = None
    actor_username: str = ""
    token: SecretStr
    # The surface's query catalog, for a person who may query it (ADR-0052 decision 10).
    catalog: AgentCatalog | None = None
    page_context: AgentPageContext | None = None
    deadline: float | None = None  # on time.monotonic()'s clock

    # ScreenMessageNode
    injection_detected: bool = False

    # ChooseActionNode
    model_calls: int = 0
    pending_call: PendingCall | None = None
    reply: str = ""
    choices: list[AgentChoice] = []  # the reply's choices, resolved from `refs`
    proposed_handoff_summary: str | None = None  # a hand-off's summary for staff
    # The ticket a hand-off drafts for its person to check and send.
    proposed_ticket_subject: str | None = None
    proposed_ticket_body: str | None = None
    about: list[str] = []  # the refs the reply or hand-off says it is about (ADR-0054)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    model_used: str | None = None
    rejection: str | None = None  # why the model's last written action was invalid, for staff

    # CallToolNode
    exchanges: list[Exchange] = []
    steps: list[AgentStep] = []
    result_flagged: bool = False  # an untrusted field in some result tripped the screen
    awaiting_confirmation: bool = False
    refs: dict[str, AgentChoice] = {}  # every item the turn's results offered, by its `item_N`
    # Turn-local map of `person_N` handle -> username (BR-F16-04); never in prompts or logs.
    handles: dict[str, str] = {}
    decisions: list[AgentDecision] = []  # Jev's choice of each step, under AGENT_DECIDER=jev

    # CheckNode
    guard_refusals: int = 0
    refusals: list[GuardRefusal] = []

    # Any node that ends the turn early
    stop_reason: AgentStopReason | None = None
