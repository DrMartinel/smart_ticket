"""Unified n8n-style workflow event rules: CRUD, condition catalog, and after-commit dispatcher (F19, ADR-0063)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Case, IntegerField, Prefetch, Q, When

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.events.services.bus import Event
from apps.lifecycle.domain.conditions import (
    CONDITION_PATHS,
    TICKET_EVENT_RULE_EVENTS,
    ConditionOp,
    evaluate_conditions,
    validate_conditions,
)
from apps.lifecycle.domain.errors import EventRuleError
from apps.lifecycle.domain.vocabulary import (
    EventRuleOutcome,
    EventRuleRefusal,
    Phase,
    RunState,
    Trigger,
)
from apps.lifecycle.models import (
    ActionRun,
    TicketFieldValue,
    Transfer,
    Workflow,
    WorkflowAction,
    WorkflowEventRule,
    WorkflowEventRuleRun,
    WorkflowStatus,
)
from apps.lifecycle.request_schema import ActionIn
from apps.notifications.domain.vocabulary import CATALOG, NotificationEvent
from apps.notifications.services.payload import WebhookPayload
from apps.tickets.models import CommentVisibility, Ticket
from apps.tickets.services.comments import comments

logger = logging.getLogger(__name__)


class EventRules:
    """Manages unified workflow event rules (`When [Event] + [Status?] + [Conditions] -> [Actions]`)
    and runs matching rules after domain events commit, following n8n's philosophy (no fixed depth
    cap or cycle blocker)."""

    # ── catalog ──

    def condition_catalog(self) -> dict[str, Any]:
        return {
            "events": [
                {
                    "code": ev.value,
                    "label_en": CATALOG[ev].label_en if ev in CATALOG else ev.value,
                    "label_vi": CATALOG[ev].label_vi if ev in CATALOG else ev.value,
                }
                for ev in sorted(TICKET_EVENT_RULE_EVENTS, key=lambda e: e.value)
            ],
            "paths": [
                {"path": p.path, "label": p.label, "value_type": p.value_type}
                for p in CONDITION_PATHS
            ],
            "operators": [op.value for op in ConditionOp],
        }

    # ── CRUD ──

    def list_for_workflow(self, workflow_id: uuid.UUID) -> list[WorkflowEventRule]:
        workflow = Workflow.objects.filter(pk=workflow_id).first()
        if workflow is None:
            raise EventRuleError(
                404, EventRuleRefusal.NOT_FOUND, f"no workflow {workflow_id}"
            )
        return list(
            workflow.event_rules.select_related("status", "changed_by")
            .prefetch_related("actions")
            .order_by("order", "created_at", "id")
        )

    def create(
        self,
        actor: User,
        workflow_id: uuid.UUID,
        *,
        name: str,
        event: str,
        status_id: uuid.UUID | None,
        conditions: Sequence[Mapping[str, Any]],
        actions: Sequence[ActionIn],
        order: int,
        is_active: bool,
        reason: str,
    ) -> WorkflowEventRule:
        from apps.lifecycle.services.config import workflow_config

        reason = self._reason(reason)
        workflow = Workflow.objects.filter(pk=workflow_id).first()
        if workflow is None:
            raise EventRuleError(404, EventRuleRefusal.NOT_FOUND, f"no workflow {workflow_id}")
        status = self._resolve_status(workflow, status_id)
        self._validate(workflow, status, event, conditions, actions)
        cond_list = [dict(c) for c in conditions]
        with transaction.atomic():
            rule = WorkflowEventRule.objects.create(
                workflow=workflow,
                status=status,
                name=name.strip(),
                event=event,
                conditions=cond_list,
                order=order,
                is_active=is_active,
                changed_by=actor,
                change_reason=reason,
            )
            workflow_config.replace_actions(rule.actions, actions, event_rule=rule)
            self._audit("event_rule_created", actor, rule, reason)
        return (
            WorkflowEventRule.objects.select_related("status", "changed_by")
            .prefetch_related("actions")
            .get(pk=rule.pk)
        )

    def edit(
        self,
        actor: User,
        rule_id: uuid.UUID,
        *,
        name: str | None = None,
        event: str | None = None,
        status_id: uuid.UUID | None = None,
        status_provided: bool = False,
        conditions: Sequence[Mapping[str, Any]] | None = None,
        actions: Sequence[ActionIn] | None = None,
        order: int | None = None,
        is_active: bool | None = None,
        reason: str,
    ) -> WorkflowEventRule:
        from apps.lifecycle.services.config import workflow_config

        reason = self._reason(reason)
        with transaction.atomic():
            rule = (
                WorkflowEventRule.objects.select_related("workflow", "status")
                .prefetch_related("actions")
                .filter(pk=rule_id)
                .first()
            )
            if rule is None:
                raise EventRuleError(404, EventRuleRefusal.NOT_FOUND, f"no event rule {rule_id}")
            new_status = (
                self._resolve_status(rule.workflow, status_id) if status_provided else rule.status
            )
            new_event = rule.event if event is None else event
            new_conditions = (
                rule.conditions if conditions is None else [dict(c) for c in conditions]
            )
            self._validate(rule.workflow, new_status, new_event, new_conditions, actions)
            if name is not None:
                rule.name = name.strip()
            rule.status = new_status
            rule.event = new_event
            rule.conditions = new_conditions
            if order is not None:
                rule.order = order
            if is_active is not None:
                rule.is_active = is_active
            rule.changed_by = actor
            rule.change_reason = reason
            rule.save(
                update_fields=[
                    "name",
                    "status",
                    "event",
                    "conditions",
                    "order",
                    "is_active",
                    "changed_by",
                    "change_reason",
                    "updated_at",
                ]
            )
            if actions is not None:
                workflow_config.replace_actions(rule.actions, actions, event_rule=rule)
            self._audit("event_rule_changed", actor, rule, reason)
        return (
            WorkflowEventRule.objects.select_related("status", "changed_by")
            .prefetch_related("actions")
            .get(pk=rule.pk)
        )

    def delete(self, actor: User, rule_id: uuid.UUID, *, reason: str) -> None:
        reason = self._reason(reason)
        with transaction.atomic():
            rule = (
                WorkflowEventRule.objects.select_related("workflow", "status")
                .filter(pk=rule_id)
                .first()
            )
            if rule is None:
                raise EventRuleError(404, EventRuleRefusal.NOT_FOUND, f"no event rule {rule_id}")
            self._audit("event_rule_deleted", actor, rule, reason)
            rule.delete()

    def list_runs_for_workflow(
        self, workflow_id: uuid.UUID, *, limit: int = 50
    ) -> list[WorkflowEventRuleRun]:
        """Lists the most recent event rule runs for a workflow, failures first (FR-F19-008)."""
        priority = Case(
            When(outcome=EventRuleOutcome.FAILED.value, then=0),
            default=1,
            output_field=IntegerField(),
        )
        return list(
            WorkflowEventRuleRun.objects.filter(event_rule__workflow_id=workflow_id)
            .select_related("event_rule", "event_rule__status", "ticket")
            .annotate(_rank=priority)
            .order_by("_rank", "-created_at")[:limit]
        )

    # ── event dispatch ──

    def handle_event(self, event: Event) -> None:
        """After-commit subscriber: evaluates all matching active rules for `event.ticket` in
        `(order, created_at, id)` order and executes their actions via `ActionRunner`."""
        from apps.lifecycle.services.engine import lifecycle

        if event.ticket is None:
            return
        ticket = (
            Ticket.objects.select_related(
                "workflow_status",
                "workflow_status__workflow",
                "assigned_to",
                "customer",
                "team",
            )
            .filter(pk=event.ticket.id)
            .first()
        )
        if ticket is None or ticket.workflow_status is None:
            return
        if ticket.workflow_status.is_triage:
            return

        rules = list(
            WorkflowEventRule.objects.active()
            .filter(
                workflow_id=ticket.workflow_status.workflow_id,
                event=event.name.value,
            )
            .filter(Q(status__isnull=True) | Q(status_id=ticket.workflow_status_id))
            .select_related("status", "workflow")
            .prefetch_related(
                Prefetch(
                    "actions",
                    queryset=WorkflowAction.objects.filter(is_active=True).order_by(
                        "sort_order", "id"
                    ),
                    to_attr="active_actions",
                )
            )
            .order_by("order", "created_at", "id")
        )
        if not rules:
            return

        payload = self._build_payload(ticket, event)
        next_depth = (event.depth or 0) + 1

        for rule in rules:
            active_actions: list[WorkflowAction] = getattr(rule, "active_actions", [])
            if not active_actions:
                continue
            if not evaluate_conditions(rule.conditions or [], payload):
                continue

            current_status = (
                WorkflowStatus.objects.filter(tickets=ticket)
                .only("id", "workflow_id", "key")
                .first()
            )
            if (
                current_status is None
                or current_status.workflow_id != rule.workflow_id
                or current_status.is_triage
                or (rule.status_id is not None and current_status.id != rule.status_id)
            ):
                self._claim_run(
                    rule,
                    event.event_id,
                    ticket,
                    EventRuleOutcome.STALE,
                    detail={
                        "expected_status": rule.status.key if rule.status else None,
                        "actual_status": current_status.key if current_status else None,
                    },
                )
                continue

            # Claims `(rule, event_id)` before creating ActionRun rows.
            rule_run = self._claim_run(
                rule,
                event.event_id,
                ticket,
                EventRuleOutcome.QUEUED,
                detail={"event": event.name.value, "depth": next_depth},
            )
            if rule_run is None:
                continue

            run_ids: list[str] = []
            with transaction.atomic():
                for seq, action in enumerate(active_actions):
                    ar = ActionRun.objects.create(
                        ticket=ticket,
                        event_rule_run=rule_run,
                        source_action=action,
                        action=action.action,
                        params=action.params,
                        event_data=dict(event.data),
                        event_cause=event.event_id,
                        phase=Phase.EVENT.value,
                        seq=seq,
                        depth=next_depth,
                        idempotency_key=f"rule:{rule.id}:{event.event_id}:{seq}",
                    )
                    run_ids.append(str(ar.id))

            AuditLog.objects.record(
                "event_rule_fired",
                actor_type="system",
                ticket_id=ticket.id,
                payload={
                    "event_rule": str(rule.id),
                    "name": rule.name,
                    "event": event.name.value,
                    "event_id": str(event.event_id),
                    "actions": [a.action for a in active_actions],
                    "depth": next_depth,
                },
            )
            lifecycle.run_events(run_ids)

    def on_action_run_finished(self, run: ActionRun) -> None:
        """Updates the parent `WorkflowEventRuleRun` when one of its `ActionRun`s finishes."""
        if run.event_rule_run_id is None:
            return
        rule_run = (
            WorkflowEventRuleRun.objects.select_related("event_rule", "ticket")
            .filter(pk=run.event_rule_run_id)
            .first()
        )
        if rule_run is None:
            return

        if run.state == RunState.FAILED.value:
            reason = run.error or run.error_code or "action failed"
            rule_run.outcome = EventRuleOutcome.FAILED.value
            rule_run.detail = {
                **(rule_run.detail or {}),
                "action": run.action,
                "code": run.error_code,
                "message": reason,
            }
            rule_run.save(update_fields=["outcome", "detail"])
            AuditLog.objects.record(
                "event_rule_failed",
                actor_type="system",
                ticket_id=rule_run.ticket_id,
                payload={
                    "event_rule": str(rule_run.event_rule_id),
                    "name": rule_run.event_rule.name,
                    "event": rule_run.event_rule.event,
                    "event_id": str(rule_run.event_id),
                    "action": run.action,
                    "code": run.error_code,
                    "message": reason,
                },
            )
            self._write_system_note(
                rule_run.ticket,
                f"Event rule '{rule_run.event_rule.name}' ({rule_run.event_rule.event}) failed "
                f"on action '{run.action}': {reason}",
            )
            return

        if rule_run.outcome == EventRuleOutcome.FAILED.value:
            return
        pending = ActionRun.objects.filter(event_rule_run_id=rule_run.id).exclude(
            state__in=[RunState.SUCCEEDED.value, RunState.SKIPPED.value]
        )
        if not pending.exists():
            rule_run.outcome = EventRuleOutcome.SUCCEEDED.value
            rule_run.save(update_fields=["outcome"])

    def on_transfer_failed(self, transfer: Transfer, ticket: Ticket, reason: str) -> None:
        """Called by `engine.fail()` when an async `before` action fails on a `Trigger.EVENT`
        transfer spawned by an event rule's `move_status` action."""
        if transfer.trigger != Trigger.EVENT.value:
            return
        matching_runs = list(
            ActionRun.objects.filter(
                ticket=ticket,
                event_rule_run__isnull=False,
                output__transfer=str(transfer.id),
            ).select_related("event_rule_run", "event_rule_run__event_rule")
        )
        for ar in matching_runs:
            rule_run = ar.event_rule_run
            if rule_run is None:
                continue
            rule_run.outcome = EventRuleOutcome.FAILED.value
            rule_run.detail = {**(rule_run.detail or {}), "failure_reason": reason}
            rule_run.save(update_fields=["outcome", "detail"])
            self._write_system_note(
                ticket,
                f"Event rule '{rule_run.event_rule.name}' ({rule_run.event_rule.event}) move "
                f"failed before committing: {reason}",
            )

    # ── internals ──

    def _build_payload(self, ticket: Ticket, event: Event) -> dict[str, Any]:
        snap = WebhookPayload(
            event=event.name,
            event_id=event.event_id,
            occurred_at=event.occurred_at,
            ticket=ticket,
            data=event.data,
        ).snapshot(ticket)
        return {
            "ticket": snap,
            "data": dict(event.data),
            "field": TicketFieldValue.objects.by_name(ticket),
        }

    def _claim_run(
        self,
        rule: WorkflowEventRule,
        event_id: uuid.UUID,
        ticket: Ticket,
        outcome: EventRuleOutcome,
        *,
        detail: dict[str, Any] | None = None,
    ) -> WorkflowEventRuleRun | None:
        """Atomically claims `(rule, event_id)`; returns the created row or None if already claimed."""
        try:
            with transaction.atomic():
                run, created = WorkflowEventRuleRun.objects.get_or_create(
                    event_rule=rule,
                    event_id=event_id,
                    defaults={
                        "ticket": ticket,
                        "outcome": outcome.value,
                        "detail": detail or {},
                    },
                )
                return run if created else None
        except IntegrityError:
            return None

    def _write_system_note(self, ticket: Ticket, text: str) -> None:
        comments.system(ticket, text, visibility=CommentVisibility.INTERNAL)

    def _resolve_status(
        self, workflow: Workflow, status_id: uuid.UUID | None
    ) -> WorkflowStatus | None:
        if status_id is None:
            return None
        status = workflow.statuses.filter(pk=status_id).first()
        if status is None:
            raise EventRuleError(
                422,
                EventRuleRefusal.STATUS_UNKNOWN,
                f"status {status_id} is not in workflow {workflow.name!r}",
            )
        return status

    def _validate(
        self,
        workflow: Workflow,
        status: WorkflowStatus | None,
        event: str,
        conditions: Sequence[Mapping[str, Any]],
        actions: Sequence[ActionIn] | None,
    ) -> None:
        from apps.lifecycle.services.config import workflow_config

        if status is not None and status.is_triage:
            raise EventRuleError(
                422,
                EventRuleRefusal.TRIAGE_STATUS,
                "cannot pin an event rule to triage (new)",
            )
        try:
            ev = NotificationEvent(event)
        except ValueError as exc:
            raise EventRuleError(
                422,
                EventRuleRefusal.EVENT_HAS_NO_TICKET,
                f"unknown event {event!r}",
            ) from exc
        if ev not in TICKET_EVENT_RULE_EVENTS:
            raise EventRuleError(
                422,
                EventRuleRefusal.EVENT_HAS_NO_TICKET,
                f"event {event!r} does not carry a ticket",
            )
        workflow_fields = set(workflow.fields.values_list("name", flat=True))
        cond_errors = validate_conditions(conditions, workflow_fields)
        if cond_errors:
            raise EventRuleError(
                422,
                EventRuleRefusal.CONDITION_INVALID,
                "; ".join(cond_errors),
                details=cond_errors,
            )
        if actions is not None:
            if not actions:
                raise EventRuleError(
                    422,
                    EventRuleRefusal.ACTIONS_INVALID,
                    "an event rule needs at least one action",
                )
            act_errors = workflow_config.action_errors(actions, workflow, owner="event")
            if act_errors:
                raise EventRuleError(
                    422,
                    EventRuleRefusal.ACTIONS_INVALID,
                    "; ".join(act_errors),
                    details=act_errors,
                )

    def _reason(self, given: str | None) -> str:
        reason = (given or "").strip()
        if not reason:
            raise EventRuleError(
                422, EventRuleRefusal.REASON_REQUIRED, "say why the event rule changes"
            )
        return reason

    def _audit(self, event: str, actor: User, rule: WorkflowEventRule, reason: str) -> None:
        AuditLog.objects.record(
            event,
            actor_type="human",
            actor_id=actor.id,
            payload={
                "event_rule": str(rule.id),
                "workflow": str(rule.workflow_id),
                "status": rule.status.key if rule.status else None,
                "name": rule.name,
                "event": rule.event,
                "conditions": rule.conditions,
                "order": rule.order,
                "is_active": rule.is_active,
                "reason": reason,
            },
        )


# --- event rules ---

event_rules = EventRules()
