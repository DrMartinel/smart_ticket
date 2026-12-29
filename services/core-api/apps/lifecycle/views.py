"""
Lifecycle endpoints (ADR-0028): workflow configuration, which managers
change, and ticket moves, field values, retries and approvals.
"""

import uuid

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from ninja import Header, Router, Status

from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import (
    AgentTier,
    AuthedRequest,
    SessionAuth,
    require,
)
from apps.agent.models import AgentTargetKind
from apps.lifecycle.models import (
    CustomField,
    IdleTimer,
    Transfer,
    Transition,
    Workflow,
    WorkflowEventRule,
    WorkflowEventRuleRun,
    WorkflowTrigger,
    WorkflowStatus,
)
from apps.lifecycle.request_schema import (
    AdoptIn,
    CallbackIn,
    ChangeWorkflowIn,
    EventRuleDeleteIn,
    EventRuleIn,
    EventRulePatch,
    FieldIn,
    FieldPatch,
    FieldValuesIn,
    IdleTimerDeleteIn,
    IdleTimerIn,
    IdleTimerPatch,
    MoveIn,
    PositionIn,
    ReorderIn,
    SimulateIn,
    StatusIn,
    StatusPatch,
    TransitionIn,
    TransitionPatch,
    ValidateFieldsIn,
    WorkflowIn,
    WorkflowPatch,
    WorkflowTriggerDeleteIn,
    WorkflowTriggerIn,
    WorkflowTriggerPatch,
)
from apps.lifecycle.response_schema import (
    AdoptOut,
    CatalogOut,
    ConditionCatalogOut,
    EventRuleOut,
    EventRuleRunOut,
    FieldOut,
    IdleTimerOut,
    MoveOptionOut,
    SimulateOut,
    StatusOut,
    TicketLifecycleOut,
    TransferOut,
    TransitionOut,
    ValidationOut,
    WorkflowTriggerPreviewOut,
    WorkflowDetailOut,
    WorkflowOut,
    WorkflowTriggerOut,
)
from apps.lifecycle.services.actions import redact_webhook_headers
from apps.lifecycle.services.agent_guards import guard_move_ticket, guard_write_fields
from apps.lifecycle.services.config import Catalog, workflow_config
from apps.lifecycle.services.engine import Adoption, lifecycle
from apps.lifecycle.services.event_rules import event_rules
from apps.lifecycle.services.fields import FieldCheck, field_values
from apps.lifecycle.services.idle import idle_timers
from apps.lifecycle.services.simulator import workflow_simulator
from apps.lifecycle.services.triggers import Preview, workflow_triggers
from apps.lifecycle.domain.resolver import MoveOption
from apps.sla.models import Priority
from apps.tickets.domain.router import Branch
from apps.tickets.models import Ticket

router = Router(tags=["lifecycle"])


# ── catalog ──


@router.get("/catalog", auth=SessionAuth(), response=CatalogOut)
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def get_catalog(request: AuthedRequest) -> Catalog:
    return workflow_config.catalog()


# ── workflows ──


def _workflow(workflow_id: uuid.UUID) -> Workflow:
    return get_object_or_404(
        Workflow.objects.with_triggers().prefetch_related(
            "statuses__actions",
            "transitions__rules",
            "transitions__actions",
            "event_rules__status",
            "event_rules__changed_by",
            "event_rules__actions",
            "fields__rules",
            "fields__events__actions",
            "idle_timers__changed_by",
        ),
        pk=workflow_id,
    )


@router.get("/workflows", auth=SessionAuth(), response=list[WorkflowOut])
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def list_workflows(request: AuthedRequest) -> QuerySet[Workflow]:
    return Workflow.objects.with_triggers()


@router.post("/workflows", auth=SessionAuth(), response={201: WorkflowDetailOut})
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def create_workflow(request: AuthedRequest, payload: WorkflowIn) -> Status[Workflow]:
    workflow = workflow_config.create_workflow(payload, actor=request.auth.user)
    return Status(201, _workflow(workflow.id))


def _redact_actions_for_reader(actions: object) -> None:
    for act in actions:  # type: ignore[attr-defined]
        if (
            act.action == "call_webhook"
            and isinstance(act.params, dict)
            and act.params.get("headers")
        ):
            act.params = {**act.params, "headers": redact_webhook_headers(act.params["headers"])}


@router.get("/workflows/{workflow_id}", auth=SessionAuth(), response=WorkflowDetailOut)
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def get_workflow(request: AuthedRequest, workflow_id: uuid.UUID) -> Workflow:
    wf = _workflow(workflow_id)
    if not request.auth.holds(Permission.WORKFLOWS_MANAGE):
        for status in wf.statuses.all():
            _redact_actions_for_reader(status.actions.all())
        for transition in wf.transitions.all():
            _redact_actions_for_reader(transition.actions.all())
        for field in wf.fields.all():
            for fe in field.events.all():
                _redact_actions_for_reader(fe.actions.all())
        for rule in wf.event_rules.all():
            _redact_actions_for_reader(rule.actions.all())
    return wf


@router.patch("/workflows/{workflow_id}", auth=SessionAuth(), response=WorkflowOut)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def update_workflow(
    request: AuthedRequest, workflow_id: uuid.UUID, payload: WorkflowPatch
) -> Workflow:
    return workflow_config.update_workflow(
        get_object_or_404(Workflow.objects.with_triggers(), pk=workflow_id),
        payload,
        actor=request.auth.user,
    )


@router.delete("/workflows/{workflow_id}", auth=SessionAuth(), response={204: None})
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def delete_workflow(request: AuthedRequest, workflow_id: uuid.UUID) -> Status[None]:
    workflow_config.delete_workflow(
        get_object_or_404(Workflow, pk=workflow_id), actor=request.auth.user
    )
    return Status(204, None)


@router.post("/workflows/{workflow_id}/adopt", auth=SessionAuth(), response=AdoptOut)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def adopt_tickets(request: AuthedRequest, workflow_id: uuid.UUID, payload: AdoptIn) -> Adoption:
    return lifecycle.adopt_tickets(
        get_object_or_404(Workflow, pk=payload.source_workflow_id),
        get_object_or_404(Workflow, pk=workflow_id),
        payload.status_mapping,
        actor=request.auth.user,
    )


@router.post("/workflows/{workflow_id}/simulate", auth=SessionAuth(), response=SimulateOut)
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def simulate_workflow(
    request: AuthedRequest, workflow_id: uuid.UUID, payload: SimulateIn
) -> dict[str, object]:
    return workflow_simulator.simulate(_workflow(workflow_id), payload)


# ── workflow triggers (ADR-0058) ──


@router.post(
    "/workflows/{workflow_id}/triggers", auth=SessionAuth(), response={201: WorkflowTriggerOut}
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def create_workflow_trigger(
    request: AuthedRequest, workflow_id: uuid.UUID, payload: WorkflowTriggerIn
) -> Status[WorkflowTrigger]:
    trigger = workflow_triggers.create(
        request.auth.user,
        get_object_or_404(Workflow, pk=workflow_id),
        payload.model_dump(mode="json"),
    )
    return Status(201, trigger)


@router.patch(
    "/workflows/{workflow_id}/triggers/{trigger_id}",
    auth=SessionAuth(),
    response=WorkflowTriggerOut,
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def update_workflow_trigger(
    request: AuthedRequest,
    workflow_id: uuid.UUID,
    trigger_id: uuid.UUID,
    payload: WorkflowTriggerPatch,
) -> WorkflowTrigger:
    return workflow_triggers.edit(
        request.auth.user,
        get_object_or_404(Workflow, pk=workflow_id),
        trigger_id,
        payload.model_dump(mode="json", exclude_unset=True),
    )


@router.delete(
    "/workflows/{workflow_id}/triggers/{trigger_id}", auth=SessionAuth(), response={204: None}
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def delete_workflow_trigger(
    request: AuthedRequest,
    workflow_id: uuid.UUID,
    trigger_id: uuid.UUID,
    payload: WorkflowTriggerDeleteIn,
) -> Status[None]:
    workflow_triggers.delete(
        request.auth.user, get_object_or_404(Workflow, pk=workflow_id), trigger_id, payload.reason
    )
    return Status(204, None)


@router.get("/triggers/preview", auth=SessionAuth(), response=WorkflowTriggerPreviewOut)
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def preview_workflow_triggers(
    request: AuthedRequest,
    category: str | None = None,
    branch: Branch | None = None,
    priority: Priority | None = None,
    include_inactive: bool = False,
) -> Preview:
    return workflow_triggers.preview(
        category,
        branch.value if branch else None,
        priority.value if priority else None,
        include_inactive=include_inactive,
    )


# ── statuses ──


def _status(status_id: uuid.UUID) -> WorkflowStatus:
    return get_object_or_404(
        WorkflowStatus.objects.select_related("workflow").prefetch_related("actions"),
        pk=status_id,
    )


@router.post("/workflows/{workflow_id}/statuses", auth=SessionAuth(), response={201: StatusOut})
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def add_status(
    request: AuthedRequest, workflow_id: uuid.UUID, payload: StatusIn
) -> Status[WorkflowStatus]:
    status = workflow_config.add_status(get_object_or_404(Workflow, pk=workflow_id), payload)
    return Status(201, _status(status.id))


@router.post(
    "/workflows/{workflow_id}/statuses/reorder", auth=SessionAuth(), response=list[StatusOut]
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def reorder_statuses(
    request: AuthedRequest, workflow_id: uuid.UUID, payload: ReorderIn
) -> list[WorkflowStatus]:
    return workflow_config.reorder_statuses(
        get_object_or_404(Workflow, pk=workflow_id), payload.ids
    )


@router.patch("/statuses/{status_id}", auth=SessionAuth(), response=StatusOut)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def update_status(
    request: AuthedRequest, status_id: uuid.UUID, payload: StatusPatch
) -> WorkflowStatus:
    workflow_config.update_status(_status(status_id), payload)
    return _status(status_id)


@router.post("/statuses/{status_id}/position", auth=SessionAuth(), response=StatusOut)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def set_status_position(
    request: AuthedRequest, status_id: uuid.UUID, payload: PositionIn
) -> WorkflowStatus:
    return workflow_config.set_position(_status(status_id), payload.x, payload.y)


@router.delete("/statuses/{status_id}", auth=SessionAuth(), response={204: None})
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def delete_status(
    request: AuthedRequest, status_id: uuid.UUID, migrate_to: uuid.UUID | None = None
) -> Status[None]:
    workflow_config.delete_status(
        _status(status_id), migrate_to=migrate_to, actor=request.auth.user
    )
    return Status(204, None)


# ── transitions ──


def _transition(transition_id: uuid.UUID) -> Transition:
    return get_object_or_404(
        Transition.objects.select_related("workflow", "from_status", "to_status").prefetch_related(
            "rules", "actions"
        ),
        pk=transition_id,
    )


@router.post(
    "/workflows/{workflow_id}/transitions", auth=SessionAuth(), response={201: TransitionOut}
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def add_transition(
    request: AuthedRequest, workflow_id: uuid.UUID, payload: TransitionIn
) -> Status[Transition]:
    transition = workflow_config.add_transition(
        get_object_or_404(Workflow, pk=workflow_id), payload
    )
    return Status(201, _transition(transition.id))


@router.patch("/transitions/{transition_id}", auth=SessionAuth(), response=TransitionOut)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def update_transition(
    request: AuthedRequest, transition_id: uuid.UUID, payload: TransitionPatch
) -> Transition:
    workflow_config.update_transition(_transition(transition_id), payload)
    return _transition(transition_id)


@router.delete("/transitions/{transition_id}", auth=SessionAuth(), response={204: None})
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def delete_transition(request: AuthedRequest, transition_id: uuid.UUID) -> Status[None]:
    workflow_config.delete_transition(_transition(transition_id))
    return Status(204, None)


# ── custom fields ──


def _field(field_id: uuid.UUID) -> CustomField:
    return get_object_or_404(
        CustomField.objects.select_related("workflow").prefetch_related("rules", "events__actions"),
        pk=field_id,
    )


@router.post("/workflows/{workflow_id}/fields", auth=SessionAuth(), response={201: FieldOut})
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def add_field(
    request: AuthedRequest, workflow_id: uuid.UUID, payload: FieldIn
) -> Status[CustomField]:
    field = workflow_config.add_field(get_object_or_404(Workflow, pk=workflow_id), payload)
    return Status(201, _field(field.id))


@router.post("/fields/validate", auth=SessionAuth(), response=ValidationOut)
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def validate_fields(request: AuthedRequest, payload: ValidateFieldsIn) -> FieldCheck:
    return field_values.validate(
        get_object_or_404(Workflow, pk=payload.workflow_id), payload.values
    )


@router.patch("/fields/{field_id}", auth=SessionAuth(), response=FieldOut)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def update_field(request: AuthedRequest, field_id: uuid.UUID, payload: FieldPatch) -> CustomField:
    workflow_config.update_field(_field(field_id), payload)
    return _field(field_id)


@router.delete("/fields/{field_id}", auth=SessionAuth(), response={204: None})
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def delete_field(request: AuthedRequest, field_id: uuid.UUID) -> Status[None]:
    workflow_config.delete_field(_field(field_id))
    return Status(204, None)


# ── tickets ──


def _ticket(
    request: AuthedRequest, public_id: str, permission: Permission, *, reading: bool = False
) -> Ticket:
    ticket = get_object_or_404(Ticket.objects.select_related("reporter"), public_id=public_id)
    if reading:
        request.auth.require_reading(permission, ticket)
    else:
        request.auth.require_covering(permission, ticket)
    return ticket


def _lifecycle_of(public_id: str) -> Ticket:
    return get_object_or_404(
        Ticket.objects.select_related("workflow_status__workflow").prefetch_related(
            "field_values__field",
            "workflow_status__workflow__fields__rules",
        ),
        public_id=public_id,
    )


@router.get("/tickets/{public_id}", auth=SessionAuth(), response=TicketLifecycleOut)
@require(Permission.TICKETS_LIFECYCLE_READ, agent=AgentTier.READ)
def get_ticket_lifecycle(request: AuthedRequest, public_id: str) -> Ticket:
    _ticket(request, public_id, Permission.TICKETS_LIFECYCLE_READ, reading=True)
    return _lifecycle_of(public_id)


@router.get("/tickets/{public_id}/transitions", auth=SessionAuth(), response=list[MoveOptionOut])
@require(Permission.TICKETS_LIFECYCLE_READ, agent=AgentTier.READ)
def list_moves(request: AuthedRequest, public_id: str) -> list[MoveOption]:
    return lifecycle.options(_ticket(request, public_id, Permission.TICKETS_LIFECYCLE_READ))


@router.post("/tickets/{public_id}/move", auth=SessionAuth(), response=TicketLifecycleOut)
@require(
    Permission.TICKETS_MOVE,
    agent=AgentTier.CONFIRM,
    target=AgentTargetKind.TICKET,
    guard=guard_move_ticket,
)
def move_ticket(request: AuthedRequest, public_id: str, payload: MoveIn) -> Ticket:
    if payload.force:
        request.auth.require(Permission.TICKETS_MOVE_FORCE)
    ticket = _ticket(request, public_id, Permission.TICKETS_MOVE)
    if payload.values:
        request.auth.require_covering(Permission.TICKETS_FIELDS_WRITE, ticket)
    if payload.reply:
        request.auth.require_covering(Permission.TICKETS_COMMENT, ticket)
    lifecycle.move(
        ticket.id,
        payload.status_id,
        actor=request.auth.user,
        force=payload.force,
        expected_version=payload.expected_version,
        values=payload.values,
        reply=payload.reply,
        reply_draft_id=payload.reply_draft_id,
    )
    return _lifecycle_of(public_id)


@router.post(
    "/tickets/{public_id}/change-workflow", auth=SessionAuth(), response=TicketLifecycleOut
)
@require(Permission.TICKETS_WORKFLOW_CHANGE, agent=AgentTier.NONE)
def change_ticket_workflow(
    request: AuthedRequest, public_id: str, payload: ChangeWorkflowIn
) -> Ticket:
    lifecycle.change_workflow(
        _ticket(request, public_id, Permission.TICKETS_WORKFLOW_CHANGE).id,
        payload.status_id,
        actor=request.auth.user,
    )
    return _lifecycle_of(public_id)


@router.put("/tickets/{public_id}/fields", auth=SessionAuth(), response=TicketLifecycleOut)
@require(
    Permission.TICKETS_FIELDS_WRITE,
    agent=AgentTier.CONFIRM,
    target=AgentTargetKind.TICKET,
    guard=guard_write_fields,
)
def write_fields(request: AuthedRequest, public_id: str, payload: FieldValuesIn) -> Ticket:
    field_values.write(
        _ticket(request, public_id, Permission.TICKETS_FIELDS_WRITE).id,
        payload.values,
        actor=request.auth.user,
    )
    return _lifecycle_of(public_id)


@router.get("/tickets/{public_id}/transfers", auth=SessionAuth(), response=list[TransferOut])
@require(Permission.TICKETS_LIFECYCLE_READ, agent=AgentTier.NONE)
def list_transfers(request: AuthedRequest, public_id: str) -> QuerySet[Transfer]:
    return (
        Transfer.objects.filter(
            ticket=_ticket(request, public_id, Permission.TICKETS_LIFECYCLE_READ, reading=True)
        )
        .select_related("ticket", "before_status", "after_status", "actor")
        .prefetch_related("runs")
        .order_by("-created_at")
    )


@router.post("/tickets/{public_id}/retry", auth=SessionAuth(), response=TransferOut)
@require(Permission.TICKETS_TRANSFERS_RETRY, agent=AgentTier.NONE)
def retry_transfer(request: AuthedRequest, public_id: str) -> Transfer:
    transfer = lifecycle.retry(
        _ticket(request, public_id, Permission.TICKETS_TRANSFERS_RETRY).id, request.auth.user
    )
    return (
        Transfer.objects.select_related("ticket", "before_status", "after_status", "actor")
        .prefetch_related("runs")
        .get(pk=transfer.id)
    )


@router.get("/transfers/failed", auth=SessionAuth(), response=list[TransferOut])
@require(Permission.TICKETS_LIFECYCLE_READ, agent=AgentTier.NONE)
def failed_transfers(request: AuthedRequest) -> QuerySet[Transfer]:
    return Transfer.objects.failed_queue().prefetch_related("runs")


# ── answers from outside ──


@router.post(
    "/action-runs/{run_id}/callback",
    auth=None,
    response={204: None},
    url_name="lifecycle_run_callback",
)
def run_callback(
    request: AuthedRequest,
    run_id: uuid.UUID,
    payload: CallbackIn,
    x_lifecycle_token: str = Header(...),
) -> Status[None]:
    lifecycle.complete_callback(
        run_id,
        token=x_lifecycle_token,
        success=payload.success,
        message=payload.message,
        output=payload.output,
    )
    return Status(204, None)


# ── workflow event rules (F19, ADR-0063) ──


@router.get("/event-rules/conditions", auth=SessionAuth(), response=ConditionCatalogOut)
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def event_rule_conditions(request: AuthedRequest) -> dict[str, object]:
    return event_rules.condition_catalog()


@router.get(
    "/workflows/{workflow_id}/event-rules",
    auth=SessionAuth(),
    response=list[EventRuleOut],
)
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def list_event_rules(request: AuthedRequest, workflow_id: uuid.UUID) -> list[WorkflowEventRule]:
    rules = event_rules.list_for_workflow(workflow_id)
    if not request.auth.holds(Permission.WORKFLOWS_MANAGE):
        for rule in rules:
            _redact_actions_for_reader(rule.actions.all())
    return rules


@router.post(
    "/workflows/{workflow_id}/event-rules",
    auth=SessionAuth(),
    response={201: EventRuleOut},
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def create_event_rule(
    request: AuthedRequest, workflow_id: uuid.UUID, payload: EventRuleIn
) -> Status[WorkflowEventRule]:
    row = event_rules.create(
        request.auth.user,
        workflow_id,
        name=payload.name,
        event=payload.event,
        status_id=payload.status_id,
        conditions=[c.dict() for c in payload.conditions],
        actions=payload.actions,
        order=payload.order,
        is_active=payload.is_active,
        reason=payload.reason,
    )
    return Status(201, row)


@router.patch(
    "/event-rules/{rule_id}",
    auth=SessionAuth(),
    response=EventRuleOut,
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def update_event_rule(
    request: AuthedRequest, rule_id: uuid.UUID, payload: EventRulePatch
) -> WorkflowEventRule:
    return event_rules.edit(
        request.auth.user,
        rule_id,
        name=payload.name,
        event=payload.event,
        status_id=payload.status_id,
        status_provided="status_id" in payload.model_fields_set,
        conditions=None if payload.conditions is None else [c.dict() for c in payload.conditions],
        actions=payload.actions,
        order=payload.order,
        is_active=payload.is_active,
        reason=payload.reason,
    )


@router.delete(
    "/event-rules/{rule_id}",
    auth=SessionAuth(),
    response={204: None},
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def delete_event_rule(
    request: AuthedRequest,
    rule_id: uuid.UUID,
    payload: EventRuleDeleteIn | None = None,
) -> Status[None]:
    event_rules.delete(
        request.auth.user,
        rule_id,
        reason=payload.reason if payload else "",
    )
    return Status(204, None)


@router.get(
    "/workflows/{workflow_id}/event-rule-runs",
    auth=SessionAuth(),
    response=list[EventRuleRunOut],
)
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def list_event_rule_runs(
    request: AuthedRequest, workflow_id: uuid.UUID
) -> list[WorkflowEventRuleRun]:
    return event_rules.list_runs_for_workflow(workflow_id)


# ── idle timers (F19) ──


@router.get(
    "/workflows/{workflow_id}/idle-timers",
    auth=SessionAuth(),
    response=list[IdleTimerOut],
)
@require(Permission.WORKFLOWS_READ, agent=AgentTier.NONE)
def list_idle_timers(request: AuthedRequest, workflow_id: uuid.UUID) -> list[IdleTimer]:
    return idle_timers.list_for_workflow(workflow_id)


@router.post(
    "/workflows/{workflow_id}/idle-timers",
    auth=SessionAuth(),
    response={201: IdleTimerOut},
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def create_idle_timer(
    request: AuthedRequest, workflow_id: uuid.UUID, payload: IdleTimerIn
) -> Status[IdleTimer]:
    timer = idle_timers.create(
        request.auth.user,
        workflow_id=workflow_id,
        status_key=payload.status_key,
        business_minutes=payload.business_minutes,
        repeat=payload.repeat,
        reason=payload.reason,
    )
    return Status(201, timer)


@router.patch(
    "/idle-timers/{timer_id}",
    auth=SessionAuth(),
    response=IdleTimerOut,
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def update_idle_timer(
    request: AuthedRequest, timer_id: uuid.UUID, payload: IdleTimerPatch
) -> IdleTimer:
    return idle_timers.set_active(
        request.auth.user,
        timer_id,
        active=payload.is_active,
        repeat=payload.repeat,
        reason=payload.reason,
    )


@router.delete(
    "/idle-timers/{timer_id}",
    auth=SessionAuth(),
    response={204: None},
)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def delete_idle_timer(
    request: AuthedRequest,
    timer_id: uuid.UUID,
    payload: IdleTimerDeleteIn | None = None,
) -> Status[None]:
    idle_timers.delete(request.auth.user, timer_id, reason=payload.reason if payload else "")
    return Status(204, None)
