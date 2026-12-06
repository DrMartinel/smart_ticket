"""Response shapes for the lifecycle endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from ninja import Schema

from apps.lifecycle.models import (
    IdleTimer,
    TicketFieldValue,
    Transfer,
    Workflow,
    WorkflowEventRule,
    WorkflowEventRuleRun,
    WorkflowTrigger,
)
from apps.lifecycle.domain.effects import EffectKind
from apps.lifecycle.domain.resolver import MapStep, MoveOption
from apps.lifecycle.services.engine import lifecycle


class ActionOut(Schema):
    id: uuid.UUID
    action: str
    params: dict[str, Any]
    position: str
    is_active: bool
    sort_order: int


class StatusOut(Schema):
    id: uuid.UUID
    workflow_id: uuid.UUID
    key: str
    name: str
    color: str
    order: int
    coordinates: str | None
    kind: str
    is_pipeline: bool
    actions: list[ActionOut]


class StatusBriefOut(Schema):
    id: uuid.UUID
    key: str
    name: str
    color: str
    kind: str
    is_pipeline: bool


class RuleOut(Schema):
    id: uuid.UUID
    field_id: uuid.UUID
    rule: str
    params: dict[str, Any]
    is_active: bool


class EventRuleOut(Schema):
    id: uuid.UUID
    workflow_id: uuid.UUID
    status_id: uuid.UUID | None
    status_key: str | None
    status_name: str | None
    name: str
    event: str
    conditions: list[dict[str, Any]]
    actions: list[ActionOut]
    order: int
    is_active: bool
    changed_by: str | None
    change_reason: str
    created_at: datetime
    updated_at: datetime

    @staticmethod
    def resolve_status_key(obj: WorkflowEventRule) -> str | None:
        return obj.status.key if obj.status else None

    @staticmethod
    def resolve_status_name(obj: WorkflowEventRule) -> str | None:
        return obj.status.name if obj.status else None

    @staticmethod
    def resolve_changed_by(obj: WorkflowEventRule) -> str | None:
        return obj.changed_by.username if obj.changed_by else None


class EventRuleRunOut(Schema):
    id: uuid.UUID
    event_rule_id: uuid.UUID
    rule_name: str
    status_key: str | None
    event: str
    event_id: uuid.UUID
    ticket_public_id: str
    outcome: str
    detail: dict[str, Any]
    created_at: datetime

    @staticmethod
    def resolve_rule_name(obj: WorkflowEventRuleRun) -> str:
        return obj.event_rule.name

    @staticmethod
    def resolve_status_key(obj: WorkflowEventRuleRun) -> str | None:
        return obj.event_rule.status.key if obj.event_rule.status else None

    @staticmethod
    def resolve_event(obj: WorkflowEventRuleRun) -> str:
        return obj.event_rule.event

    @staticmethod
    def resolve_ticket_public_id(obj: WorkflowEventRuleRun) -> str:
        return obj.ticket.public_id


class ConditionEventOut(Schema):
    code: str
    label_en: str
    label_vi: str


class ConditionPathOut(Schema):
    path: str
    label: str
    value_type: str


class ConditionCatalogOut(Schema):
    events: list[ConditionEventOut]
    paths: list[ConditionPathOut]
    operators: list[str]


class IdleTimerOut(Schema):
    id: uuid.UUID
    workflow_id: uuid.UUID
    status_key: str
    business_minutes: int
    repeat: bool
    is_active: bool
    changed_by: str | None
    change_reason: str
    updated_at: datetime

    @staticmethod
    def resolve_changed_by(obj: IdleTimer) -> str | None:
        return obj.changed_by.username if obj.changed_by else None


class TransitionOut(Schema):
    id: uuid.UUID
    workflow_id: uuid.UUID
    from_status_id: uuid.UUID
    to_status_id: uuid.UUID
    name: str
    point_start: str
    point_end: str
    is_bidirectional: bool
    rules: list[RuleOut]
    actions: list[ActionOut]


class FieldRuleOut(Schema):
    id: uuid.UUID
    rule: str
    params: dict[str, Any]
    is_active: bool


class FieldEventOut(Schema):
    id: uuid.UUID
    event: str
    params: dict[str, Any]
    is_active: bool
    actions: list[ActionOut]


class FieldOut(Schema):
    id: uuid.UUID
    workflow_id: uuid.UUID
    name: str
    field_type: str
    options: list[str]
    order: int
    rules: list[FieldRuleOut]
    events: list[FieldEventOut]


class WorkflowTriggerOut(Schema):
    id: uuid.UUID
    workflow_id: uuid.UUID
    category: str | None
    branch: str | None
    priority: str | None
    is_active: bool
    changed_by: str | None
    change_reason: str
    updated_at: datetime

    @staticmethod
    def resolve_category(trigger: WorkflowTrigger) -> str | None:
        return trigger.category_id

    @staticmethod
    def resolve_changed_by(trigger: WorkflowTrigger) -> str | None:
        return trigger.changed_by.username if trigger.changed_by else None


class WorkflowOut(Schema):
    id: uuid.UUID
    name: str
    description: str
    transition_policy: str
    is_default: bool
    created_at: datetime
    updated_at: datetime
    triggers: list[WorkflowTriggerOut]

    @staticmethod
    def resolve_triggers(workflow: Workflow) -> list[WorkflowTrigger]:
        return list(workflow.triggers.all())


class WorkflowDetailOut(WorkflowOut):
    statuses: list[StatusOut]
    transitions: list[TransitionOut]
    fields: list[FieldOut]
    event_rules: list[EventRuleOut] = []
    idle_timers: list[IdleTimerOut] = []


class ActionParamOut(Schema):
    name: str
    description: str
    type: str
    required: bool


class RuleSpecOut(Schema):
    code: str
    name: str
    description: str
    err_message: str
    params: list[str]
    field_types: list[str]


class EventSpecOut(Schema):
    code: str
    name: str
    description: str
    params: list[str]


class ActionSpecOut(Schema):
    code: str
    name: str
    description: str
    blocking: bool
    phases: list[str]
    params: list[ActionParamOut]


class CatalogOut(Schema):
    field_types: list[str]
    rules: list[RuleSpecOut]
    events: list[EventSpecOut]
    actions: list[ActionSpecOut]
    variables: dict[str, str]


class MoveNeedOut(Schema):
    """One rule a ticket's field must meet before a move."""

    field_id: uuid.UUID
    rule: str
    params: dict[str, Any]
    is_met: bool


class MoveEffectOut(Schema):
    """One thing a move does besides changing the status."""

    kind: EffectKind
    text: str


class MoveOptionOut(Schema):
    status: StatusBriefOut
    transition_id: uuid.UUID | None
    transition_name: str | None
    direction: str | None
    rule_count: int
    needs: list[MoveNeedOut]
    is_usual: bool
    waits: bool
    effects: list[MoveEffectOut] = []

    @staticmethod
    def resolve_transition_id(obj: MoveOption) -> uuid.UUID | None:
        return obj.transition.id if obj.transition else None

    @staticmethod
    def resolve_transition_name(obj: MoveOption) -> str | None:
        return obj.name

    @staticmethod
    def resolve_direction(obj: MoveOption) -> str | None:
        return obj.direction.value if obj.direction else None

    @staticmethod
    def resolve_rule_count(obj: MoveOption) -> int:
        if obj.transition is None:
            return 0
        return sum(1 for r in obj.transition.rules.all() if r.is_active)


class FieldValueOut(Schema):
    field_id: uuid.UUID
    field_name: str
    value: Any

    @staticmethod
    def resolve_field_name(obj: TicketFieldValue) -> str:
        return obj.field.name


class TicketFieldOut(Schema):
    id: uuid.UUID
    name: str
    field_type: str
    options: list[str]
    order: int
    rules: list[FieldRuleOut]


class MapStepOut(Schema):
    """A status on a workflow's main line, and the ones that branch off it."""

    status: StatusBriefOut
    side: list[StatusBriefOut]


class TicketLifecycleOut(Schema):
    public_id: str
    status: str
    workflow_id: uuid.UUID | None
    workflow_name: str | None
    workflow_status: StatusBriefOut | None
    version: int
    waiting_transform: bool
    resolved_at: datetime | None
    fields: list[TicketFieldOut]
    field_values: list[FieldValueOut]
    map: list[MapStepOut]

    @staticmethod
    def resolve_map(obj: Any) -> list[MapStep]:
        return lifecycle.map_of(obj)

    @staticmethod
    def resolve_workflow_id(obj: Any) -> uuid.UUID | None:
        return obj.workflow_status.workflow_id if obj.workflow_status else None

    @staticmethod
    def resolve_workflow_name(obj: Any) -> str | None:
        return obj.workflow_status.workflow.name if obj.workflow_status else None

    @staticmethod
    def resolve_fields(obj: Any) -> list[Any]:
        if not obj.workflow_status:
            return []
        return sorted(
            obj.workflow_status.workflow.fields.all(),
            key=lambda f: (f.order, f.name),
        )


class ActionRunOut(Schema):
    id: uuid.UUID
    action: str
    phase: str
    seq: int
    state: str
    attempt: int
    error_code: str | None
    error: str
    output: dict[str, Any] | None
    awaiting_until: datetime | None
    started_at: datetime | None
    finished_at: datetime | None


class TransferOut(Schema):
    id: uuid.UUID
    ticket_public_id: str
    before_status_name: str | None
    after_status_name: str | None
    actor_username: str | None
    trigger: str
    state: str
    direction: str | None
    failure_code: str | None
    failure_reason: str
    before_status_id: uuid.UUID | None
    after_status_id: uuid.UUID | None
    transition_id: uuid.UUID | None
    actor_id: uuid.UUID | None
    depth: int
    created_at: datetime
    committed_at: datetime | None
    finished_at: datetime | None
    runs: list[ActionRunOut]

    @staticmethod
    def resolve_ticket_public_id(obj: Transfer) -> str:
        return obj.ticket.public_id

    @staticmethod
    def resolve_before_status_name(obj: Transfer) -> str | None:
        return obj.before_status.name if obj.before_status else None

    @staticmethod
    def resolve_after_status_name(obj: Transfer) -> str | None:
        return obj.after_status.name if obj.after_status else None

    @staticmethod
    def resolve_actor_username(obj: Transfer) -> str | None:
        return obj.actor.username if obj.actor else None


class AdoptOut(Schema):
    moved: int
    skipped: int


class ViolationOut(Schema):
    field_id: str
    field_name: str
    rule_id: str
    rule: str
    message: str


class ValidationOut(Schema):
    valid: bool
    violations: list[ViolationOut]


class WorkflowTriggerPreviewOut(Schema):
    """The workflow the triggers would choose, none to stay in the current one; `selected_by` is
    a trigger's id, `default` or `current`."""

    workflow_id: uuid.UUID | None
    workflow_name: str | None
    selected_by: str
    trigger_id: uuid.UUID | None
    tied_workflows: list[str]


# ── workflow simulator ──


class SimTicketStateOut(Schema):
    public_id: str
    subject: str
    body: str
    category: str | None
    branch: str | None
    priority: str
    assigned_team: str | None
    assignee: str | None
    reporter: str
    reporter_email: str
    customer_tier: str
    routing_reason_code: str | None
    held_by_security: bool
    text_withheld: bool
    status_id: uuid.UUID | None
    status_key: str | None
    status_name: str | None
    status_kind: str | None
    sla_state: str
    fields: dict[str, Any]
    timer_occurrences: dict[str, int]
    visited_status_ids: list[str]
    traversed_transition_ids: list[str]


class SimTriggerMatchOut(Schema):
    matched_this_workflow: bool
    selected_workflow_id: uuid.UUID | None
    selected_workflow_name: str | None
    selected_by: str
    matched_trigger_id: uuid.UUID | None
    tied_workflow_ids: list[uuid.UUID]
    explanation: str


class SimRuleCheckOut(Schema):
    field_id: str
    field_name: str
    rule: str
    params: dict[str, Any]
    passed: bool
    message: str


class SimMoveOptionOut(Schema):
    status_id: uuid.UUID
    status_key: str
    status_name: str
    status_color: str
    status_kind: str
    pauses_sla: bool
    transition_id: uuid.UUID | None
    transition_name: str | None
    direction: str | None
    is_usual: bool
    allowed: bool
    waits: bool
    rules: list[SimRuleCheckOut]
    effects: list[dict[str, str]]


class SimArmedTimerOut(Schema):
    id: uuid.UUID
    status_key: str
    business_minutes: int
    repeat: bool
    next_occurrence: int


class SimTraceEntryOut(Schema):
    kind: str
    title: str
    detail: str = ""
    status: str = "info"
    phase: str | None = None
    data: dict[str, Any] = {}


class SimulateOut(Schema):
    state: SimTicketStateOut
    trigger_match: SimTriggerMatchOut
    moves: list[SimMoveOptionOut]
    armed_timers: list[SimArmedTimerOut]
    trace: list[SimTraceEntryOut]
