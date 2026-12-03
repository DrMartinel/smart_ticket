"""
Workflow configuration (workflows, statuses, transitions,
custom fields, rules, events, actions), the triggers that choose a ticket's
workflow at handoff, and the lifecycle's runtime records (transfers, action
runs). ADR-0028, ADR-0058.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import models
from django.db.models import F, Q, QuerySet

from apps.core.models import BaseModel
from apps.lifecycle.domain.rules import ConfiguredRule, EventCode, FieldType, RuleCode
from apps.lifecycle.domain.vocabulary import (
    OPEN_TRANSFER_STATES,
    ActionCode,
    EventRuleOutcome,
    TRIAGE_STATUSES,
    HANDOFF_STATUSES,
    Direction,
    FailureCode,
    Phase,
    PipelineStatus,
    Position,
    RunState,
    StatusKind,
    TransferState,
    TransitionPolicy,
    Trigger,
)

if TYPE_CHECKING:
    from apps.tickets.models import Ticket


def _choices(enum: Any) -> list[tuple[str, str]]:
    return [(m.value, m.value) for m in enum]


_PIPELINE_KEYS = frozenset(s.value for s in PipelineStatus)
_TRIAGE_KEYS = frozenset(s.value for s in TRIAGE_STATUSES)
_HANDOFF_KEYS = frozenset(s.value for s in HANDOFF_STATUSES)
_POINTS = [(str(i), str(i)) for i in range(1, 9)]
_PRIORITIES = [(p, p) for p in ("P1", "P2", "P3", "P4")]


class WorkflowManager(models.Manager["Workflow"]):
    def default(self) -> Workflow:
        """The workflow new tickets start in, seeded again if it has gone missing."""
        found = self.filter(is_default=True).first()
        if found is not None:
            return found
        from apps.lifecycle.seed import seed_default_workflow

        return seed_default_workflow(Workflow, WorkflowStatus)

    def with_triggers(self) -> QuerySet[Workflow]:
        """Every workflow with its triggers loaded."""
        return self.prefetch_related(
            models.Prefetch("triggers", queryset=WorkflowTrigger.objects.shown())
        )

    def of_ticket(self, ticket: Ticket) -> Workflow:
        """The workflow `ticket` is in; the default one for a ticket that predates workflows."""
        if ticket.workflow_status_id is None:
            return self.default()
        return self.get(statuses__id=ticket.workflow_status_id)


class Workflow(BaseModel):
    """A named set of statuses and transitions a ticket moves through."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default="")
    transition_policy = models.CharField(
        max_length=10, choices=_choices(TransitionPolicy), default=TransitionPolicy.STRICT.value
    )
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = WorkflowManager()

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_workflows"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["is_default"], condition=Q(is_default=True), name="uq_one_default_workflow"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class WorkflowStatusManager(models.Manager["WorkflowStatus"]):
    def of_ticket(self, ticket: Ticket) -> WorkflowStatus | None:
        """The status `ticket` is in; for a ticket that predates workflows, the default
        workflow's status with its `status` key, if there is one."""
        statuses = self.select_related("workflow")
        if ticket.workflow_status_id is not None:
            return statuses.get(pk=ticket.workflow_status_id)
        return statuses.filter(workflow__is_default=True, key=ticket.status).first()


class WorkflowStatus(BaseModel):
    """One stage of a workflow; `key` is what `Ticket.status` holds while a ticket is in it."""

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="statuses")
    kind = models.CharField(
        max_length=10, choices=_choices(StatusKind), default=StatusKind.ACTIVE.value
    )
    key = models.CharField(max_length=20)
    name = models.CharField(max_length=100)
    color = models.CharField(max_length=9)
    order = models.IntegerField(default=0)
    coordinates = models.CharField(max_length=50, null=True, blank=True)
    # Entering it pauses the ticket's SLA clocks; leaving resumes them (F1, BR-F1-07).
    pauses_sla = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = WorkflowStatusManager()

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_workflow_statuses"
        ordering = ["order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["workflow", "key"], name="uq_workflow_status_key"),
            models.UniqueConstraint(fields=["workflow", "name"], name="uq_workflow_status_name"),
        ]

    def __str__(self) -> str:
        return f"{self.workflow_id}:{self.key}"

    @property
    def is_backlog(self) -> bool:
        """Whether a ticket here has not been picked up yet."""
        return self.kind == StatusKind.BACKLOG.value

    @property
    def is_completed(self) -> bool:
        """Whether a ticket here is resolved."""
        return self.kind == StatusKind.COMPLETED.value

    @property
    def is_pipeline(self) -> bool:
        """Whether this is one of the statuses only the pipeline enters."""
        return self.key in _PIPELINE_KEYS

    @property
    def is_triage(self) -> bool:
        """Whether a ticket here belongs to the pipeline or its requester."""
        return self.key in _TRIAGE_KEYS

    @property
    def is_handoff(self) -> bool:
        """Whether a ticket here has just been handed off to people."""
        return self.key in _HANDOFF_KEYS


class Transition(BaseModel):
    """A move a person may make from one status to another, with its gates and automation."""

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="transitions")
    from_status = models.ForeignKey(
        WorkflowStatus, on_delete=models.CASCADE, related_name="outgoing"
    )
    to_status = models.ForeignKey(WorkflowStatus, on_delete=models.CASCADE, related_name="incoming")
    name = models.CharField(max_length=100)
    point_start = models.CharField(max_length=1, choices=_POINTS, default="3")
    point_end = models.CharField(max_length=1, choices=_POINTS, default="7")
    is_bidirectional = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_transitions"
        constraints = [
            models.CheckConstraint(
                condition=~Q(from_status=F("to_status")), name="chk_transition_not_self"
            ),
            models.UniqueConstraint(fields=["from_status", "to_status"], name="uq_transition_pair"),
        ]

    def active_rules(self) -> list[ConfiguredRule]:
        """Its active rules, ready to evaluate."""
        return [
            ConfiguredRule(str(r.id), RuleCode(r.rule), r.params, str(r.field_id), r.field.name)
            for r in self.rules.all()
            if r.is_active
        ]

    def direction_from(self, status_id: Any) -> Direction | None:
        """The direction a ticket at `status_id` takes this transition in, if it can."""
        if self.from_status_id == status_id:
            return Direction.FORWARD
        if self.is_bidirectional and self.to_status_id == status_id:
            return Direction.REVERSE
        return None

    def destination_from(self, status_id: Any) -> Any:
        """The status a ticket at `status_id` reaches by this transition."""
        return self.to_status_id if self.from_status_id == status_id else self.from_status_id


class CustomField(BaseModel):
    """A per-workflow field on tickets, which rules gate and events watch."""

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="fields")
    name = models.CharField(max_length=100)
    field_type = models.CharField(max_length=20, choices=_choices(FieldType))
    options = models.JSONField(default=list, blank=True)
    order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_custom_fields"
        ordering = ["order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["workflow", "name"], name="uq_custom_field_name"),
        ]


class TransitionRule(BaseModel):
    """A gate on a transition: the ticket's value of `field` must pass `rule`."""

    transition = models.ForeignKey(Transition, on_delete=models.CASCADE, related_name="rules")
    field = models.ForeignKey(CustomField, on_delete=models.CASCADE, related_name="+")
    rule = models.CharField(max_length=30, choices=_choices(RuleCode))
    params = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_transition_rules"


class FieldRule(BaseModel):
    """A check every write of `field` must pass."""

    field = models.ForeignKey(CustomField, on_delete=models.CASCADE, related_name="rules")
    rule = models.CharField(max_length=30, choices=_choices(RuleCode))
    params = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_field_rules"


class FieldEvent(BaseModel):
    """Runs its actions when a write of `field` fires `event`."""

    field = models.ForeignKey(CustomField, on_delete=models.CASCADE, related_name="events")
    event = models.CharField(max_length=30, choices=_choices(EventCode))
    params = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_field_events"


class WorkflowAction(BaseModel):
    """An action configured on exactly one of a status, a transition, a field event or an event rule."""

    status = models.ForeignKey(
        WorkflowStatus, null=True, blank=True, on_delete=models.CASCADE, related_name="actions"
    )
    transition = models.ForeignKey(
        Transition, null=True, blank=True, on_delete=models.CASCADE, related_name="actions"
    )
    field_event = models.ForeignKey(
        FieldEvent, null=True, blank=True, on_delete=models.CASCADE, related_name="actions"
    )
    event_rule = models.ForeignKey(
        "WorkflowEventRule",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="actions",
    )
    action = models.CharField(max_length=30, choices=_choices(ActionCode))
    params = models.JSONField(default=dict, blank=True)
    position = models.CharField(
        max_length=6, choices=_choices(Position), default=Position.AFTER.value
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_workflow_actions"
        ordering = ["sort_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        status__isnull=False,
                        transition__isnull=True,
                        field_event__isnull=True,
                        event_rule__isnull=True,
                    )
                    | Q(
                        status__isnull=True,
                        transition__isnull=False,
                        field_event__isnull=True,
                        event_rule__isnull=True,
                    )
                    | Q(
                        status__isnull=True,
                        transition__isnull=True,
                        field_event__isnull=False,
                        event_rule__isnull=True,
                    )
                    | Q(
                        status__isnull=True,
                        transition__isnull=True,
                        field_event__isnull=True,
                        event_rule__isnull=False,
                    )
                ),
                name="chk_workflow_action_one_owner",
            ),
        ]


class WorkflowTriggerQuerySet(QuerySet["WorkflowTrigger"]):
    def shown(self) -> WorkflowTriggerQuerySet:
        """Every trigger with its workflow and last editor, in a stable order."""
        return self.select_related("workflow", "changed_by").order_by("created_at", "id")


class WorkflowTrigger(BaseModel):
    """Starts `workflow` for a ticket handed off with this category, branch and priority; a null
    key matches any (ADR-0058)."""

    workflow = models.ForeignKey(Workflow, on_delete=models.PROTECT, related_name="triggers")
    category = models.ForeignKey(
        "categories.Category",
        to_field="slug",
        db_column="category",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="workflow_triggers",
    )
    branch = models.CharField(max_length=20, null=True, blank=True)
    priority = models.CharField(max_length=2, null=True, blank=True, choices=_PRIORITIES)
    is_active = models.BooleanField(default=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    change_reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = WorkflowTriggerQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "workflow_triggers"

    def keys(self) -> tuple[str | None, str | None, str | None]:
        """The category, branch and priority it sets, each none for any."""
        return (self.category_id, self.branch, self.priority)

    def matches(self, category: str | None, branch: str | None, priority: str | None) -> bool:
        """Whether every key this trigger sets equals the ticket's."""
        return all(
            key is None or key == value
            for key, value in zip(self.keys(), (category, branch, priority), strict=True)
        )

    def specificity(self) -> int:
        """How many keys it sets."""
        return sum(key is not None for key in self.keys())


class TicketFieldValueQuerySet(QuerySet["TicketFieldValue"]):
    def by_name(self, ticket: Any) -> dict[str, Any]:
        """The ticket's values, by field name."""
        return {
            v.field.name: v.value for v in self.filter(ticket_id=ticket.id).select_related("field")
        }


class TicketFieldValue(BaseModel):
    """A ticket's value of one custom field."""

    ticket = models.ForeignKey(
        "tickets.Ticket", on_delete=models.CASCADE, related_name="field_values"
    )
    field = models.ForeignKey(CustomField, on_delete=models.CASCADE, related_name="values")
    value = models.JSONField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TicketFieldValueQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_ticket_field_values"
        constraints = [
            models.UniqueConstraint(fields=["ticket", "field"], name="uq_ticket_field_value"),
        ]


class TransferQuerySet(QuerySet["Transfer"]):
    def open(self) -> TransferQuerySet:
        """Transfers whose move or actions are still in flight."""
        return self.filter(state__in=[s.value for s in OPEN_TRANSFER_STATES])

    def failed_queue(self) -> TransferQuerySet:
        """Failed transfers, newest first, for a person to retry or dismiss."""
        return (
            self.filter(state=TransferState.FAILED.value)
            .select_related("ticket", "before_status", "after_status", "actor")
            .order_by("-created_at")
        )

    def is_handoff(self, transfer: Transfer) -> bool:
        """Whether committing `transfer` hands its ticket off: its first entry into an active
        status since it last entered a backlog one (BR-F1-01)."""
        if transfer.after_status is None or transfer.after_status.kind != StatusKind.ACTIVE.value:
            return False
        entered = self.filter(ticket_id=transfer.ticket_id, committed_at__isnull=False).exclude(
            pk=transfer.pk
        )
        backlog = (
            entered.filter(after_status__kind=StatusKind.BACKLOG.value)
            .order_by("-committed_at")
            .values_list("committed_at", flat=True)
            .first()
        )
        active = entered.filter(after_status__kind=StatusKind.ACTIVE.value)
        if backlog is not None:
            active = active.filter(committed_at__gte=backlog)
        return not active.exists()


class Transfer(BaseModel):
    """One status change of one ticket: the unit of locking, auditing and retry."""

    ticket = models.ForeignKey("tickets.Ticket", on_delete=models.CASCADE, related_name="transfers")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    trigger = models.CharField(max_length=10, choices=_choices(Trigger))
    before_status = models.ForeignKey(
        WorkflowStatus, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    after_status = models.ForeignKey(
        WorkflowStatus, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    transition = models.ForeignKey(
        Transition, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    direction = models.CharField(max_length=7, choices=_choices(Direction), null=True, blank=True)
    state = models.CharField(
        max_length=10, choices=_choices(TransferState), default=TransferState.PENDING.value
    )
    failure_code = models.CharField(
        max_length=40, choices=_choices(FailureCode), null=True, blank=True
    )
    failure_reason = models.TextField(blank=True, default="")
    depth = models.PositiveSmallIntegerField(default=0)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    committed_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    objects = TransferQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_transfers"
        indexes = [models.Index(fields=["ticket", "-created_at"], name="idx_transfer_ticket")]
        constraints = [
            models.UniqueConstraint(
                fields=["ticket"],
                condition=Q(state__in=[s.value for s in OPEN_TRANSFER_STATES]),
                name="uq_one_open_transfer_per_ticket",
            ),
        ]

    @property
    def is_open(self) -> bool:
        return self.state in OPEN_TRANSFER_STATES

    @staticmethod
    def in_order_made(moves: list[Transfer]) -> list[Transfer]:
        """Orders committed transfers by commit time, and same-instant ones along their status chain."""
        pending = sorted(moves, key=lambda m: m.committed_at or m.created_at)
        ordered: list[Transfer] = []
        status_id = None
        while pending:
            same = [m for m in pending if m.committed_at == pending[0].committed_at]
            move = next((m for m in same if m.before_status_id == status_id), same[0])
            pending.remove(move)
            ordered.append(move)
            status_id = move.after_status_id
        return ordered


class ActionRun(BaseModel):
    """One execution of one configured action, with its parameters as they were when planned."""

    ticket = models.ForeignKey(
        "tickets.Ticket", on_delete=models.CASCADE, related_name="action_runs"
    )
    transfer = models.ForeignKey(
        Transfer, null=True, blank=True, on_delete=models.CASCADE, related_name="runs"
    )
    field_event = models.ForeignKey(
        FieldEvent, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    event_rule_run = models.ForeignKey(
        "WorkflowEventRuleRun",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="action_runs",
    )
    source_action = models.ForeignKey(
        WorkflowAction, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    action = models.CharField(max_length=30, choices=_choices(ActionCode))
    params = models.JSONField(default=dict)
    event_data = models.JSONField(default=dict, blank=True)
    event_cause = models.UUIDField(null=True, blank=True)
    phase = models.CharField(max_length=6, choices=_choices(Phase))
    seq = models.PositiveIntegerField()
    depth = models.PositiveSmallIntegerField(default=0)
    state = models.CharField(
        max_length=10, choices=_choices(RunState), default=RunState.QUEUED.value
    )
    attempt = models.PositiveSmallIntegerField(default=0)
    resolved_params = models.JSONField(null=True, blank=True)
    output = models.JSONField(null=True, blank=True)
    error_code = models.CharField(
        max_length=40, choices=_choices(FailureCode), null=True, blank=True
    )
    error = models.TextField(blank=True, default="")
    idempotency_key = models.CharField(max_length=120, unique=True)
    awaiting_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_action_runs"
        ordering = ["seq"]
        indexes = [
            models.Index(fields=["transfer", "seq"], name="idx_action_run_transfer"),
            models.Index(fields=["state", "started_at"], name="idx_action_run_state"),
        ]


class WorkflowEventRuleQuerySet(QuerySet["WorkflowEventRule"]):
    def active(self) -> WorkflowEventRuleQuerySet:
        return self.filter(is_active=True)


class WorkflowEventRule(BaseModel):
    """Unified n8n-style event rule: When `event` (+ optional `status` + `conditions`) -> run
    its ordered `WorkflowAction` rows (F19, ADR-0063)."""

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="event_rules")
    status = models.ForeignKey(
        WorkflowStatus,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="event_rules",
    )
    name = models.CharField(max_length=120)
    event = models.CharField(max_length=60, db_index=True)
    conditions = models.JSONField(default=list, blank=True)
    order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    change_reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = WorkflowEventRuleQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_event_rules"
        ordering = ["order", "created_at", "id"]
        indexes = [
            models.Index(fields=["workflow", "event"], name="idx_event_rule_workflow_event"),
        ]


class WorkflowEventRuleRun(BaseModel):
    """One execution of a `WorkflowEventRule` for one domain event (F19).
    `event_id` is a plain UUID so purging `domain_events` keeps run history intact."""

    event_rule = models.ForeignKey(WorkflowEventRule, on_delete=models.CASCADE, related_name="runs")
    event_id = models.UUIDField(db_index=True)
    ticket = models.ForeignKey(
        "tickets.Ticket", on_delete=models.CASCADE, related_name="event_rule_runs"
    )
    outcome = models.CharField(max_length=20, choices=_choices(EventRuleOutcome))
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_event_rule_runs"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["event_rule", "event_id"],
                name="uq_lifecycle_event_rule_run",
            )
        ]
        indexes = [
            models.Index(fields=["event_rule", "-created_at"], name="idx_event_rule_run_at"),
        ]


class IdleTimerQuerySet(QuerySet["IdleTimer"]):
    def active(self) -> IdleTimerQuerySet:
        return self.filter(is_active=True)


class IdleTimer(BaseModel):
    """Raises `ticket.idle` once a ticket has sat `business_minutes` in `status_key` of `workflow`
    (once per stay by default, or every `business_minutes` when `repeat=True`)."""

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="idle_timers")
    status_key = models.CharField(max_length=20)
    business_minutes = models.PositiveIntegerField()
    repeat = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    change_reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = IdleTimerQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_idle_timers"
        ordering = ["workflow", "status_key", "business_minutes"]
        constraints = [
            models.UniqueConstraint(
                fields=["workflow", "status_key", "business_minutes"],
                name="uq_lifecycle_idle_timer",
            )
        ]


class IdleNotice(BaseModel):
    """Records one `ticket.idle` raised for one timer, stay, and occurrence."""

    timer = models.ForeignKey(IdleTimer, on_delete=models.CASCADE, related_name="+")
    ticket = models.ForeignKey("tickets.Ticket", on_delete=models.CASCADE, related_name="+")
    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="+")
    occurrence = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "lifecycle_idle_notices"
        constraints = [
            models.UniqueConstraint(
                fields=["timer", "ticket", "transfer", "occurrence"],
                name="uq_lifecycle_idle_notice",
            )
        ]
