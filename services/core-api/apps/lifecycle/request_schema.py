"""Request shapes for the lifecycle endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from ninja import Field, Schema
from pydantic import StringConstraints, field_validator, model_validator

from apps.lifecycle.domain.rules import EventCode, FieldType, RuleCode
from apps.lifecycle.domain.vocabulary import ActionCode, Position, StatusKind, TransitionPolicy
from apps.sla.models import Priority
from apps.tickets.domain.router import Branch

COLOR = r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$"
Point = Literal["1", "2", "3", "4", "5", "6", "7", "8"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
# Canvas coordinates: finite, and small enough to fit `coordinates`.
Coordinate = Annotated[float, Field(allow_inf_nan=False, ge=-1_000_000, le=1_000_000)]


def has_nul(value: Any) -> bool:
    """Whether a NUL character hides anywhere in `value`; Postgres text cannot store one."""
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(has_nul(k) or has_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(has_nul(v) for v in value)
    return False


class In(Schema):
    """A lifecycle request body: no NUL characters anywhere in it."""

    @model_validator(mode="after")
    def no_nul(self) -> Any:
        if has_nul(self.model_dump(mode="json")):
            raise ValueError("text may not contain NUL characters")
        return self


def clean_options(options: list[str]) -> list[str]:
    """Select options stripped, none blank and none twice."""
    cleaned = [o.strip() for o in options]
    if any(not o for o in cleaned) or len(set(cleaned)) != len(cleaned):
        raise ValueError("options must be distinct and not blank")
    return cleaned


class ReorderIn(In):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class WorkflowIn(In):
    name: Name
    description: str = ""
    transition_policy: TransitionPolicy = TransitionPolicy.STRICT
    is_default: bool = False


class WorkflowPatch(In):
    name: Name | None = None
    description: str | None = None
    transition_policy: TransitionPolicy | None = None
    is_default: Literal[True] | None = None


class ActionIn(In):
    action: ActionCode
    params: dict[str, Any] = {}
    position: Position = Position.AFTER
    is_active: bool = True


class StatusIn(In):
    name: Name
    kind: StatusKind = StatusKind.ACTIVE
    color: str | None = Field(default=None, pattern=COLOR)
    coordinates: str | None = Field(default=None, pattern=r"^-?\d+\|-?\d+$")
    actions: list[ActionIn] = Field(default=[], max_length=50)


class StatusPatch(In):
    name: Name | None = None
    kind: StatusKind | None = None
    color: str | None = Field(default=None, pattern=COLOR)
    coordinates: str | None = Field(default=None, pattern=r"^-?\d+\|-?\d+$")
    actions: list[ActionIn] | None = Field(default=None, max_length=50)


class PositionIn(In):
    x: Coordinate
    y: Coordinate


class RuleIn(In):
    field_id: uuid.UUID
    rule: RuleCode
    params: dict[str, Any] = {}
    is_active: bool = True


class TransitionIn(In):
    from_status_id: uuid.UUID
    to_status_id: uuid.UUID
    name: Name
    point_start: Point = "3"
    point_end: Point = "7"
    is_bidirectional: bool = False
    rules: list[RuleIn] = Field(default=[], max_length=50)
    actions: list[ActionIn] = Field(default=[], max_length=50)

    @model_validator(mode="after")
    def not_a_loop(self) -> TransitionIn:
        if self.from_status_id == self.to_status_id:
            raise ValueError("a transition must lead to a different status")
        return self


class TransitionPatch(In):
    name: Name | None = None
    point_start: Point | None = None
    point_end: Point | None = None
    is_bidirectional: bool | None = None
    rules: list[RuleIn] | None = Field(default=None, max_length=50)
    actions: list[ActionIn] | None = Field(default=None, max_length=50)


class FieldRuleIn(In):
    rule: RuleCode
    params: dict[str, Any] = {}
    is_active: bool = True


class FieldEventIn(In):
    event: EventCode
    params: dict[str, Any] = {}
    is_active: bool = True
    actions: list[ActionIn] = Field(default=[], max_length=50)


class FieldIn(In):
    name: Name
    field_type: FieldType
    options: list[str] = Field(default=[], max_length=200)
    order: int = 0

    @field_validator("options")
    @classmethod
    def distinct_options(cls, options: list[str]) -> list[str]:
        return clean_options(options)

    rules: list[FieldRuleIn] = Field(default=[], max_length=50)
    events: list[FieldEventIn] = Field(default=[], max_length=50)


class FieldPatch(In):
    name: Name | None = None
    options: list[str] | None = Field(default=None, max_length=200)
    order: int | None = None

    @field_validator("options")
    @classmethod
    def distinct_options(cls, options: list[str] | None) -> list[str] | None:
        return None if options is None else clean_options(options)

    rules: list[FieldRuleIn] | None = Field(default=None, max_length=50)
    events: list[FieldEventIn] | None = Field(default=None, max_length=50)


class MoveIn(In):
    status_id: uuid.UUID
    expected_version: int | None = None
    force: bool = False
    # Saved with the move, or not at all.
    values: dict[uuid.UUID, Any] = Field(default_factory=dict, max_length=100)
    # A public reply sent with the move.
    reply: str = Field(default="", max_length=10_000)
    # The reply draft the reply was written from (F22).
    reply_draft_id: uuid.UUID | None = None


class FieldValuesIn(In):
    values: dict[uuid.UUID, Any] = Field(max_length=100)


class ValidateFieldsIn(In):
    workflow_id: uuid.UUID
    values: dict[uuid.UUID, Any] = Field(max_length=100)


class AdoptIn(In):
    source_workflow_id: uuid.UUID
    status_mapping: dict[uuid.UUID, uuid.UUID] = {}


class ChangeWorkflowIn(In):
    status_id: uuid.UUID


class CallbackIn(In):
    success: bool
    message: str = Field(default="", max_length=2000)
    output: dict[str, Any] | None = None


# ── workflow triggers (ADR-0058) ──

Reason = Annotated[str, StringConstraints(max_length=500)]
CategoryKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]


class WorkflowTriggerIn(In):
    """A new trigger on a workflow; a key left out or null matches any."""

    category: CategoryKey | None = None
    branch: Branch | None = None
    priority: Priority | None = None
    is_active: bool = True
    reason: Reason = ""


class WorkflowTriggerPatch(In):
    """A change to a trigger; a key sent as null matches any, one left out is kept."""

    category: CategoryKey | None = None
    branch: Branch | None = None
    priority: Priority | None = None
    is_active: bool | None = None
    reason: Reason = ""


class WorkflowTriggerDeleteIn(In):
    reason: Reason = ""


# ── workflow event rules (F19, ADR-0063) ──


class ConditionClauseIn(In):
    path: str = Field(min_length=1, max_length=120)
    op: str = Field(min_length=1, max_length=20)
    value: Any = None


class EventRuleIn(In):
    name: Name
    event: str = Field(min_length=1, max_length=60)
    status_id: uuid.UUID | None = None
    conditions: list[ConditionClauseIn] = Field(default=[], max_length=30)
    actions: list[ActionIn] = Field(min_length=1, max_length=50)
    order: int = 0
    is_active: bool = True
    reason: Reason = ""


class EventRulePatch(In):
    name: Name | None = None
    event: str | None = Field(default=None, min_length=1, max_length=60)
    status_id: uuid.UUID | None = None
    conditions: list[ConditionClauseIn] | None = Field(default=None, max_length=30)
    actions: list[ActionIn] | None = Field(default=None, min_length=1, max_length=50)
    order: int | None = None
    is_active: bool | None = None
    reason: Reason = ""


class EventRuleDeleteIn(In):
    reason: Reason = ""


# ── idle timers (F19) ──


class IdleTimerIn(In):
    status_key: str = Field(min_length=1, max_length=20)
    business_minutes: int = Field(ge=1, le=525_600)
    repeat: bool = False
    reason: Reason = ""


class IdleTimerPatch(In):
    is_active: bool | None = None
    repeat: bool | None = None
    reason: Reason = ""


class IdleTimerDeleteIn(In):
    reason: Reason = ""


# ── workflow simulator ──


class SimTicketStateIn(In):
    public_id: str = "TKT-DEMO-001"
    subject: str = "Demo ticket"
    body: str = "Simulated ticket for workflow testing."
    category: str | None = None
    branch: Branch | None = None
    priority: Priority = Priority.P3
    assigned_team: str | None = None
    assignee: str | None = None
    reporter: str = "demo.requester"
    reporter_email: str = "demo.requester@example.com"
    customer_tier: str = "standard"
    routing_reason_code: str | None = None
    held_by_security: bool = False
    text_withheld: bool = False
    status_id: uuid.UUID | None = None
    status_key: str | None = None
    status_name: str | None = None
    status_kind: str | None = None
    sla_state: Literal["not_started", "running", "paused", "stopped"] = "not_started"
    fields: dict[str, Any] = Field(default_factory=dict)
    timer_occurrences: dict[str, int] = Field(default_factory=dict)
    visited_status_ids: list[str] = Field(default_factory=list)
    traversed_transition_ids: list[str] = Field(default_factory=list)


class SimulateIn(In):
    command: Literal["init", "move", "set_fields", "fire_event", "fire_idle_timer"]
    state: SimTicketStateIn = Field(default_factory=SimTicketStateIn)
    target_status_id: uuid.UUID | None = None
    field_updates: dict[str, Any] = Field(default_factory=dict)
    event_name: str | None = None
    event_data: dict[str, Any] = Field(default_factory=dict)
    timer_id: uuid.UUID | None = None
    simulate_before_abort: bool = False
