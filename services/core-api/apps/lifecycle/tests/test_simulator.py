"""Tests for the stateless dry-run workflow simulator and its HTTP endpoint."""

from __future__ import annotations

import json

import pytest

from apps.categories.models import Category
from apps.lifecycle.domain.rules import EventCode, FieldType, RuleCode
from apps.lifecycle.domain.vocabulary import ActionCode, Phase, Position, StatusKind, TransitionPolicy
from apps.lifecycle.models import ActionRun, TicketFieldValue, Transfer, Workflow, WorkflowEventRuleRun
from apps.lifecycle.request_schema import (
    ActionIn,
    FieldEventIn,
    FieldIn,
    RuleIn,
    StatusIn,
    TransitionIn,
    TransitionPatch,
    WorkflowIn,
)
from apps.lifecycle.services.config import workflow_config
from apps.lifecycle.services.event_rules import event_rules
from apps.lifecycle.services.idle import idle_timers
from apps.lifecycle.services.triggers import workflow_triggers
from apps.lifecycle.tests.conftest import actions, status_of
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.tickets.models import Ticket

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_seeded_triggers")]

BASE = "/api/lifecycle"


def _sim(client, workflow: Workflow, body: dict):
    return client.post(
        f"{BASE}/workflows/{workflow.id}/simulate",
        json.dumps(body),
        content_type="application/json",
    )


def test_employee_cannot_simulate_and_technician_can(api_as, employee_user, technician_user, strict):
    assert _sim(api_as(employee_user), strict.workflow, {"command": "init"}).status_code == 403
    resp = _sim(api_as(technician_user), strict.workflow, {"command": "init"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["state"]["status_key"] == "auto_routed" or body["state"]["status_id"] is not None
    assert len(body["trace"]) >= 2


def test_init_evaluates_trigger_matching_and_other_workflow_capture(
    api_as, manager_user, no_seeded_triggers
):
    Category.objects.get_or_create(slug="network", defaults={"name": "Network", "is_active": True})
    primary = workflow_config.create_workflow(
        WorkflowIn(name="Primary", transition_policy=TransitionPolicy.OPEN), actor=manager_user
    )
    other = workflow_config.create_workflow(
        WorkflowIn(name="Other", transition_policy=TransitionPolicy.OPEN), actor=manager_user
    )
    t_primary = workflow_triggers.create(
        manager_user, primary, {"category": "network", "reason": "Match network"}
    )
    workflow_triggers.create(
        manager_user,
        other,
        {"category": "network", "priority": "P1", "reason": "Capture P1 network"},
    )

    client = api_as(manager_user)

    # P3 matches primary workflow's trigger
    r1 = _sim(
        client,
        primary,
        {
            "command": "init",
            "state": {"category": "network", "branch": "hitl", "priority": "P3"},
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["trigger_match"]["matched_this_workflow"] is True
    assert d1["trigger_match"]["matched_trigger_id"] == str(t_primary.id)
    assert d1["state"]["status_key"] == "pending_review"
    assert d1["state"]["sla_state"] == "running"

    # P1 gets captured by `other` workflow instead
    r2 = _sim(
        client,
        primary,
        {
            "command": "init",
            "state": {"category": "network", "branch": "hitl", "priority": "P1"},
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["trigger_match"]["matched_this_workflow"] is False
    assert d2["trigger_match"]["selected_workflow_id"] == str(other.id)
    assert any(t["kind"] == "entry" and t["status"] == "warn" for t in d2["trace"])


def test_blocked_transition_unlocked_by_set_fields_and_sla_pauses(
    api_as, manager_user, strict
):
    field = workflow_config.add_field(
        strict.workflow, FieldIn(name="Root cause", field_type=FieldType.TEXT)
    )
    t_review_working = strict.workflow.transitions.get(
        from_status=strict.review, to_status=strict.working
    )
    workflow_config.update_transition(
        t_review_working,
        TransitionPatch(rules=[RuleIn(field_id=field.id, rule=RuleCode.REQUIRED)]),
    )
    strict.hold.pauses_sla = True
    strict.hold.save(update_fields=["pauses_sla"])

    client = api_as(manager_user)
    init_res = _sim(
        client, strict.workflow, {"command": "init", "state": {"branch": "hitl"}}
    ).json()
    state = init_res["state"]
    move_to_working = next(m for m in init_res["moves"] if m["status_id"] == str(strict.working.id))
    assert move_to_working["allowed"] is False
    assert move_to_working["rules"][0]["passed"] is False

    # Attempt blocked move -> fails cleanly without changing status
    blocked_res = _sim(
        client,
        strict.workflow,
        {"command": "move", "state": state, "target_status_id": str(strict.working.id)},
    ).json()
    assert blocked_res["state"]["status_id"] == str(strict.review.id)
    assert any(t["kind"] == "rule_check" and t["status"] == "fail" for t in blocked_res["trace"])
    assert any(t["kind"] == "error" for t in blocked_res["trace"])

    # Set the required field -> move now succeeds
    field_res = _sim(
        client,
        strict.workflow,
        {"command": "set_fields", "state": state, "field_updates": {"Root cause": "DNS outage"}},
    ).json()
    state = field_res["state"]
    assert state["fields"]["Root cause"] == "DNS outage"
    assert any(t["kind"] == "field_update" and t["status"] == "pass" for t in field_res["trace"])

    moved_res = _sim(
        client,
        strict.workflow,
        {"command": "move", "state": state, "target_status_id": str(strict.working.id)},
    ).json()
    assert moved_res["state"]["status_id"] == str(strict.working.id)
    assert str(t_review_working.id) in moved_res["state"]["traversed_transition_ids"]

    # Move into hold (pauses_sla=True) -> SLA pauses
    hold_res = _sim(
        client,
        strict.workflow,
        {
            "command": "move",
            "state": moved_res["state"],
            "target_status_id": str(strict.hold.id),
        },
    ).json()
    assert hold_res["state"]["sla_state"] == "paused"
    assert any(
        t["kind"] == "sla_change" and t["data"].get("to") == "paused"
        for t in hold_res["trace"]
    )

    # Zero DB writes
    assert Ticket.objects.count() == 0
    assert Transfer.objects.count() == 0
    assert ActionRun.objects.count() == 0
    assert TicketFieldValue.objects.count() == 0


def test_field_event_fires_action_in_memory(api_as, manager_user, strict):
    workflow_config.add_field(
        strict.workflow,
        FieldIn(
            name="Severity",
            field_type=FieldType.SELECT,
            options=["low", "critical"],
            events=[
                FieldEventIn(
                    event=EventCode.ON_EQUALS,
                    params={"value": "critical"},
                    actions=actions(
                        {"action": ActionCode.SET_PRIORITY.value, "params": {"priority": "P1"}}
                    ),
                )
            ],
        ),
    )
    client = api_as(manager_user)
    init_state = _sim(
        client, strict.workflow, {"command": "init", "state": {"branch": "hitl"}}
    ).json()["state"]

    res = _sim(
        client,
        strict.workflow,
        {
            "command": "set_fields",
            "state": init_state,
            "field_updates": {"Severity": "critical"},
        },
    ).json()
    assert res["state"]["priority"] == "P1"
    assert any(t["kind"] == "field_event" and t["status"] == "pass" for t in res["trace"])


def test_idle_timer_and_event_rule_condition_breakdown_and_chaining(
    api_as, manager_user, strict
):
    timer = idle_timers.create(
        manager_user,
        workflow_id=strict.workflow.id,
        status_key=strict.working.key,
        business_minutes=60,
        repeat=False,
        reason="Escalate idle",
    )
    # Matching rule: P1 -> move_status to hold
    event_rules.create(
        manager_user,
        strict.workflow.id,
        name="Auto-hold P1 on idle",
        event=NotificationEvent.TICKET_IDLE.value,
        status_id=strict.working.id,
        conditions=[{"path": "ticket.priority", "op": "eq", "value": "P1"}],
        actions=actions({"action": ActionCode.MOVE_STATUS.value, "params": {"status": "hold"}}),
        order=1,
        is_active=True,
        reason="Test matching rule",
    )
    # Non-matching rule: P4 -> send email
    event_rules.create(
        manager_user,
        strict.workflow.id,
        name="Ignore P4",
        event=NotificationEvent.TICKET_IDLE.value,
        status_id=strict.working.id,
        conditions=[{"path": "ticket.priority", "op": "eq", "value": "P4"}],
        actions=actions(
            {
                "action": ActionCode.SEND_EMAIL.value,
                "params": {"to": "ops@example.com", "subject": "Idle", "body": "Idle"},
            }
        ),
        order=2,
        is_active=True,
        reason="Test non-matching rule",
    )

    client = api_as(manager_user)
    state = _sim(
        client,
        strict.workflow,
        {"command": "init", "state": {"branch": "hitl", "priority": "P1"}},
    ).json()["state"]
    moved = _sim(
        client,
        strict.workflow,
        {"command": "move", "state": state, "target_status_id": str(strict.working.id)},
    ).json()
    assert len(moved["armed_timers"]) == 1
    assert moved["armed_timers"][0]["id"] == str(timer.id)

    idle_res = _sim(
        client,
        strict.workflow,
        {"command": "fire_idle_timer", "state": moved["state"], "timer_id": str(timer.id)},
    ).json()
    # Ticket auto-moved from working -> hold
    assert idle_res["state"]["status_id"] == str(strict.hold.id)
    rule_traces = [t for t in idle_res["trace"] if t["kind"] == "event_rule"]
    assert len(rule_traces) == 2
    matched_trace = next(t for t in rule_traces if t["data"]["rule_name"] == "Auto-hold P1 on idle")
    missed_trace = next(t for t in rule_traces if t["data"]["rule_name"] == "Ignore P4")
    assert matched_trace["status"] == "pass"
    assert matched_trace["data"]["clauses"][0]["actual"] == "P1"
    assert missed_trace["status"] == "fail"
    assert WorkflowEventRuleRun.objects.count() == 0


def test_webhook_redacts_headers_and_before_abort_stops_move(
    api_as, manager_user, strict, settings
):
    settings.LIFECYCLE_WEBHOOK_ALLOWED_HOSTS = ["hooks.example.com"]
    t_rw = strict.workflow.transitions.get(from_status=strict.review, to_status=strict.working)
    workflow_config.update_transition(
        t_rw,
        TransitionPatch(
            actions=actions(
                {
                    "action": ActionCode.CALL_WEBHOOK.value,
                    "position": Position.BEFORE.value,
                    "params": {
                        "url": "https://hooks.example.com/check",
                        "method": "POST",
                        "body": '{"id":"{{ticket.id}}"}',
                        "headers": '{"Authorization":"Bearer super-secret-token"}',
                    },
                }
            )
        ),
    )

    client = api_as(manager_user)
    init_state = _sim(
        client, strict.workflow, {"command": "init", "state": {"branch": "hitl"}}
    ).json()["state"]

    aborted = _sim(
        client,
        strict.workflow,
        {
            "command": "move",
            "state": init_state,
            "target_status_id": str(strict.working.id),
            "simulate_before_abort": True,
        },
    ).json()
    assert aborted["state"]["status_id"] == str(strict.review.id)
    webhook_trace = next(
        t for t in aborted["trace"] if t["kind"] == "action" and t["data"].get("action") == "call_webhook"
    )
    assert "super-secret-token" not in json.dumps(webhook_trace)
    assert "***" in webhook_trace["data"]["params"]["headers"]
    assert any(t["kind"] == "error" for t in aborted["trace"])


def test_circular_event_chain_stops_at_max_depth(api_as, manager_user, strict):
    # Circular automation: entering working -> move_status hold; entering hold -> move_status working
    event_rules.create(
        manager_user,
        strict.workflow.id,
        name="Ping",
        event=NotificationEvent.TICKET_MOVED.value,
        status_id=strict.working.id,
        conditions=[],
        actions=actions({"action": ActionCode.MOVE_STATUS.value, "params": {"status": "hold"}}),
        order=1,
        is_active=True,
        reason="Loop test",
    )
    event_rules.create(
        manager_user,
        strict.workflow.id,
        name="Pong",
        event=NotificationEvent.TICKET_MOVED.value,
        status_id=strict.hold.id,
        conditions=[],
        actions=actions({"action": ActionCode.MOVE_STATUS.value, "params": {"status": "working"}}),
        order=1,
        is_active=True,
        reason="Loop test",
    )

    client = api_as(manager_user)
    init_state = _sim(
        client, strict.workflow, {"command": "init", "state": {"branch": "hitl"}}
    ).json()["state"]
    res = _sim(
        client,
        strict.workflow,
        {"command": "move", "state": init_state, "target_status_id": str(strict.working.id)},
    ).json()
    assert any(t["kind"] == "warning" and "depth" in t["title"].lower() for t in res["trace"])
