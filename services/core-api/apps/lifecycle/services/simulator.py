"""Stateless dry-run workflow simulator: steps a virtual demo ticket through a workflow and
emits a step-by-step trace of rule evaluations, SLA state, actions, and event chains with zero
database writes or external side effects."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.utils import timezone

from apps.lifecycle.domain.conditions import (
    TICKET_EVENT_RULE_EVENTS,
    evaluate_clause,
    resolve_path,
)
from apps.lifecycle.domain.effects import move_effects
from apps.lifecycle.domain.errors import LifecycleError
from apps.lifecycle.domain.resolver import (
    allowed_moves,
    plan_runs,
    resolve,
    usual_move,
    workflow_map,
)
from apps.lifecycle.domain.rules import (
    EVENTS,
    RULES,
    ConfiguredRule,
    EventCode,
    FieldType,
    RuleCode,
    RuleContext,
    _Placeholders,
    accepts,
    coerce,
    violations,
)
from apps.lifecycle.domain.selection import select_workflow
from apps.lifecycle.domain.vocabulary import (
    ActionCode,
    Phase,
    PipelineStatus,
    Trigger,
)
from apps.lifecycle.models import (
    CustomField,
    IdleTimer,
    Transition,
    Workflow,
    WorkflowAction,
    WorkflowEventRule,
    WorkflowStatus,
    WorkflowTrigger,
)
from apps.lifecycle.request_schema import SimTicketStateIn, SimulateIn
from apps.lifecycle.services.actions import HANDLERS, redact_webhook_headers
from apps.lifecycle.utils.templates import render, render_json
from apps.notifications.domain.vocabulary import NotificationEvent

MAX_SIM_DEPTH = 12

_BRANCH_TO_STATUS = {
    "auto_route": PipelineStatus.AUTO_ROUTED.value,
    "hitl": PipelineStatus.PENDING_REVIEW.value,
    "escalate": PipelineStatus.ESCALATED.value,
    "block": PipelineStatus.BLOCKED.value,
}


@dataclass
class _SimState:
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
    fields: dict[str, Any] = field(default_factory=dict)
    timer_occurrences: dict[str, int] = field(default_factory=dict)
    visited_status_ids: list[str] = field(default_factory=list)
    traversed_transition_ids: list[str] = field(default_factory=list)

    @classmethod
    def from_input(cls, raw: SimTicketStateIn) -> _SimState:
        return cls(
            public_id=raw.public_id,
            subject=raw.subject,
            body=raw.body,
            category=raw.category,
            branch=raw.branch.value if raw.branch is not None else None,
            priority=raw.priority.value,
            assigned_team=raw.assigned_team,
            assignee=raw.assignee,
            reporter=raw.reporter,
            reporter_email=raw.reporter_email,
            customer_tier=raw.customer_tier,
            routing_reason_code=raw.routing_reason_code,
            held_by_security=raw.held_by_security,
            text_withheld=raw.text_withheld,
            status_id=raw.status_id,
            status_key=raw.status_key,
            status_name=raw.status_name,
            status_kind=raw.status_kind,
            sla_state=raw.sla_state,
            fields=dict(raw.fields),
            timer_occurrences={str(k): int(v) for k, v in raw.timer_occurrences.items()},
            visited_status_ids=list(raw.visited_status_ids),
            traversed_transition_ids=list(raw.traversed_transition_ids),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "public_id": self.public_id,
            "subject": self.subject,
            "body": self.body,
            "category": self.category,
            "branch": self.branch,
            "priority": self.priority,
            "assigned_team": self.assigned_team,
            "assignee": self.assignee,
            "reporter": self.reporter,
            "reporter_email": self.reporter_email,
            "customer_tier": self.customer_tier,
            "routing_reason_code": self.routing_reason_code,
            "held_by_security": self.held_by_security,
            "text_withheld": self.text_withheld,
            "status_id": self.status_id,
            "status_key": self.status_key,
            "status_name": self.status_name,
            "status_kind": self.status_kind,
            "sla_state": self.sla_state,
            "fields": self.fields,
            "timer_occurrences": self.timer_occurrences,
            "visited_status_ids": self.visited_status_ids,
            "traversed_transition_ids": self.traversed_transition_ids,
        }


@dataclass
class _WfBundle:
    workflow: Workflow
    statuses: list[WorkflowStatus]
    statuses_by_id: dict[uuid.UUID, WorkflowStatus]
    statuses_by_key: dict[str, WorkflowStatus]
    transitions: list[Transition]
    fields: list[CustomField]
    fields_by_id: dict[uuid.UUID, CustomField]
    fields_by_name: dict[str, CustomField]
    event_rules: list[WorkflowEventRule]
    idle_timers: list[IdleTimer]

    @classmethod
    def load(cls, workflow: Workflow) -> _WfBundle:
        statuses = sorted(workflow.statuses.all(), key=lambda s: (s.order, s.name))
        transitions = list(workflow.transitions.all())
        fields = sorted(workflow.fields.all(), key=lambda f: (f.order, f.name))
        event_rules = sorted(
            (r for r in workflow.event_rules.all() if r.is_active),
            key=lambda r: (r.order, r.created_at, str(r.id)),
        )
        idle_timers = sorted(
            (t for t in workflow.idle_timers.all() if t.is_active),
            key=lambda t: (t.status_key, t.business_minutes),
        )
        return cls(
            workflow=workflow,
            statuses=statuses,
            statuses_by_id={s.id: s for s in statuses},
            statuses_by_key={s.key: s for s in statuses},
            transitions=transitions,
            fields=fields,
            fields_by_id={f.id: f for f in fields},
            fields_by_name={f.name: f for f in fields},
            event_rules=event_rules,
            idle_timers=idle_timers,
        )


def _sla_state_for(status: WorkflowStatus) -> str:
    if status.is_completed:
        return "stopped"
    if status.is_backlog:
        return "not_started"
    if status.pauses_sla:
        return "paused"
    return "running"


def _sla_reason(status: WorkflowStatus, sla_state: str) -> str:
    if sla_state == "stopped":
        return f"Status '{status.name}' is completed — SLA clocks stop."
    if sla_state == "not_started":
        return f"Status '{status.name}' is backlog — SLA clocks have not started."
    if sla_state == "paused":
        return f"Status '{status.name}' has pauses_sla enabled — SLA clocks pause."
    return f"Status '{status.name}' is active — SLA clocks run."


def _trace(
    kind: str,
    title: str,
    detail: str = "",
    *,
    status: str = "info",
    phase: str | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "title": title,
        "detail": detail,
        "status": status,
        "phase": phase,
        "data": data or {},
    }


def _rule_context() -> RuleContext:
    return RuleContext(
        today=timezone.localdate(),
        sla_due=None,
        pattern_timeout=settings.LIFECYCLE_RULE_PATTERN_TIMEOUT_SEC,
    )


class WorkflowSimulator:
    """Runs dry-run simulation commands against a `Workflow` without mutating the database."""

    def simulate(self, workflow: Workflow, payload: SimulateIn) -> dict[str, Any]:
        bundle = _WfBundle.load(workflow)
        state = _SimState.from_input(payload.state)
        trace: list[dict[str, Any]] = []

        # Sync status metadata when continuing an existing simulation.
        if payload.command != "init" and state.status_id is not None:
            current = bundle.statuses_by_id.get(state.status_id)
            if current is not None:
                state.status_key = current.key
                state.status_name = current.name
                state.status_kind = current.kind
                state.sla_state = _sla_state_for(current)

        match payload.command:
            case "init":
                self._cmd_init(bundle, state, trace)
            case "move":
                self._cmd_move(bundle, state, payload, trace)
            case "set_fields":
                self._cmd_set_fields(bundle, state, payload.field_updates, trace, depth=0)
            case "fire_event":
                self._cmd_fire_event(
                    bundle, state, payload.event_name, payload.event_data, trace
                )
            case "fire_idle_timer":
                self._cmd_fire_idle_timer(bundle, state, payload.timer_id, trace)

        trigger_match = self._evaluate_trigger_match(bundle.workflow, state)
        moves = self._compute_moves(bundle, state)
        timers = self._armed_timers(bundle, state)
        return {
            "state": state.to_dict(),
            "trigger_match": trigger_match,
            "moves": moves,
            "armed_timers": timers,
            "trace": trace,
        }

    # ── commands ──

    def _cmd_init(
        self, bundle: _WfBundle, state: _SimState, trace: list[dict[str, Any]]
    ) -> None:
        start = self._pick_start_status(bundle, state)
        state.status_id = start.id
        state.status_key = start.key
        state.status_name = start.name
        state.status_kind = start.kind
        state.sla_state = _sla_state_for(start)
        state.timer_occurrences = {}
        state.visited_status_ids = [str(start.id)]
        state.traversed_transition_ids = []

        trigger_match = self._evaluate_trigger_match(bundle.workflow, state)
        trace.append(
            _trace(
                "entry",
                f"Demo ticket enters at '{start.name}' ({start.key})",
                trigger_match["explanation"],
                status="pass" if trigger_match["matched_this_workflow"] else "warn",
                data={
                    "status_key": start.key,
                    "branch": state.branch,
                    "matched_this_workflow": trigger_match["matched_this_workflow"],
                    "selected_workflow": trigger_match["selected_workflow_name"],
                },
            )
        )
        trace.append(
            _trace(
                "sla_change",
                f"SLA state: {state.sla_state}",
                _sla_reason(start, state.sla_state),
                status="info",
                data={"from": None, "to": state.sla_state},
            )
        )

        # Run any enter actions configured on the starting status, then handoff event.
        enter_actions = self._active_actions(start.actions.all())
        deferred: list[str] = []
        for act in enter_actions:
            self._execute_action(
                bundle,
                state,
                act,
                Phase.ENTER.value,
                trace,
                depth=0,
                deferred_moves=deferred,
            )
        self._dispatch_event(
            bundle,
            state,
            NotificationEvent.TICKET_HANDED_OFF.value,
            {"branch": state.branch, "status": start.key},
            trace,
            depth=1,
        )
        for target_key in deferred:
            target = bundle.statuses_by_key.get(target_key)
            if target is not None:
                self._run_move(
                    bundle,
                    state,
                    target.id,
                    Trigger.ACTION,
                    trace,
                    depth=1,
                    simulate_before_abort=False,
                )

    def _cmd_move(
        self,
        bundle: _WfBundle,
        state: _SimState,
        payload: SimulateIn,
        trace: list[dict[str, Any]],
    ) -> None:
        if payload.target_status_id is None:
            trace.append(_trace("error", "No target status specified", status="fail"))
            return
        self._run_move(
            bundle,
            state,
            payload.target_status_id,
            Trigger.MANUAL,
            trace,
            depth=0,
            simulate_before_abort=payload.simulate_before_abort,
        )

    def _cmd_set_fields(
        self,
        bundle: _WfBundle,
        state: _SimState,
        updates: dict[str, Any],
        trace: list[dict[str, Any]],
        *,
        depth: int,
    ) -> None:
        if depth > MAX_SIM_DEPTH:
            trace.append(
                _trace(
                    "warning",
                    f"Automation chain stopped at depth {MAX_SIM_DEPTH}",
                    "Possible circular field event or rule loop detected.",
                    status="warn",
                )
            )
            return

        ctx = _rule_context()
        for name, raw in updates.items():
            cf = bundle.fields_by_name.get(name)
            if cf is None:
                trace.append(
                    _trace("error", f"Unknown custom field '{name}'", status="fail")
                )
                continue

            ft = FieldType(cf.field_type)
            coerced = coerce(ft, raw)
            if not accepts(ft, coerced, list(cf.options)):
                trace.append(
                    _trace(
                        "error",
                        f"Invalid value for '{cf.name}' ({ft.value})",
                        f"Value {coerced!r} is not valid for field type '{ft.value}'.",
                        status="fail",
                    )
                )
                continue

            active_rules = [
                ConfiguredRule(str(r.id), RuleCode(r.rule), r.params, str(cf.id), cf.name)
                for r in cf.rules.all()
                if r.is_active
            ]
            broken = violations(active_rules, {str(cf.id): coerced}, ctx)
            if broken:
                trace.append(
                    _trace(
                        "error",
                        f"Field '{cf.name}' failed validation",
                        "; ".join(v.message for v in broken),
                        status="fail",
                    )
                )
                continue

            old = state.fields.get(cf.name)
            state.fields[cf.name] = coerced
            trace.append(
                _trace(
                    "field_update",
                    f"Updated field '{cf.name}'",
                    f"{old!r} → {coerced!r}",
                    status="pass",
                    data={"field": cf.name, "from": old, "to": coerced},
                )
            )

            # Evaluate field events
            for fe in cf.events.all():
                if not fe.is_active:
                    continue
                code = EventCode(fe.event)
                spec = EVENTS[code]
                if not spec.fires(old, coerced, fe.params):
                    continue
                trace.append(
                    _trace(
                        "field_event",
                        f"Field event '{spec.name}' fired on '{cf.name}'",
                        spec.description,
                        status="pass",
                        data={"field": cf.name, "event": code.value},
                    )
                )
                for act in self._active_actions(fe.actions.all()):
                    self._execute_action(
                        bundle,
                        state,
                        act,
                        Phase.EVENT.value,
                        trace,
                        depth=depth + 1,
                    )

            # Emit ticket.field_changed to event rules
            self._dispatch_event(
                bundle,
                state,
                NotificationEvent.TICKET_FIELD_CHANGED.value,
                {"field": cf.name, "from": old, "to": coerced},
                trace,
                depth=depth + 1,
            )

    def _cmd_fire_event(
        self,
        bundle: _WfBundle,
        state: _SimState,
        event_name: str | None,
        event_data: dict[str, Any],
        trace: list[dict[str, Any]],
    ) -> None:
        if not event_name:
            trace.append(_trace("error", "No event name specified", status="fail"))
            return
        try:
            ev = NotificationEvent(event_name)
        except ValueError:
            trace.append(
                _trace("error", f"Unknown event '{event_name}'", status="fail")
            )
            return
        if ev not in TICKET_EVENT_RULE_EVENTS:
            trace.append(
                _trace(
                    "error",
                    f"Event '{event_name}' does not carry a ticket",
                    status="fail",
                )
            )
            return
        self._dispatch_event(bundle, state, ev.value, event_data, trace, depth=0)

    def _cmd_fire_idle_timer(
        self,
        bundle: _WfBundle,
        state: _SimState,
        timer_id: uuid.UUID | None,
        trace: list[dict[str, Any]],
    ) -> None:
        if timer_id is None:
            trace.append(_trace("error", "No idle timer specified", status="fail"))
            return
        timer = next((t for t in bundle.idle_timers if t.id == timer_id), None)
        if timer is None:
            trace.append(
                _trace(
                    "error",
                    f"Idle timer {timer_id} not found or inactive on this workflow",
                    status="fail",
                )
            )
            return
        if timer.status_key != state.status_key:
            trace.append(
                _trace(
                    "error",
                    f"Idle timer is for status '{timer.status_key}', ticket is at '{state.status_key}'",
                    status="fail",
                )
            )
            return
        key = str(timer.id)
        occ = state.timer_occurrences.get(key, 0) + 1
        if occ > 1 and not timer.repeat:
            trace.append(
                _trace(
                    "warning",
                    f"One-shot idle timer ({timer.business_minutes}m) already fired in this stay",
                    "Non-repeating idle timers fire once per stay in a status.",
                    status="warn",
                )
            )
            return
        state.timer_occurrences[key] = occ
        self._dispatch_event(
            bundle,
            state,
            NotificationEvent.TICKET_IDLE.value,
            {
                "status": timer.status_key,
                "business_minutes": timer.business_minutes,
                "occurrence": occ,
                "timer": key,
            },
            trace,
            depth=0,
        )

    # ── core transition & event mechanics ──

    def _run_move(
        self,
        bundle: _WfBundle,
        state: _SimState,
        target_status_id: uuid.UUID,
        trigger: Trigger,
        trace: list[dict[str, Any]],
        *,
        depth: int,
        simulate_before_abort: bool,
    ) -> None:
        if depth > MAX_SIM_DEPTH:
            trace.append(
                _trace(
                    "warning",
                    f"Automation chain stopped at depth {MAX_SIM_DEPTH}",
                    "Possible circular transition / event-rule loop detected.",
                    status="warn",
                )
            )
            return

        current = (
            bundle.statuses_by_id.get(state.status_id) if state.status_id is not None else None
        )
        target = bundle.statuses_by_id.get(target_status_id)
        if target is None:
            trace.append(
                _trace(
                    "error",
                    f"Target status {target_status_id} is not in this workflow",
                    status="fail",
                )
            )
            return

        try:
            resolution = resolve(
                current=current,
                target=target,
                workflow=bundle.workflow,
                transitions=bundle.transitions,
                trigger=trigger,
            )
        except LifecycleError as exc:
            trace.append(
                _trace(
                    "error",
                    f"Move to '{target.name}' refused ({exc.code.value})",
                    exc.message,
                    status="fail",
                )
            )
            return

        if resolution is None:
            trace.append(
                _trace(
                    "status_change",
                    f"Already at '{target.name}'",
                    "No status change occurred.",
                    status="info",
                )
            )
            return

        transition = resolution.transition
        # 1. Transition rule checks
        if transition is not None:
            checks = self._evaluate_transition_rules(bundle, transition, state)
            for check in checks:
                trace.append(
                    _trace(
                        "rule_check",
                        f"Rule on '{check['field_name']}': {check['rule']}",
                        check["message"],
                        status="pass" if check["passed"] else "fail",
                        data=check,
                    )
                )
            failed = [c for c in checks if not c["passed"]]
            if failed:
                trace.append(
                    _trace(
                        "error",
                        f"Move to '{target.name}' blocked ({len(failed)} rule(s) failed)",
                        "; ".join(c["message"] for c in failed),
                        status="fail",
                    )
                )
                return

        # 2. Plan phased actions
        t_actions = list(transition.actions.all()) if transition is not None else []
        s_actions = list(target.actions.all())
        planned = plan_runs(t_actions, s_actions)
        before_runs = [p for p in planned if p.phase is Phase.BEFORE]
        enter_runs = [p for p in planned if p.phase is Phase.ENTER]
        after_runs = [p for p in planned if p.phase is Phase.AFTER]

        transfer_meta = {
            "id": "sim-transfer",
            "trigger": trigger.value,
            "direction": resolution.direction.value if resolution.direction else "",
            "by": "admin (demo)" if trigger is Trigger.MANUAL else "system",
            "beforeStatus": current.name if current else "",
            "beforeStatusKey": current.key if current else "",
            "afterStatus": target.name,
            "afterStatusKey": target.key,
        }
        deferred_moves: list[str] = []

        # 3. Execute BEFORE actions
        for run in before_runs:
            handler = HANDLERS[ActionCode(run.action.action)]
            if handler.blocking:
                trace.append(
                    _trace(
                        "warning",
                        f"Move waits for BEFORE action '{handler.name}'",
                        "In production, this move stays pending until the external call succeeds.",
                        status="info",
                        phase=Phase.BEFORE.value,
                    )
                )
                if simulate_before_abort:
                    self._execute_action(
                        bundle,
                        state,
                        run.action,
                        Phase.BEFORE.value,
                        trace,
                        depth=depth,
                        transfer_meta=transfer_meta,
                        deferred_moves=deferred_moves,
                    )
                    trace.append(
                        _trace(
                            "error",
                            f"Move to '{target.name}' aborted by BEFORE action '{handler.name}'",
                            "Simulated 4xx failure aborted the transfer before changing status.",
                            status="fail",
                            phase=Phase.BEFORE.value,
                        )
                    )
                    return
            self._execute_action(
                bundle,
                state,
                run.action,
                Phase.BEFORE.value,
                trace,
                depth=depth,
                transfer_meta=transfer_meta,
                deferred_moves=deferred_moves,
            )

        # 4. Commit virtual status change
        prev_sla = state.sla_state
        next_sla = _sla_state_for(target)
        state.status_id = target.id
        state.status_key = target.key
        state.status_name = target.name
        state.status_kind = target.kind
        state.sla_state = next_sla
        state.timer_occurrences = {}
        state.visited_status_ids.append(str(target.id))
        if transition is not None:
            state.traversed_transition_ids.append(str(transition.id))

        move_label = (
            f"Back to {target.name}"
            if transition is not None and resolution.direction and resolution.direction.value == "reverse"
            else (transition.name if transition is not None else trigger.value)
        )
        trace.append(
            _trace(
                "status_change",
                f"{current.name if current else 'Start'} → {target.name}",
                f"Via '{move_label}' (trigger: {trigger.value})",
                status="pass",
                data={
                    "from_key": current.key if current else None,
                    "to_key": target.key,
                    "transition_name": move_label,
                    "trigger": trigger.value,
                },
            )
        )
        if next_sla != prev_sla:
            trace.append(
                _trace(
                    "sla_change",
                    f"SLA: {prev_sla} → {next_sla}",
                    _sla_reason(target, next_sla),
                    status="info",
                    data={"from": prev_sla, "to": next_sla},
                )
            )

        # 5. Execute ENTER and AFTER actions
        for run in enter_runs + after_runs:
            self._execute_action(
                bundle,
                state,
                run.action,
                run.phase.value,
                trace,
                depth=depth,
                transfer_meta=transfer_meta,
                deferred_moves=deferred_moves,
            )

        # 6. Emit status events matching engine.py:_publish_status_entered_inner
        self._dispatch_event(
            bundle,
            state,
            NotificationEvent.TICKET_MOVED.value,
            {
                "from": current.key if current else None,
                "to": target.key,
                "trigger": trigger.value,
                "by": "admin" if trigger is Trigger.MANUAL else "system",
            },
            trace,
            depth=depth + 1,
        )
        if target.key == PipelineStatus.BLOCKED.value and (
            current is None or current.key != target.key
        ):
            self._dispatch_event(
                bundle,
                state,
                NotificationEvent.TICKET_BLOCKED.value,
                {"status": target.key},
                trace,
                depth=depth + 1,
            )
        elif target.key == PipelineStatus.ESCALATED.value and (
            current is None or current.key != target.key
        ):
            self._dispatch_event(
                bundle,
                state,
                NotificationEvent.TICKET_ESCALATED.value,
                {"status": target.key},
                trace,
                depth=depth + 1,
            )

        # 7. Run deferred move_status actions collected during transfer
        for next_key in deferred_moves:
            next_status = bundle.statuses_by_key.get(next_key)
            if next_status is None:
                trace.append(
                    _trace(
                        "error",
                        f"Deferred move failed: unknown status '{next_key}'",
                        status="fail",
                    )
                )
                continue
            if next_status.id == state.status_id:
                continue
            self._run_move(
                bundle,
                state,
                next_status.id,
                Trigger.ACTION,
                trace,
                depth=depth + 1,
                simulate_before_abort=False,
            )

    def _dispatch_event(
        self,
        bundle: _WfBundle,
        state: _SimState,
        event_name: str,
        event_data: dict[str, Any],
        trace: list[dict[str, Any]],
        *,
        depth: int,
    ) -> None:
        if depth > MAX_SIM_DEPTH:
            trace.append(
                _trace(
                    "warning",
                    f"Event chain stopped at depth {MAX_SIM_DEPTH}",
                    f"Skipped '{event_name}' to prevent an infinite automation loop.",
                    status="warn",
                )
            )
            return

        matching_rules = [
            r
            for r in bundle.event_rules
            if r.event == event_name
            and (r.status_id is None or r.status_id == state.status_id)
        ]

        trace.append(
            _trace(
                "event_emitted",
                f"Event emitted: {event_name}",
                (
                    f"{len(matching_rules)} rule(s) listening at current status."
                    if matching_rules
                    else "No active event rules listening for this event here."
                ),
                status="info",
                data={"event": event_name, "data": event_data},
            )
        )
        if not matching_rules:
            return

        payload = {
            "ticket": {
                "status": state.status_key,
                "status_kind": state.status_kind,
                "category": state.category,
                "tags": [state.category] if state.category else [],
                "priority": state.priority,
                "assigned_team": state.assigned_team,
                "assignee": state.assignee,
                "customer_tier": state.customer_tier,
                "routing": {
                    "branch": state.branch,
                    "reason_code": state.routing_reason_code,
                },
                "held_by_security": state.held_by_security,
                "text_withheld": state.text_withheld,
            },
            "data": dict(event_data),
            "field": dict(state.fields),
        }

        for rule in matching_rules:
            clauses = rule.conditions or []
            clause_results = []
            all_passed = True
            for clause in clauses:
                path = str(clause.get("path", ""))
                actual = resolve_path(path, payload)
                passed = evaluate_clause(clause, payload)
                if not passed:
                    all_passed = False
                clause_results.append(
                    {
                        "path": path,
                        "op": str(clause.get("op", "")),
                        "expected": clause.get("value"),
                        "actual": actual,
                        "passed": passed,
                    }
                )

            rule_actions = self._active_actions(rule.actions.all())
            trace.append(
                _trace(
                    "event_rule",
                    f"Rule '{rule.name}' {'matched' if all_passed else 'did not match'}",
                    (
                        f"All {len(clause_results)} condition(s) passed — running {len(rule_actions)} action(s)."
                        if all_passed and clause_results
                        else (
                            f"Unconditional match — running {len(rule_actions)} action(s)."
                            if all_passed
                            else "One or more conditions evaluated to false."
                        )
                    ),
                    status="pass" if all_passed else "fail",
                    phase=Phase.EVENT.value,
                    data={
                        "rule_id": str(rule.id),
                        "rule_name": rule.name,
                        "event": rule.event,
                        "matched": all_passed,
                        "clauses": clause_results,
                    },
                )
            )
            if not all_passed:
                continue

            for act in rule_actions:
                self._execute_action(
                    bundle,
                    state,
                    act,
                    Phase.EVENT.value,
                    trace,
                    depth=depth + 1,
                    event_data=event_data,
                )

    def _execute_action(
        self,
        bundle: _WfBundle,
        state: _SimState,
        action: WorkflowAction,
        phase: str,
        trace: list[dict[str, Any]],
        *,
        depth: int,
        transfer_meta: dict[str, str] | None = None,
        event_data: dict[str, Any] | None = None,
        deferred_moves: list[str] | None = None,
    ) -> None:
        code = ActionCode(action.action)
        handler = HANDLERS[code]
        variables = self._build_template_vars(
            bundle, state, transfer_meta=transfer_meta, event_data=event_data
        )
        unknown: list[str] = []
        try:
            rendered = {
                k: render_json(v, variables, unknown)
                if k in handler.json_params
                else render(v, variables, unknown)
                for k, v in (action.params or {}).items()
            }
        except ValueError as exc:
            trace.append(
                _trace(
                    "error",
                    f"Action '{handler.name}' template error",
                    f"Invalid JSON template: {exc}",
                    status="fail",
                    phase=phase,
                )
            )
            return

        if code is ActionCode.CALL_WEBHOOK and "headers" in rendered:
            rendered["headers"] = redact_webhook_headers(rendered.get("headers"))

        warning_note = (
            f" (unknown placeholder(s): {', '.join(unknown)})" if unknown else ""
        )

        match code:
            case ActionCode.SET_FIELD:
                fname = str(rendered.get("field", ""))
                val = rendered.get("value")
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Set field '{fname}' = {val!r}{warning_note}",
                        "Applied to demo ticket.",
                        status="pass",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )
                self._cmd_set_fields(bundle, state, {fname: val}, trace, depth=depth + 1)

            case ActionCode.CLEAR_FIELD:
                fname = str(rendered.get("field", ""))
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Clear field '{fname}'{warning_note}",
                        "Cleared on demo ticket.",
                        status="pass",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )
                self._cmd_set_fields(bundle, state, {fname: None}, trace, depth=depth + 1)

            case ActionCode.ASSIGN_USER:
                uname = str(rendered.get("username", ""))
                prev = state.assignee
                state.assignee = uname or None
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Assign user → {uname or 'unassigned'}{warning_note}",
                        f"Assignee changed: {prev or 'none'} → {state.assignee or 'none'}.",
                        status="pass",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )

            case ActionCode.ASSIGN_TEAM:
                team = str(rendered.get("team", ""))
                pick = bool(rendered.get("pick_member", False))
                replace = bool(rendered.get("replace_owner", False))
                if state.assignee and not replace:
                    detail = f"Kept existing owner '{state.assignee}' (replace_owner is off)."
                else:
                    state.assigned_team = team or None
                    if replace:
                        state.assignee = "(picked by strategy)" if pick else None
                    elif pick and not state.assignee:
                        state.assignee = "(picked by strategy)"
                    detail = f"Moved to team '{team}'" + (
                        " and would pick a member." if pick else "."
                    )
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Assign team → {team}{warning_note}",
                        detail,
                        status="pass",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )

            case ActionCode.SET_PRIORITY:
                prio = str(rendered.get("priority", state.priority))
                prev = state.priority
                state.priority = prio
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Set priority {prev} → {prio}{warning_note}",
                        str(rendered.get("reason") or "Workflow action"),
                        status="pass",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )

            case ActionCode.MOVE_STATUS:
                target_key = str(rendered.get("status", ""))
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Move status → '{target_key}'{warning_note}",
                        (
                            "Queued until current transition finishes."
                            if deferred_moves is not None
                            else "Executing automatic status move."
                        ),
                        status="pass",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )
                if deferred_moves is not None:
                    deferred_moves.append(target_key)
                else:
                    target_status = bundle.statuses_by_key.get(target_key)
                    if target_status is None:
                        trace.append(
                            _trace(
                                "error",
                                f"Move action failed: unknown status '{target_key}'",
                                status="fail",
                                phase=phase,
                            )
                        )
                    elif target_status.id != state.status_id:
                        self._run_move(
                            bundle,
                            state,
                            target_status.id,
                            Trigger.EVENT if phase == Phase.EVENT.value else Trigger.ACTION,
                            trace,
                            depth=depth + 1,
                            simulate_before_abort=False,
                        )

            case ActionCode.ADD_COMMENT:
                vis = rendered.get("visibility", "internal")
                body = str(rendered.get("body", ""))
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Dry-run comment ({vis}){warning_note}",
                        body,
                        status="dry_run",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )

            case ActionCode.SEND_EMAIL:
                to = rendered.get("to", "")
                subject = rendered.get("subject", "")
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Dry-run email to {to}{warning_note}",
                        f"Subject: {subject}",
                        status="dry_run",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )

            case ActionCode.SET_SLA:
                hours = rendered.get("business_hours", "")
                reason = rendered.get("reason", "")
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Dry-run SLA override: {hours} business hour(s){warning_note}",
                        str(reason),
                        status="dry_run",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )

            case ActionCode.CHANGE_WORKFLOW:
                wf_name = rendered.get("workflow", "")
                st_key = rendered.get("status", "")
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Dry-run change workflow → '{wf_name}' ({st_key}){warning_note}",
                        "Would transfer ticket to another workflow (not followed inside this workflow simulator).",
                        status="dry_run",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )

            case ActionCode.CALL_WEBHOOK:
                method = rendered.get("method", "POST")
                url = rendered.get("url", "")
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Dry-run webhook {method} {url}{warning_note}",
                        "Headers redacted; no outbound HTTP call made.",
                        status="dry_run",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )

            case ActionCode.TRIGGER_N8N:
                url = rendered.get("webhook_url", "")
                trace.append(
                    _trace(
                        "action",
                        f"[{phase}] Dry-run n8n trigger → {url}{warning_note}",
                        "Waits for async callback in production; no outbound call made.",
                        status="dry_run",
                        phase=phase,
                        data={"action": code.value, "params": rendered},
                    )
                )

    # ── helpers ──

    def _pick_start_status(self, bundle: _WfBundle, state: _SimState) -> WorkflowStatus:
        if state.status_id is not None and state.status_id in bundle.statuses_by_id:
            return bundle.statuses_by_id[state.status_id]
        preferred_key = _BRANCH_TO_STATUS.get(state.branch or "")
        if preferred_key and preferred_key in bundle.statuses_by_key:
            return bundle.statuses_by_key[preferred_key]
        if PipelineStatus.AUTO_ROUTED.value in bundle.statuses_by_key:
            return bundle.statuses_by_key[PipelineStatus.AUTO_ROUTED.value]
        handoff = next((s for s in bundle.statuses if s.is_handoff), None)
        if handoff is not None:
            return handoff
        non_triage = next((s for s in bundle.statuses if not s.is_triage), None)
        return non_triage or bundle.statuses[0]

    def _active_actions(self, actions: Any) -> list[WorkflowAction]:
        return sorted(
            (a for a in actions if a.is_active),
            key=lambda a: (a.sort_order, str(a.id)),
        )

    def _evaluate_trigger_match(
        self, workflow: Workflow, state: _SimState
    ) -> dict[str, Any]:
        all_triggers = list(WorkflowTrigger.objects.select_related("workflow").all())
        default_wf = Workflow.objects.default()
        selection = select_workflow(
            all_triggers,
            state.category,
            state.branch,
            state.priority,
            default_workflow=default_wf.id,
            include_inactive=False,
        )
        wf_names = dict(Workflow.objects.values_list("id", "name"))
        selected_id = selection.workflow_id
        selected_name = wf_names.get(selected_id) if selected_id else None
        matched_this = selected_id == workflow.id

        if selection.trigger is not None:
            t = selection.trigger
            keys = (
                f"category={t.category_id or 'any'}, "
                f"branch={t.branch or 'any'}, "
                f"priority={t.priority or 'any'}"
            )
            if matched_this:
                explanation = f"Matched entry rule on this workflow ({keys})."
            else:
                explanation = (
                    f"Entry rule on '{selected_name}' ({keys}) is more specific "
                    f"and would capture this ticket instead."
                )
        elif selection.selected_by == "current":
            matched_this = True
            explanation = (
                "No category set: ticket stays in its current workflow (no entry rule needed)."
            )
        else:
            if matched_this:
                explanation = (
                    "No entry rule matched; routed here because this is the default workflow."
                )
            else:
                explanation = (
                    f"No entry rule on this workflow matched; ticket would fall back to "
                    f"default workflow '{selected_name}'."
                )

        return {
            "matched_this_workflow": matched_this,
            "selected_workflow_id": selected_id,
            "selected_workflow_name": selected_name,
            "selected_by": selection.selected_by,
            "matched_trigger_id": selection.trigger.id if selection.trigger else None,
            "tied_workflow_ids": list(selection.tied),
            "explanation": explanation,
        }

    def _evaluate_transition_rules(
        self, bundle: _WfBundle, transition: Transition, state: _SimState
    ) -> list[dict[str, Any]]:
        ctx = _rule_context()
        results: list[dict[str, Any]] = []
        for rule in transition.rules.all():
            if not rule.is_active:
                continue
            cf = bundle.fields_by_id.get(rule.field_id)
            field_name = cf.name if cf is not None else str(rule.field_id)
            code = RuleCode(rule.rule)
            spec = RULES[code]
            val = state.fields.get(field_name)
            configured = ConfiguredRule(
                str(rule.id), code, rule.params, str(rule.field_id), field_name
            )
            broken = violations([configured], {str(rule.field_id): val}, ctx)
            passed = len(broken) == 0
            msg = (
                f"{spec.name} passed"
                if passed
                else broken[0].message
            )
            if passed and not msg:
                msg = spec.err_message.format_map(
                    _Placeholders(field=field_name, **{k: str(v) for k, v in rule.params.items()})
                )
            results.append(
                {
                    "field_id": str(rule.field_id),
                    "field_name": field_name,
                    "rule": code.value,
                    "params": dict(rule.params),
                    "passed": passed,
                    "message": msg,
                }
            )
        return results

    def _compute_moves(
        self, bundle: _WfBundle, state: _SimState
    ) -> list[dict[str, Any]]:
        current = (
            bundle.statuses_by_id.get(state.status_id) if state.status_id is not None else None
        )
        options = allowed_moves(
            current=current,
            workflow=bundle.workflow,
            statuses=bundle.statuses,
            transitions=bundle.transitions,
        )
        steps = workflow_map(
            workflow=bundle.workflow,
            statuses=bundle.statuses,
            transitions=bundle.transitions,
        )
        usual = usual_move(current, options, steps)
        variables = self._build_template_vars(bundle, state)

        out: list[dict[str, Any]] = []
        for opt in options:
            checks = (
                self._evaluate_transition_rules(bundle, opt.transition, state)
                if opt.transition is not None
                else []
            )
            t_actions = list(opt.transition.actions.all()) if opt.transition else []
            s_actions = list(opt.status.actions.all())
            planned = plan_runs(t_actions, s_actions)
            waits = any(
                p.phase is Phase.BEFORE and HANDLERS[ActionCode(p.action.action)].blocking
                for p in planned
            )
            effs = move_effects(
                [p.action for p in planned],
                variables,
                owned=bool(state.assignee),
            )
            out.append(
                {
                    "status_id": opt.status.id,
                    "status_key": opt.status.key,
                    "status_name": opt.status.name,
                    "status_color": opt.status.color,
                    "status_kind": opt.status.kind,
                    "pauses_sla": opt.status.pauses_sla,
                    "transition_id": opt.transition.id if opt.transition else None,
                    "transition_name": opt.name,
                    "direction": opt.direction.value if opt.direction else None,
                    "is_usual": usual is not None and opt.status.id == usual.status.id,
                    "allowed": all(c["passed"] for c in checks),
                    "waits": waits,
                    "rules": checks,
                    "effects": [{"kind": e.kind.value, "text": e.text} for e in effs],
                }
            )
        return out

    def _armed_timers(
        self, bundle: _WfBundle, state: _SimState
    ) -> list[dict[str, Any]]:
        if not state.status_key:
            return []
        return [
            {
                "id": t.id,
                "status_key": t.status_key,
                "business_minutes": t.business_minutes,
                "repeat": t.repeat,
                "next_occurrence": state.timer_occurrences.get(str(t.id), 0) + 1,
            }
            for t in bundle.idle_timers
            if t.status_key == state.status_key
        ]

    def _build_template_vars(
        self,
        bundle: _WfBundle,
        state: _SimState,
        *,
        transfer_meta: dict[str, str] | None = None,
        event_data: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        now = timezone.now()
        variables: dict[str, str] = {
            "ticket.id": state.public_id,
            "ticket.subject": state.subject,
            "ticket.body": state.body,
            "ticket.status": state.status_key or "",
            "ticket.statusName": state.status_name or state.status_key or "",
            "ticket.statusKind": state.status_kind or "",
            "ticket.workflow": bundle.workflow.name,
            "ticket.category": state.category or "",
            "ticket.tags": state.category or "",
            "ticket.assignedTeam": state.assigned_team or "",
            "ticket.assignee": state.assignee or "",
            "ticket.reporter": state.reporter,
            "ticket.reporterEmail": state.reporter_email,
            "ticket.piiLevel": "routine",
            "ticket.source": "form",
            "ticket.slaDueAt": "",
            "ticket.createdAt": now.isoformat(),
            "now": now.isoformat(),
            "today": timezone.localdate().isoformat(),
        }
        if transfer_meta is not None:
            variables |= {
                "transfer.id": transfer_meta.get("id", ""),
                "transfer.trigger": transfer_meta.get("trigger", ""),
                "transfer.direction": transfer_meta.get("direction", ""),
                "transfer.by": transfer_meta.get("by", "system"),
                "transfer.beforeStatus": transfer_meta.get("beforeStatus", ""),
                "transfer.beforeStatusKey": transfer_meta.get("beforeStatusKey", ""),
                "transfer.afterStatus": transfer_meta.get("afterStatus", ""),
                "transfer.afterStatusKey": transfer_meta.get("afterStatusKey", ""),
            }
        for f in bundle.fields:
            val = state.fields.get(f.name)
            variables[f"field.{f.name}"] = "" if val is None else str(val)
        if event_data:
            for k, v in event_data.items():
                variables[f"event.{k}"] = "" if v is None else str(v)
        return variables


workflow_simulator = WorkflowSimulator()
