"""Tests for unified n8n-style workflow event rules, repeating idle timers, and webhook headers (F19, ADR-0063)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.db import IntegrityError
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.events.services.bus import Event, event_bus
from apps.lifecycle.domain.errors import EventRuleError, LifecycleError
from apps.lifecycle.domain.rules import FieldType, RuleCode
from apps.lifecycle.domain.vocabulary import (
    ActionCode,
    EventRuleOutcome,
    FailureCode,
    Phase,
    PipelineStatus,
    RunState,
    StatusKind,
    TransitionPolicy,
    Trigger,
)
from apps.lifecycle.models import (
    ActionRun,
    IdleNotice,
    TicketFieldValue,
    Transfer,
    TransitionRule,
    WorkflowAction,
    WorkflowEventRuleRun,
    WorkflowStatus,
)
from apps.lifecycle.request_schema import (
    ActionIn,
    FieldIn,
    FieldPatch,
    StatusIn,
    TransitionIn,
    WorkflowIn,
)
from apps.lifecycle.services.config import workflow_config
from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.services.event_rules import event_rules
from apps.lifecycle.services.idle import idle_timers
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.sla.models import Calendar
from apps.tickets.models import CommentVisibility, Ticket, TicketComment

pytestmark = pytest.mark.django_db


def _setup_workflow(manager_user):
    wf = workflow_config.create_workflow(
        WorkflowIn(
            name=f"F19 WF {uuid.uuid4().hex[:6]}", transition_policy=TransitionPolicy.STRICT
        ),
        actor=manager_user,
    )
    in_progress = workflow_config.add_status(
        wf, StatusIn(name="In progress", kind=StatusKind.ACTIVE)
    )
    waiting = workflow_config.add_status(
        wf, StatusIn(name="Waiting on requester", kind=StatusKind.ACTIVE)
    )
    waiting.pauses_sla = True
    waiting.save(update_fields=["pauses_sla"])
    resolved = workflow_config.add_status(wf, StatusIn(name="Resolved", kind=StatusKind.COMPLETED))
    # Bidirectional arrow: in_progress <-> waiting_on_requester (like seeded workflows!).
    workflow_config.add_transition(
        wf,
        TransitionIn(
            from_status_id=in_progress.id,
            to_status_id=waiting.id,
            name="Wait on requester",
            is_bidirectional=True,
        ),
    )
    t_resolve = workflow_config.add_transition(
        wf,
        TransitionIn(
            from_status_id=waiting.id,
            to_status_id=resolved.id,
            name="Resolve",
        ),
    )
    t_resolve_from_ip = workflow_config.add_transition(
        wf,
        TransitionIn(
            from_status_id=in_progress.id,
            to_status_id=resolved.id,
            name="Finish",
        ),
    )
    return wf, in_progress, waiting, resolved, t_resolve, t_resolve_from_ip


def _make_ticket_at(employee_user, status: WorkflowStatus, **extra) -> Ticket:
    ticket = Ticket.objects.create(
        public_id=f"TKT-F19-{uuid.uuid4().hex[:6]}",
        reporter=employee_user,
        subject_masked="VPN broken",
        body_masked="Cannot reach internal git",
        **extra,
    )
    lifecycle.system_move(ticket, PipelineStatus.AUTO_ROUTED)
    # Adopt directly into our test workflow status via a committed Transfer so idle timers see it.
    before = ticket.workflow_status
    ticket.enter_status(status)
    Transfer.objects.create(
        ticket=ticket,
        before_status=before,
        after_status=status,
        trigger=Trigger.SYSTEM.value,
        state="completed",
        committed_at=timezone.now(),
        finished_at=timezone.now(),
    )
    return ticket


def test_3_day_reminder_in_place_then_reply_resumes_bidirectional_edge(manager_user, employee_user):
    wf, in_progress, waiting, resolved, _, _ = _setup_workflow(manager_user)
    ticket = _make_ticket_at(employee_user, waiting)

    # Rule 1: 3-day idle reminder IN PLACE (no status change!) using {{event.business_minutes}}.
    remind_rule = event_rules.create(
        manager_user,
        wf.id,
        name="3-day reminder",
        event=NotificationEvent.TICKET_IDLE.value,
        status_id=waiting.id,
        conditions=[{"path": "data.business_minutes", "op": "eq", "value": 1440}],
        actions=[
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={
                    "visibility": "public",
                    "body": "Still waiting after {{event.business_minutes}} business mins on {{ticket.id}}.",
                },
            )
        ],
        order=0,
        is_active=True,
        reason="Remind requester at 3 business days",
    )

    # Rule 2: Requester reply resumes work across the REVERSE direction of a bidirectional arrow!
    resume_rule = event_rules.create(
        manager_user,
        wf.id,
        name="Reply resumes work",
        event=NotificationEvent.TICKET_REQUESTER_REPLIED.value,
        status_id=waiting.id,
        conditions=[],
        actions=[ActionIn(action=ActionCode.MOVE_STATUS, params={"status": in_progress.key})],
        order=1,
        is_active=True,
        reason="Resume on reply",
    )

    # 1) Fire ticket.idle (1440 mins) -> posts public reminder, stays in waiting_on_requester.
    ev_idle = Event(
        name=NotificationEvent.TICKET_IDLE,
        ticket=ticket,
        data={"business_minutes": 1440, "status": waiting.key, "occurrence": 1},
    )
    event_rules.handle_event(ev_idle)

    ticket.refresh_from_db()
    assert ticket.workflow_status_id == waiting.id
    comment = TicketComment.objects.filter(
        ticket=ticket, visibility=CommentVisibility.PUBLIC.value
    ).last()
    assert comment is not None
    assert f"Still waiting after 1440 business mins on {ticket.public_id}." == comment.body_masked
    r1 = WorkflowEventRuleRun.objects.get(event_rule=remind_rule, event_id=ev_idle.event_id)
    assert r1.outcome == EventRuleOutcome.SUCCEEDED.value

    # Re-dispatching the exact same event_id is idempotent (no duplicate comment).
    event_rules.handle_event(ev_idle)
    assert (
        TicketComment.objects.filter(
            ticket=ticket, visibility=CommentVisibility.PUBLIC.value
        ).count()
        == 1
    )

    # 2) Requester replies -> moves ticket from waiting -> in_progress with Trigger.EVENT.
    ev_reply = Event(name=NotificationEvent.TICKET_REQUESTER_REPLIED, ticket=ticket, data={})
    event_rules.handle_event(ev_reply)

    ticket.refresh_from_db()
    assert ticket.workflow_status_id == in_progress.id
    transfer = Transfer.objects.filter(ticket=ticket, trigger=Trigger.EVENT.value).last()
    assert transfer is not None
    assert transfer.after_status_id == in_progress.id
    r2 = WorkflowEventRuleRun.objects.get(event_rule=resume_rule, event_id=ev_reply.event_id)
    assert r2.outcome == EventRuleOutcome.SUCCEEDED.value


def test_sla_breach_workflow_wide_runs_priority_comment_and_webhook_headers(
    manager_user, employee_user, webhooks, settings
):
    settings.LIFECYCLE_WEBHOOK_ALLOWED_HOSTS = ["hooks.example.test"]
    wf, in_progress, _, _, _, _ = _setup_workflow(manager_user)
    ticket = _make_ticket_at(employee_user, in_progress, priority="P3")

    rule = event_rules.create(
        manager_user,
        wf.id,
        name="SLA breach escalate",
        event=NotificationEvent.SLA_BREACHED.value,
        status_id=None,  # workflow-wide: matches any non-triage status
        conditions=[],
        actions=[
            ActionIn(
                action=ActionCode.SET_PRIORITY,
                params={"priority": "P1", "reason": "SLA breached"},
            ),
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={"visibility": "internal", "body": "Escalated {{ticket.id}} to P1."},
            ),
            ActionIn(
                action=ActionCode.CALL_WEBHOOK,
                params={
                    "url": "https://hooks.example.test/sla",
                    "method": "POST",
                    "headers": json.dumps(
                        {"Authorization": "Bearer secret", "X-Ticket": "{{ticket.id}}"}
                    ),
                    "body": json.dumps({"ticket": "{{ticket.id}}", "kind": "{{event.kind}}"}),
                },
            ),
        ],
        order=0,
        is_active=True,
        reason="Escalate breaches in place",
    )

    ev = Event(name=NotificationEvent.SLA_BREACHED, ticket=ticket, data={"kind": "resolution"})
    event_rules.handle_event(ev)

    ticket.refresh_from_db()
    assert ticket.workflow_status_id == in_progress.id  # stayed in place!
    assert ticket.priority == "P1"
    assert TicketComment.objects.filter(
        ticket=ticket,
        visibility=CommentVisibility.INTERNAL.value,
        body_masked__contains=ticket.public_id,
    ).exists()
    assert len(webhooks.calls) == 1
    assert webhooks.calls[0]["headers"] == {
        "Authorization": "Bearer secret",
        "X-Ticket": ticket.public_id,
    }
    assert webhooks.calls[0]["body"] == {"ticket": ticket.public_id, "kind": "resolution"}
    run = WorkflowEventRuleRun.objects.get(event_rule=rule, event_id=ev.event_id)
    assert run.outcome == EventRuleOutcome.SUCCEEDED.value


def test_strict_workflow_refusal_posts_internal_note_and_does_not_retrigger(
    manager_user, employee_user
):
    wf, _, waiting, resolved, t_resolve, _ = _setup_workflow(manager_user)
    res_field = workflow_config.add_field(wf, FieldIn(name="Resolution", field_type=FieldType.TEXT))
    TransitionRule.objects.create(
        transition=t_resolve, field=res_field, rule=RuleCode.REQUIRED.value
    )
    ticket = _make_ticket_at(employee_user, waiting)

    rule = event_rules.create(
        manager_user,
        wf.id,
        name="Auto-close",
        event=NotificationEvent.TICKET_IDLE.value,
        status_id=waiting.id,
        conditions=[],
        actions=[ActionIn(action=ActionCode.MOVE_STATUS, params={"status": resolved.key})],
        order=0,
        is_active=True,
        reason="Auto-close on idle",
    )

    ev = Event(name=NotificationEvent.TICKET_IDLE, ticket=ticket, data={"business_minutes": 3360})
    event_rules.handle_event(ev)

    ticket.refresh_from_db()
    assert ticket.workflow_status_id == waiting.id
    run = WorkflowEventRuleRun.objects.get(event_rule=rule, event_id=ev.event_id)
    assert run.outcome == EventRuleOutcome.FAILED.value
    assert AuditLog.objects.filter(event="event_rule_failed", ticket_id=ticket.id).exists()
    note = TicketComment.objects.filter(
        ticket=ticket, visibility=CommentVisibility.INTERNAL.value
    ).last()
    assert note is not None
    assert "Auto-close" in note.body_masked


def test_looping_event_rules_are_not_blocked_by_fixed_depth_cap(
    manager_user, employee_user, settings
):
    """n8n philosophy: conditional loops run past lifecycle.max_chain_depth until their own exit condition."""
    wf, status_a, status_b, _, _, _ = _setup_workflow(manager_user)
    steps_field = workflow_config.add_field(wf, FieldIn(name="Steps", field_type=FieldType.NUMBER))
    ticket = _make_ticket_at(employee_user, status_a)
    TicketFieldValue.objects.create(ticket=ticket, field=steps_field, value=0)

    # Create two rules that bounce A <-> B on ticket.moved at depth already > max_chain_depth!
    high_depth = settings.THRESHOLDS.lifecycle.max_chain_depth + 3
    rule = event_rules.create(
        manager_user,
        wf.id,
        name="Loop step A -> B",
        event=NotificationEvent.TICKET_MOVED.value,
        status_id=status_a.id,
        conditions=[{"path": "field.Steps", "op": "lt", "value": 10}],
        actions=[ActionIn(action=ActionCode.MOVE_STATUS, params={"status": status_b.key})],
        order=0,
        is_active=True,
        reason="Test unbounded chain",
    )

    ev = Event(name=NotificationEvent.TICKET_MOVED, ticket=ticket, depth=high_depth, data={})
    event_rules.handle_event(ev)

    ticket.refresh_from_db()
    assert ticket.workflow_status_id == status_b.id
    run = WorkflowEventRuleRun.objects.get(event_rule=rule, event_id=ev.event_id)
    assert run.outcome == EventRuleOutcome.SUCCEEDED.value


def test_repeating_idle_timer_fires_every_interval(
    manager_user, employee_user, webhooks, monkeypatch
):
    Calendar.objects.update(is_default=False)

    wf, in_progress, _, _, _, _ = _setup_workflow(manager_user)
    ticket = _make_ticket_at(employee_user, in_progress)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=ZoneInfo("UTC"))
    Transfer.objects.filter(ticket=ticket).update(committed_at=t0)

    timer = idle_timers.create(
        manager_user,
        workflow_id=wf.id,
        status_key=in_progress.key,
        business_minutes=15,
        repeat=True,
        reason="Check every 15 mins",
    )

    published: list[Event] = []
    orig_publish = event_bus.publish

    def capture(ev: Event):
        if ev.name is NotificationEvent.TICKET_IDLE:
            published.append(ev)
        return orig_publish(ev)

    monkeypatch.setattr(event_bus, "publish", capture)
    # At +10 min: nothing yet.
    assert idle_timers.sweep(now=t0 + timedelta(minutes=10))["raised"] == 0
    # At +15 min: occurrence 1 fires.
    assert idle_timers.sweep(now=t0 + timedelta(minutes=15))["raised"] == 1
    # At +20 min: still waiting for occurrence 2.
    assert idle_timers.sweep(now=t0 + timedelta(minutes=20))["raised"] == 0
    # At +30 min: occurrence 2 fires!
    assert idle_timers.sweep(now=t0 + timedelta(minutes=30))["raised"] == 1

    assert [e.data["occurrence"] for e in published] == [1, 2]
    assert IdleNotice.objects.filter(timer=timer, ticket=ticket).count() == 2


def test_triage_and_non_ticket_event_refusals(manager_user, api_as):
    wf, _, waiting, _, _, _ = _setup_workflow(manager_user)
    new_status = wf.statuses.get(key=PipelineStatus.NEW.value)
    client = api_as(manager_user)

    r1 = client.post(
        f"/api/lifecycle/workflows/{wf.id}/event-rules",
        json.dumps(
            {
                "name": "Bad triage rule",
                "event": "ticket.received",
                "status_id": str(new_status.id),
                "conditions": [],
                "actions": [
                    {"action": "add_comment", "params": {"visibility": "internal", "body": "hi"}}
                ],
                "reason": "test",
            }
        ),
        content_type="application/json",
    )
    assert r1.status_code == 422
    assert r1.json()["code"] == "event_rule_triage_status"

    r2 = client.post(
        f"/api/lifecycle/workflows/{wf.id}/event-rules",
        json.dumps(
            {
                "name": "Bad event",
                "event": "incident.confirmed",
                "status_id": str(waiting.id),
                "conditions": [],
                "actions": [
                    {"action": "add_comment", "params": {"visibility": "internal", "body": "hi"}}
                ],
                "reason": "test",
            }
        ),
        content_type="application/json",
    )
    assert r2.status_code == 422
    assert r2.json()["code"] == "event_rule_event_has_no_ticket"


def test_event_rule_api_crud_and_triage_runtime_guard(manager_user, employee_user, api_as):
    wf, in_progress, waiting, _, _, _ = _setup_workflow(manager_user)
    new_status = wf.statuses.get(key=PipelineStatus.NEW.value)
    client = api_as(manager_user)

    r3 = client.post(
        f"/api/lifecycle/workflows/{wf.id}/event-rules",
        json.dumps(
            {
                "name": "Resume on reply",
                "event": "ticket.requester_replied",
                "status_id": str(waiting.id),
                "conditions": [],
                "actions": [{"action": "move_status", "params": {"status": in_progress.key}}],
                "reason": "initial",
            }
        ),
        content_type="application/json",
    )
    assert r3.status_code == 201
    rule_id = r3.json()["id"]
    assert r3.json()["status_key"] == waiting.key

    r4 = client.patch(
        f"/api/lifecycle/event-rules/{rule_id}",
        json.dumps({"status_id": None, "reason": "make workflow-wide"}),
        content_type="application/json",
    )
    assert r4.status_code == 200
    assert r4.json()["status_id"] is None

    r_detail = client.get(f"/api/lifecycle/workflows/{wf.id}")
    assert r_detail.status_code == 200
    assert len(r_detail.json()["event_rules"]) == 1

    r5 = client.delete(
        f"/api/lifecycle/event-rules/{rule_id}",
        json.dumps({"reason": "cleanup"}),
        content_type="application/json",
    )
    assert r5.status_code == 204

    triage_ticket = Ticket.objects.create(
        public_id=f"TKT-TR-{uuid.uuid4().hex[:6]}",
        reporter=employee_user,
        subject_masked="New ticket",
        body_masked="Still in triage",
    )
    triage_ticket.enter_status(new_status)
    wide = event_rules.create(
        manager_user,
        wf.id,
        name="Any status note",
        event=NotificationEvent.TICKET_RECEIVED.value,
        status_id=None,
        conditions=[],
        actions=[
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={"visibility": "internal", "body": "should not fire"},
            )
        ],
        order=0,
        is_active=True,
        reason="test triage guard",
    )
    ev = Event(name=NotificationEvent.TICKET_RECEIVED, ticket=triage_ticket, data={})
    event_rules.handle_event(ev)
    assert not WorkflowEventRuleRun.objects.filter(event_rule=wide).exists()


def test_event_rule_is_idempotent_per_event(manager_user, employee_user):
    wf, in_progress, _, _, _, _ = _setup_workflow(manager_user)
    ticket = _make_ticket_at(employee_user, in_progress)
    rule = event_rules.create(
        manager_user,
        wf.id,
        name="Note once",
        event=NotificationEvent.SLA_WARNING.value,
        status_id=in_progress.id,
        conditions=[],
        actions=[
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={"visibility": "internal", "body": "SLA warning seen"},
            )
        ],
        order=0,
        is_active=True,
        reason="idempotency test",
    )
    ev = Event(name=NotificationEvent.SLA_WARNING, ticket=ticket, data={"kind": "response"})
    event_rules.handle_event(ev)
    event_rules.handle_event(ev)
    assert WorkflowEventRuleRun.objects.filter(event_rule=rule, event_id=ev.event_id).count() == 1
    assert TicketComment.objects.filter(ticket=ticket, body_masked="SLA warning seen").count() == 1


def test_refusal_note_does_not_retrigger_internal_note_rule(manager_user, employee_user):
    wf, _, waiting, resolved, t_resolve, _ = _setup_workflow(manager_user)
    res_field = workflow_config.add_field(wf, FieldIn(name="Resolution", field_type=FieldType.TEXT))
    TransitionRule.objects.create(
        transition=t_resolve, field=res_field, rule=RuleCode.REQUIRED.value
    )
    ticket = _make_ticket_at(employee_user, waiting)

    # Rule 1 fails and writes a system refusal internal note.
    event_rules.create(
        manager_user,
        wf.id,
        name="Blocked close",
        event=NotificationEvent.TICKET_IDLE.value,
        status_id=waiting.id,
        conditions=[],
        actions=[ActionIn(action=ActionCode.MOVE_STATUS, params={"status": resolved.key})],
        order=0,
        is_active=True,
        reason="trigger refusal",
    )
    # Rule 2 listens to internal notes; must NOT run on system refusal notes.
    note_listener = event_rules.create(
        manager_user,
        wf.id,
        name="Internal note listener",
        event=NotificationEvent.TICKET_INTERNAL_NOTE.value,
        status_id=None,
        conditions=[],
        actions=[
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={"visibility": "internal", "body": "re-triggered!"},
            )
        ],
        order=1,
        is_active=True,
        reason="loop guard test",
    )
    # Rule 3 listens to public comments; AddComment(public) must NOT re-trigger it.
    pub_listener = event_rules.create(
        manager_user,
        wf.id,
        name="Public comment listener",
        event=NotificationEvent.TICKET_PUBLIC_COMMENT.value,
        status_id=None,
        conditions=[],
        actions=[
            ActionIn(
                action=ActionCode.SET_PRIORITY,
                params={"priority": "P1", "reason": "should not run"},
            )
        ],
        order=2,
        is_active=True,
        reason="public comment guard",
    )
    event_rules.create(
        manager_user,
        wf.id,
        name="Auto public reminder",
        event=NotificationEvent.SLA_WARNING.value,
        status_id=waiting.id,
        conditions=[],
        actions=[
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={"visibility": "public", "body": "Automated public reminder"},
            )
        ],
        order=3,
        is_active=True,
        reason="public comment emitter",
    )

    # Trigger refusal note via event_bus so after-commit dispatch runs too.
    event_rules.handle_event(Event(name=NotificationEvent.TICKET_IDLE, ticket=ticket, data={}))
    assert not WorkflowEventRuleRun.objects.filter(event_rule=note_listener).exists()

    # Trigger public AddComment; public comment listener must not fire.
    event_rules.handle_event(Event(name=NotificationEvent.SLA_WARNING, ticket=ticket, data={}))
    assert not WorkflowEventRuleRun.objects.filter(event_rule=pub_listener).exists()


def test_stale_rule_skipped_after_earlier_rule_moves_ticket(manager_user, employee_user):
    wf, in_progress, waiting, _, _, _ = _setup_workflow(manager_user)
    ticket = _make_ticket_at(employee_user, waiting)

    r1 = event_rules.create(
        manager_user,
        wf.id,
        name="Move to in progress",
        event=NotificationEvent.TICKET_REQUESTER_REPLIED.value,
        status_id=waiting.id,
        conditions=[],
        actions=[ActionIn(action=ActionCode.MOVE_STATUS, params={"status": in_progress.key})],
        order=0,
        is_active=True,
        reason="first rule moves",
    )
    r2 = event_rules.create(
        manager_user,
        wf.id,
        name="Second waiting rule",
        event=NotificationEvent.TICKET_REQUESTER_REPLIED.value,
        status_id=waiting.id,
        conditions=[],
        actions=[
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={"visibility": "internal", "body": "should be stale"},
            )
        ],
        order=1,
        is_active=True,
        reason="second rule pinned to waiting",
    )

    ev = Event(name=NotificationEvent.TICKET_REQUESTER_REPLIED, ticket=ticket, data={})
    event_rules.handle_event(ev)

    assert (
        WorkflowEventRuleRun.objects.get(event_rule=r1, event_id=ev.event_id).outcome
        == EventRuleOutcome.SUCCEEDED.value
    )
    assert (
        WorkflowEventRuleRun.objects.get(event_rule=r2, event_id=ev.event_id).outcome
        == EventRuleOutcome.STALE.value
    )
    assert not TicketComment.objects.filter(ticket=ticket, body_masked="should be stale").exists()


def test_webhook_headers_redacted_for_read_only_caller_and_resolved_params(
    manager_user, technician_user, employee_user, api_as, webhooks, settings
):
    settings.LIFECYCLE_WEBHOOK_ALLOWED_HOSTS = ["hooks.example.test"]
    wf, in_progress, _, _, _, _ = _setup_workflow(manager_user)
    ticket = _make_ticket_at(employee_user, in_progress)

    # Invalid headers JSON is refused at creation.
    with pytest.raises(EventRuleError) as bad_exc:
        event_rules.create(
            manager_user,
            wf.id,
            name="Bad headers",
            event=NotificationEvent.SLA_WARNING.value,
            status_id=in_progress.id,
            conditions=[],
            actions=[
                ActionIn(
                    action=ActionCode.CALL_WEBHOOK,
                    params={
                        "url": "https://hooks.example.test/hook",
                        "method": "POST",
                        "headers": "not-json",
                    },
                )
            ],
            order=0,
            is_active=True,
            reason="invalid headers",
        )
    assert bad_exc.value.status == 422

    # Valid rule with secret header.
    rule = event_rules.create(
        manager_user,
        wf.id,
        name="Secret webhook",
        event=NotificationEvent.SLA_WARNING.value,
        status_id=in_progress.id,
        conditions=[],
        actions=[
            ActionIn(
                action=ActionCode.CALL_WEBHOOK,
                params={
                    "url": "https://hooks.example.test/hook",
                    "method": "POST",
                    "headers": json.dumps({"Authorization": "Bearer top-secret-token"}),
                    "body": json.dumps({"ticket": "{{ticket.id}}"}),
                },
            )
        ],
        order=0,
        is_active=True,
        reason="secret header test",
    )

    # Run it: ActionRun.resolved_params must NOT persist the raw secret token.
    ev = Event(name=NotificationEvent.SLA_WARNING, ticket=ticket, data={})
    event_rules.handle_event(ev)
    rule_run = WorkflowEventRuleRun.objects.get(event_rule=rule, event_id=ev.event_id)
    action_run = ActionRun.objects.get(event_rule_run=rule_run)
    assert action_run.resolved_params is not None
    assert "top-secret-token" not in json.dumps(action_run.resolved_params)
    assert json.loads(action_run.resolved_params["headers"]) == {"Authorization": "***"}

    # Technician (WORKFLOWS_READ only, no WORKFLOWS_MANAGE) gets redacted headers on both routes.
    tech_client = api_as(technician_user)
    r_wf = tech_client.get(f"/api/lifecycle/workflows/{wf.id}")
    assert r_wf.status_code == 200
    assert "top-secret-token" not in r_wf.content.decode()
    r_rules = tech_client.get(f"/api/lifecycle/workflows/{wf.id}/event-rules")
    assert r_rules.status_code == 200
    assert "top-secret-token" not in r_rules.content.decode()
    assert "***" in r_rules.content.decode()

    # Manager (WORKFLOWS_MANAGE) still receives the real header for editing.
    mgr_client = api_as(manager_user)
    r_mgr = mgr_client.get(f"/api/lifecycle/workflows/{wf.id}/event-rules")
    assert r_mgr.status_code == 200
    assert "top-secret-token" in r_mgr.content.decode()


def test_on_transfer_failed_and_resume_awaiting_event_rule_run(manager_user, employee_user):
    wf, in_progress, waiting, resolved, t_resolve, _ = _setup_workflow(manager_user)
    ticket = _make_ticket_at(employee_user, waiting)

    # 1) Async BEFORE action failure on a Trigger.EVENT transfer marks the event rule FAILED.
    rule = event_rules.create(
        manager_user,
        wf.id,
        name="Async move rule",
        event=NotificationEvent.TICKET_IDLE.value,
        status_id=waiting.id,
        conditions=[],
        actions=[ActionIn(action=ActionCode.MOVE_STATUS, params={"status": resolved.key})],
        order=0,
        is_active=True,
        reason="async move",
    )
    rule_run = WorkflowEventRuleRun.objects.create(
        event_rule=rule,
        event_id=uuid.uuid4(),
        ticket=ticket,
        outcome=EventRuleOutcome.SUCCEEDED.value,
    )
    transfer = Transfer.objects.create(
        ticket=ticket,
        before_status=waiting,
        after_status=resolved,
        transition=t_resolve,
        trigger=Trigger.EVENT.value,
        state="failed",
        failure_code=FailureCode.RULE_VIOLATION.value,
        failure_reason="Missing required field",
    )
    move_action = WorkflowAction.objects.get(event_rule=rule)
    ActionRun.objects.create(
        event_rule_run=rule_run,
        ticket=ticket,
        source_action=move_action,
        action=move_action.action,
        phase=Phase.EVENT.value,
        seq=0,
        state=RunState.SUCCEEDED.value,
        output={"transfer": str(transfer.id)},
        idempotency_key=f"test-move-{uuid.uuid4()}",
    )
    event_rules.on_transfer_failed(transfer, ticket, "Missing required field")
    rule_run.refresh_from_db()
    assert rule_run.outcome == EventRuleOutcome.FAILED.value
    assert TicketComment.objects.filter(
        ticket=ticket,
        visibility=CommentVisibility.INTERNAL.value,
        body_masked__contains="Async move rule",
    ).exists()

    # 2) Lifecycle.resume on an AWAITING event-rule ActionRun marks sibling QUEUED runs SKIPPED on failure.
    rule2 = event_rules.create(
        manager_user,
        wf.id,
        name="Two-step awaiting rule",
        event=NotificationEvent.SLA_WARNING.value,
        status_id=waiting.id,
        conditions=[],
        actions=[
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={"visibility": "internal", "body": "step 1"},
            ),
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={"visibility": "internal", "body": "step 2"},
            ),
        ],
        order=1,
        is_active=True,
        reason="resume test",
    )
    actions = list(WorkflowAction.objects.filter(event_rule=rule2).order_by("sort_order"))
    rr2 = WorkflowEventRuleRun.objects.create(
        event_rule=rule2,
        event_id=uuid.uuid4(),
        ticket=ticket,
        outcome=EventRuleOutcome.QUEUED.value,
    )
    first_run = ActionRun.objects.create(
        event_rule_run=rr2,
        ticket=ticket,
        source_action=actions[0],
        action=actions[0].action,
        phase=Phase.EVENT.value,
        seq=0,
        state=RunState.RUNNING.value,
        idempotency_key=f"test-step1-{uuid.uuid4()}",
    )
    second_run = ActionRun.objects.create(
        event_rule_run=rr2,
        ticket=ticket,
        source_action=actions[1],
        action=actions[1].action,
        phase=Phase.EVENT.value,
        seq=1,
        state=RunState.QUEUED.value,
        idempotency_key=f"test-step2-{uuid.uuid4()}",
    )
    first_run.state = RunState.FAILED.value
    first_run.error_code = FailureCode.ACTION_FAILED.value
    first_run.error = "Remote rejected"
    first_run.save(update_fields=["state", "error_code", "error"])
    lifecycle.resume(first_run)
    second_run.refresh_from_db()
    rr2.refresh_from_db()
    assert second_run.state == RunState.SKIPPED.value
    assert rr2.outcome == EventRuleOutcome.FAILED.value


def test_idle_timers_api_crud_refusals_catchup_and_concurrent_notice(
    manager_user, employee_user, api_as, monkeypatch
):
    Calendar.objects.update(is_default=False)
    wf, in_progress, _, _, _, _ = _setup_workflow(manager_user)
    client = api_as(manager_user)

    # Unknown status refused (422)
    r_bad = client.post(
        f"/api/lifecycle/workflows/{wf.id}/idle-timers",
        json.dumps({"status_key": "nope", "business_minutes": 30, "reason": "test"}),
        content_type="application/json",
    )
    assert r_bad.status_code == 422
    assert r_bad.json()["code"] == "idle_timer_status_unknown"

    # Empty reason refused (422)
    r_reason = client.post(
        f"/api/lifecycle/workflows/{wf.id}/idle-timers",
        json.dumps({"status_key": in_progress.key, "business_minutes": 30, "reason": "   "}),
        content_type="application/json",
    )
    assert r_reason.status_code == 422
    assert r_reason.json()["code"] == "reason_required"

    # Create timer (201)
    r_ok = client.post(
        f"/api/lifecycle/workflows/{wf.id}/idle-timers",
        json.dumps(
            {
                "status_key": in_progress.key,
                "business_minutes": 15,
                "repeat": True,
                "reason": "repeat every 15m",
            }
        ),
        content_type="application/json",
    )
    assert r_ok.status_code == 201
    timer_id = r_ok.json()["id"]

    # Duplicate refused (409)
    r_dup = client.post(
        f"/api/lifecycle/workflows/{wf.id}/idle-timers",
        json.dumps(
            {
                "status_key": in_progress.key,
                "business_minutes": 15,
                "repeat": False,
                "reason": "dup",
            }
        ),
        content_type="application/json",
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["code"] == "idle_timer_exists"

    # Patch & delete
    r_patch = client.patch(
        f"/api/lifecycle/idle-timers/{timer_id}",
        json.dumps({"is_active": False, "repeat": True, "reason": "pause"}),
        content_type="application/json",
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["is_active"] is False

    # Re-enable and verify catch-up jumps straight to due_occ (not 1, 2, 3, 4 on backlog)
    client.patch(
        f"/api/lifecycle/idle-timers/{timer_id}",
        json.dumps({"is_active": True, "reason": "resume"}),
        content_type="application/json",
    )
    ticket = _make_ticket_at(employee_user, in_progress)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=ZoneInfo("UTC"))
    Transfer.objects.filter(ticket=ticket).update(committed_at=t0)
    published: list[Event] = []
    orig_publish = event_bus.publish

    def capture(ev: Event):
        published.append(ev)
        return orig_publish(ev)

    monkeypatch.setattr(event_bus, "publish", capture)
    # 60 minutes elapsed on a 15-minute repeating timer -> single catch-up occurrence 4.
    assert idle_timers.sweep(now=t0 + timedelta(minutes=60))["raised"] == 1
    idle_evs = [e for e in published if e.name is NotificationEvent.TICKET_IDLE]
    assert [e.data["occurrence"] for e in idle_evs] == [4]

    # Concurrent worker hitting unique constraint returns False cleanly without failing the sweep.
    def conflict(*_args, **_kwargs):
        raise IntegrityError("duplicate idle notice")

    monkeypatch.setattr(IdleNotice.objects, "create", conflict)
    result = idle_timers.sweep(now=t0 + timedelta(minutes=75))
    assert result == {"raised": 0, "failed": 0}
    monkeypatch.undo()

    # Deleting the timer removes it cleanly.
    r_del = client.delete(
        f"/api/lifecycle/idle-timers/{timer_id}",
        json.dumps({"reason": "remove"}),
        content_type="application/json",
    )
    assert r_del.status_code == 204


def test_config_delete_status_and_field_guarded_by_event_rules_and_timers(manager_user):
    wf, in_progress, waiting, _, _, _ = _setup_workflow(manager_user)
    custom_field = workflow_config.add_field(
        wf, FieldIn(name="EscalationLevel", field_type=FieldType.NUMBER)
    )
    rule = event_rules.create(
        manager_user,
        wf.id,
        name="Uses status and field",
        event=NotificationEvent.SLA_WARNING.value,
        status_id=waiting.id,
        conditions=[{"path": "field.EscalationLevel", "op": "gte", "value": 2}],
        actions=[
            ActionIn(
                action=ActionCode.ADD_COMMENT,
                params={"visibility": "internal", "body": "guarded"},
            )
        ],
        order=0,
        is_active=True,
        reason="guard test",
    )

    with pytest.raises(LifecycleError) as s_exc:
        workflow_config.delete_status(waiting, migrate_to=None, actor=manager_user)
    assert s_exc.value.code is FailureCode.STATUS_IN_USE

    with pytest.raises(LifecycleError) as f_del_exc:
        workflow_config.delete_field(custom_field)
    assert f_del_exc.value.code is FailureCode.FIELD_IN_USE

    with pytest.raises(LifecycleError) as f_ren_exc:
        workflow_config.update_field(custom_field, FieldPatch(name="RenamedLevel"))
    assert f_ren_exc.value.code is FailureCode.FIELD_IN_USE

    # Once rule is removed, an idle timer still guards status deletion.
    event_rules.delete(manager_user, rule.id, reason="cleanup")
    idle_timers.create(
        manager_user,
        workflow_id=wf.id,
        status_key=in_progress.key,
        business_minutes=30,
        reason="guard status via timer",
    )
    with pytest.raises(LifecycleError) as t_exc:
        workflow_config.delete_status(in_progress, migrate_to=None, actor=manager_user)
    assert t_exc.value.code is FailureCode.STATUS_IN_USE


def test_accounts_roles_endpoint_succeeds_after_automation_role_removal(manager_user, api_as):
    client = api_as(manager_user)
    r = client.get("/api/access/roles")
    assert r.status_code == 200
    urns = {row["urn"] for row in r.json()}
    assert "urn:smart-ticket:role:system:automation" not in urns
