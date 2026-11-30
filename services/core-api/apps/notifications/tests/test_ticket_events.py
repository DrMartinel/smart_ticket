"""The events a subscriber gets about tickets and the v1 webhook payload (F18 step 1, ADR-0062)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from django.db import connection

from apps.audit.models import AuditLog
from apps.lifecycle.domain.rules import FieldType
from apps.lifecycle.domain.vocabulary import PipelineStatus
from apps.lifecycle.request_schema import FieldIn
from apps.lifecycle.models import Transfer, Workflow
from apps.lifecycle.services.config import workflow_config
from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.services.fields import field_values
from apps.notifications.domain.vocabulary import CATALOG, NotificationEvent, NotificationRefusal
from apps.notifications.models import MatrixRule, Message, WebhookSubscription
from apps.notifications.services import payload as payload_module
from apps.notifications.services.configuration import NotificationError, config
from apps.notifications.services.dispatcher import PermanentSendError, dispatcher
from apps.notifications.services.notifier import Notifier
from apps.notifications.services.ticket_events import TicketEvents, ticket_events
from apps.notifications.tests.conftest import assign_to
from apps.review.models import ReviewItem
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.services.rollout import rollout
from apps.rollout.testing import flags_off
from apps.sla.models import Priority
from apps.sla.services.clocks import sla_clocks
from apps.teams.domain.vocabulary import AssignmentTrigger
from apps.teams.services.assignment import assignment
from apps.tickets.domain.router import Branch, ReasonCode
from apps.tickets.models import (
    CommentAuthorKind,
    CommentVisibility,
    RoutingDecision,
    Ticket,
    TicketComment,
)
from apps.tickets.services.comments import comments

pytestmark = pytest.mark.django_db

OLD_TICKET_KEYS = {"id", "subject", "status", "category", "priority", "assigned_team", "assignee"}
SUBSCRIBERS_ONLY = [e for e, spec in CATALOG.items() if spec.subscribers_only]


def subscribe(people, *events: NotificationEvent) -> None:
    config.subscribe(
        people["tu"],
        {
            "name": "n8n",
            "url": "http://localhost:5678/hook",
            "events": [e.value for e in events],
            "secret": "a-long-enough-secret",
        },
    )


def bodies(event: NotificationEvent) -> list[dict[str, Any]]:
    rows = Message.objects.filter(event=event.value, channel="webhook").order_by("created_at")
    return [json.loads(m.body) for m in rows]


def started(ticket: Ticket) -> Ticket:
    lifecycle.start(ticket)
    return ticket


def decide(ticket: Ticket, branch: Branch) -> RoutingDecision:
    return RoutingDecision.objects.create(
        ticket=ticket,
        branch=branch.value,
        reason_code=ReasonCode.ALL_CHECKS_PASSED.value,
        reason_detail="",
        thresholds_used={},
        rollout_snapshot=rollout.snapshot(),
    )


def reach(ticket: Ticket, status: PipelineStatus, branch: Branch) -> None:
    """Decides `branch`, moves the ticket to `status` and into the workflow its triggers choose,
    as the pipeline carries a decision out."""
    decide(ticket, branch)
    lifecycle.system_move(ticket, status)
    lifecycle.enter_handoff_workflow(ticket, ticket.category, actor=None)


def keys_of(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_of(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys_of(v)}
    return set()


@pytest.fixture
def ner_finds_nothing(serve_ai_engine):
    """An ai-engine whose PII detection answers and finds nothing."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/pii/detect":
            return httpx.Response(200, json={"spans": []})
        raise httpx.ConnectError(f"not served: {request.url.path}")

    serve_ai_engine(handle)


# ── failure paths ──


def test_a_payload_failure_fails_only_the_webhook_message(people, ticket, monkeypatch):
    def fail(*a, **kw):
        raise RuntimeError("boom")

    subscribe(people, NotificationEvent.TICKET_MOVED)
    monkeypatch.setattr(payload_module.WebhookPayload, "body", fail)

    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)

    ticket.refresh_from_db()
    assert ticket.status == PipelineStatus.PENDING_REVIEW.value
    sent = Message.objects.filter(event="ticket.moved").latest("created_at")
    assert (sent.state, sent.body) == ("failed", "")
    assert sent.last_error.startswith("payload_error")


def test_a_payload_failure_keeps_the_event_s_person_messages(people, ticket, monkeypatch):
    def fail(*a, **kw):
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1/0")

    subscribe(people, NotificationEvent.TICKET_ASSIGNED)
    monkeypatch.setattr(payload_module.WebhookPayload, "body", fail)

    assign_to(ticket, people["ha"], people["huy"])

    rows = Message.objects.filter(event="ticket.assigned")
    assert rows.filter(user=people["ha"], channel="in_app").exists()
    assert rows.get(channel="webhook").state == "failed"


def test_a_webhook_message_with_no_body_is_never_sent(people, ticket, monkeypatch):
    def fail(*a, **kw):
        raise RuntimeError("boom")

    subscribe(people, NotificationEvent.TICKET_MOVED)
    monkeypatch.setattr(payload_module.WebhookPayload, "body", fail)
    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)
    sent = Message.objects.filter(event="ticket.moved").latest("created_at")

    with pytest.raises(PermanentSendError):
        dispatcher.send_webhook(sent)


def test_a_subscribers_only_event_with_no_subscription_does_no_work(ticket, monkeypatch):
    def fail(*a, **kw):
        raise RuntimeError("variables were built")

    monkeypatch.setattr(Notifier, "variables", fail)

    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)

    assert not Message.objects.filter(event="ticket.moved").exists()
    assert not AuditLog.objects.filter(
        event="notification_emit_failed", payload__event="ticket.moved"
    ).exists()


def test_a_matrix_cell_on_a_subscribers_only_event_is_refused(people):
    with pytest.raises(NotificationError) as refused:
        config.save_matrix(
            people["huy"],
            [
                {
                    "event": "ticket.blocked",
                    "recipient_kind": "team_members",
                    "channel": "email",
                    "default_on": True,
                }
            ],
            "tell the team",
        )

    assert refused.value.code is NotificationRefusal.SUBSCRIBERS_ONLY_EVENT


def test_a_stored_matrix_row_on_a_subscribers_only_event_reaches_nobody(people, ticket):
    MatrixRule.objects.create(
        event="ticket.blocked", recipient_kind="team_members", channel="in_app", default_on=True
    )

    lifecycle.system_move(started(ticket), PipelineStatus.BLOCKED)

    assert not Message.objects.filter(event="ticket.blocked", user__isnull=False).exists()
    assert "ticket.blocked" not in {c.event for c in config.matrix()}
    assert "ticket.blocked" not in {p.event for p in config.preferences(people["duc"])}


def test_a_database_failure_in_the_status_events_never_undoes_the_move(people, ticket, monkeypatch):
    def broken(*args: Any, **kwargs: Any) -> None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1/0")

    subscribe(people, NotificationEvent.TICKET_MOVED)
    monkeypatch.setattr(TicketEvents, "emit", broken)

    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)

    ticket.refresh_from_db()
    assert ticket.status == PipelineStatus.PENDING_REVIEW.value
    assert AuditLog.objects.filter(
        event="notification_emit_failed", payload__event="ticket_status_events"
    ).exists()


def test_a_blocked_ticket_is_sent_without_its_subject(people, ticket):
    subscribe(people, NotificationEvent.TICKET_BLOCKED)

    lifecycle.system_move(started(ticket), PipelineStatus.BLOCKED)

    (body,) = bodies(NotificationEvent.TICKET_BLOCKED)
    assert body["ticket"]["subject"] is None
    assert body["ticket"]["fields"] is None
    assert body["ticket"]["held_by_security"] is True
    assert ticket.subject_masked not in json.dumps(body, ensure_ascii=False)


def test_a_ticket_with_an_open_security_item_is_sent_without_its_subject(people, ticket):
    subscribe(people, NotificationEvent.TICKET_MOVED)
    started(ticket)
    ReviewItem.objects.create(ticket=ticket, queue="pii_verify", priority=1)

    lifecycle.system_move(ticket, PipelineStatus.PENDING_REVIEW)

    body = bodies(NotificationEvent.TICKET_MOVED)[-1]
    assert body["ticket"]["subject"] is None
    assert body["ticket"]["held_by_security"] is True


@pytest.mark.parametrize("level", ["mask_failed", "critical"])
def test_a_ticket_whose_masking_failed_or_found_critical_pii_is_sent_without_its_text(
    people, ticket, level
):
    subscribe(people, NotificationEvent.TICKET_MOVED)
    Ticket.objects.filter(pk=ticket.pk).update(pii_level=level)
    ticket.refresh_from_db()

    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)

    body = bodies(NotificationEvent.TICKET_MOVED)[-1]
    assert (body["ticket"]["subject"], body["ticket"]["fields"]) == (None, None)
    assert body["ticket"]["text_withheld"] is True
    assert body["ticket"]["held_by_security"] is False


def test_a_field_value_whose_masking_failed_is_not_sent(people, ticket):
    subscribe(people, NotificationEvent.TICKET_FIELD_CHANGED)
    started(ticket)
    field = workflow_config.add_field(
        Workflow.objects.of_ticket(ticket), FieldIn(name="Vendor ticket", field_type=FieldType.TEXT)
    )

    field_values.write(ticket.id, {field.id: "Call me on 0912345678"}, actor=people["ha"])

    (body,) = bodies(NotificationEvent.TICKET_FIELD_CHANGED)
    assert body["ticket"]["fields"] is None
    assert "Call me" not in json.dumps(body, ensure_ascii=False)


def test_an_internal_note_added_by_staff_raises_internal_note(people, ticket, ner_finds_nothing):
    subscribe(people, NotificationEvent.TICKET_INTERNAL_NOTE)
    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)

    note = comments.by_staff(
        ticket,
        people["ha"],
        "Checked the volume, IOPS capped",
        visibility=CommentVisibility.INTERNAL,
        move_to_waiting=False,
        expected_version=None,
    )

    (body,) = bodies(NotificationEvent.TICKET_INTERNAL_NOTE)
    assert body["data"]["comment"] == str(note.id)


def test_a_new_ticket_s_first_move_is_sent_without_its_text(people, ticket):
    subscribe(people, NotificationEvent.TICKET_MOVED)

    started(ticket)

    (body,) = bodies(NotificationEvent.TICKET_MOVED)
    assert body["data"]["to"] == "new"
    assert (body["ticket"]["subject"], body["ticket"]["fields"]) == (None, None)
    assert body["ticket"]["text_withheld"] is True


def test_an_agent_injection_hand_off_is_sent_without_its_text(people, ticket):
    subscribe(people, NotificationEvent.TICKET_MOVED)
    Ticket.objects.filter(pk=ticket.pk).update(
        agent_handoff_reason=ReasonCode.AGENT_INJECTION_DETECTED.value
    )
    ticket.refresh_from_db()

    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)

    body = bodies(NotificationEvent.TICKET_MOVED)[-1]
    assert body["ticket"]["subject"] is None
    assert body["ticket"]["held_by_security"] is False


def test_a_payload_never_carries_a_proposed_field(people, ticket):
    subscribe(people, NotificationEvent.TICKET_MOVED)
    Ticket.objects.filter(pk=ticket.pk).update(proposed_handoff_summary="PROPOSED-TEXT")
    ticket.refresh_from_db()

    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)

    body = bodies(NotificationEvent.TICKET_MOVED)[-1]
    assert "PROPOSED-TEXT" not in json.dumps(body, ensure_ascii=False)
    assert not any(k.startswith("proposed_") for k in keys_of(body))


def test_a_mask_failed_internal_note_raises_no_event(people, ticket):
    subscribe(people, NotificationEvent.TICKET_INTERNAL_NOTE)
    note = TicketComment.objects.create(
        ticket=ticket,
        author=people["ha"],
        author_kind=CommentAuthorKind.STAFF.value,
        visibility=CommentVisibility.INTERNAL.value,
        body_masked="held",
        pii_level="routine",
        hidden_for_review=True,
    )

    comments.announce(ticket, note, None)

    assert bodies(NotificationEvent.TICKET_INTERNAL_NOTE) == []


# ── the events ──


def test_a_visible_internal_note_raises_internal_note(people, ticket):
    subscribe(
        people, NotificationEvent.TICKET_INTERNAL_NOTE, NotificationEvent.TICKET_PUBLIC_COMMENT
    )
    note = TicketComment.objects.create(
        ticket=ticket,
        author=people["ha"],
        author_kind=CommentAuthorKind.STAFF.value,
        visibility=CommentVisibility.INTERNAL.value,
        body_masked="Checked the volume, IOPS capped",
        pii_level="routine",
    )

    comments.announce(ticket, note, None)

    (body,) = bodies(NotificationEvent.TICKET_INTERNAL_NOTE)
    assert body["data"] == {"comment": str(note.id), "author": "ha.vt"}
    assert bodies(NotificationEvent.TICKET_PUBLIC_COMMENT) == []


def test_every_status_change_raises_one_ticket_moved(people, ticket):
    subscribe(people, NotificationEvent.TICKET_MOVED)
    started(ticket)

    lifecycle.system_move(ticket, PipelineStatus.PENDING_REVIEW)
    first = Transfer.objects.filter(ticket=ticket).latest("committed_at")
    lifecycle.system_move(ticket, PipelineStatus.ESCALATED)
    ticket_events.on_status_entered(ticket, first)

    moves = [(b["data"]["from"], b["data"]["to"]) for b in bodies(NotificationEvent.TICKET_MOVED)]
    assert moves == [(None, "new"), ("new", "pending_review"), ("pending_review", "escalated")]


def test_handed_off_carries_the_ticket_s_workflow_and_team(people, ticket):
    subscribe(people, NotificationEvent.TICKET_HANDED_OFF)
    reach(started(ticket), PipelineStatus.AUTO_ROUTED, Branch.AUTO_ROUTE)
    assert bodies(NotificationEvent.TICKET_HANDED_OFF) == []

    assignment.assign_after_handoff(ticket, AssignmentTrigger.AUTO_ROUTE)

    (body,) = bodies(NotificationEvent.TICKET_HANDED_OFF)
    stored = Ticket.objects.get(pk=ticket.pk)
    assert body["data"] == {"trigger": "auto_route", "status": "auto_routed"}
    assert body["ticket"]["assigned_team"] == "network"
    assert body["ticket"]["updated_version"] == stored.version
    assert stored.priority is not None
    assert body["ticket"]["priority"] == stored.priority
    assert body["ticket"]["sla_due_at"] == (
        stored.sla_due_at.isoformat().replace("+00:00", "Z") if stored.sla_due_at else None
    )


def test_a_failed_assignment_raises_no_handed_off(people, ticket, monkeypatch):
    def fail(*a, **kw):
        raise RuntimeError("boom")

    subscribe(people, NotificationEvent.TICKET_HANDED_OFF)
    reach(started(ticket), PipelineStatus.AUTO_ROUTED, Branch.AUTO_ROUTE)
    monkeypatch.setattr(type(assignment), "hand_to_team", fail)

    assignment.assign_after_handoff(ticket, AssignmentTrigger.AUTO_ROUTE)

    assert bodies(NotificationEvent.TICKET_HANDED_OFF) == []


def test_a_held_back_decision_says_so(people, ticket):
    subscribe(people, NotificationEvent.TICKET_MOVED)
    flags_off(FlagBranch.AUTO_ROUTE)
    decide(started(ticket), Branch.AUTO_ROUTE)

    lifecycle.system_move(ticket, PipelineStatus.PENDING_REVIEW)

    body = bodies(NotificationEvent.TICKET_MOVED)[-1]
    assert body["ticket"]["routing"]["held_back"] is True


def test_a_block_raises_blocked_and_workflow_changed(people, ticket):
    subscribe(people, NotificationEvent.TICKET_BLOCKED, NotificationEvent.TICKET_WORKFLOW_CHANGED)

    reach(started(ticket), PipelineStatus.BLOCKED, Branch.BLOCK)

    (blocked,) = bodies(NotificationEvent.TICKET_BLOCKED)
    assert blocked["ticket"]["routing"] == {
        "branch": "block",
        "reason_code": "all_checks_passed",
        "held_back": False,
    }
    (changed,) = bodies(NotificationEvent.TICKET_WORKFLOW_CHANGED)
    assert (changed["data"]["from"], changed["data"]["to"]) == (
        Workflow.objects.default().name,
        "Security",
    )
    assert changed["ticket"]["workflow"] == "Security"


def test_an_escalation_raises_escalated(people, ticket):
    subscribe(people, NotificationEvent.TICKET_ESCALATED)

    reach(started(ticket), PipelineStatus.ESCALATED, Branch.ESCALATE)

    (body,) = bodies(NotificationEvent.TICKET_ESCALATED)
    assert body["ticket"]["status"] == "escalated"


def test_a_priority_change_names_before_and_after(people, ticket):
    subscribe(people, NotificationEvent.TICKET_PRIORITY_CHANGED)
    Ticket.objects.filter(pk=ticket.pk).update(priority="P3", assigned_to=people["ha"])
    ticket.refresh_from_db()

    sla_clocks.change_priority(
        ticket, people["ha"], Priority.P1, "Whole region down", ticket.version
    )

    (body,) = bodies(NotificationEvent.TICKET_PRIORITY_CHANGED)
    assert body["data"] == {"from": "P3", "to": "P1", "by": "ha.vt"}
    assert body["ticket"]["priority"] == "P1"


def test_setting_the_same_priority_raises_no_event(people, ticket):
    subscribe(people, NotificationEvent.TICKET_PRIORITY_CHANGED)
    Ticket.objects.filter(pk=ticket.pk).update(priority="P3", assigned_to=people["ha"])
    ticket.refresh_from_db()

    sla_clocks.change_priority(ticket, people["ha"], Priority.P3, "Confirmed", ticket.version)

    assert bodies(NotificationEvent.TICKET_PRIORITY_CHANGED) == []


def test_a_preference_on_a_subscribers_only_event_is_refused(people):
    with pytest.raises(NotificationError) as refused:
        config.save_preferences(
            people["ha"], [{"event": "ticket.moved", "channel": "email", "enabled": True}]
        )

    assert refused.value.code is NotificationRefusal.SUBSCRIBERS_ONLY_EVENT


def test_a_field_write_sends_the_masked_value(people, ticket, ner_finds_nothing):
    subscribe(people, NotificationEvent.TICKET_FIELD_CHANGED)
    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)
    field = workflow_config.add_field(
        Workflow.objects.of_ticket(ticket), FieldIn(name="Vendor ticket", field_type=FieldType.TEXT)
    )

    field_values.write(ticket.id, {field.id: "Call me on 0912345678"}, actor=people["ha"])

    (body,) = bodies(NotificationEvent.TICKET_FIELD_CHANGED)
    assert body["data"]["fields"] == ["Vendor ticket"]
    sent = body["ticket"]["fields"]["Vendor ticket"]
    assert "0912345678" not in sent
    assert "[PHONE" in sent


def test_the_v1_payload_keeps_every_old_key_and_fills_priority(people, ticket):
    subscribe(people, NotificationEvent.TICKET_ASSIGNED)
    Ticket.objects.filter(pk=ticket.pk).update(priority="P2")

    assign_to(ticket, people["ha"], people["huy"])

    (body,) = bodies(NotificationEvent.TICKET_ASSIGNED)
    assert {"event", "event_id", "occurred_at", "ticket", "data"} <= set(body)
    assert OLD_TICKET_KEYS <= set(body["ticket"])
    assert (body["version"], body["hops"]) == (1, 0)
    assert body["ticket"]["priority"] == "P2"
    assert body["ticket"]["held_by_security"] is False


# ── the catalog ──


def test_subscribers_only_events_stay_out_of_preferences_and_the_matrix(people):
    names = {e.value for e in SUBSCRIBERS_ONLY}

    assert names
    assert names.isdisjoint({p.event for p in config.preferences(people["ha"])})
    assert names.isdisjoint({c.event for c in config.matrix()})


def test_a_subscription_may_name_a_subscribers_only_event(people):
    subscribe(people, *SUBSCRIBERS_ONLY)

    assert WebhookSubscription.objects.get().events == sorted(e.value for e in SUBSCRIBERS_ONLY)


def test_the_events_route_needs_webhook_management(api_as, people):
    assert api_as(people["lan"]).get("/api/notifications/events").status_code == 403

    response = api_as(people["tu"]).get("/api/notifications/events")

    assert response.status_code == 200
    rows = {r["event"]: r for r in response.json()}
    assert set(rows) == {e.value for e in CATALOG}
    assert rows["ticket.moved"]["subscribers_only"] is True
    assert rows["ticket.assigned"]["subscribers_only"] is False


def test_a_write_that_changes_no_value_raises_no_field_changed(people, ticket, ner_finds_nothing):
    subscribe(people, NotificationEvent.TICKET_FIELD_CHANGED)
    started(ticket)
    field = workflow_config.add_field(
        Workflow.objects.of_ticket(ticket), FieldIn(name="Vendor ticket", field_type=FieldType.TEXT)
    )

    field_values.write(ticket.id, {field.id: "VND-2231"}, actor=people["ha"])
    field_values.write(ticket.id, {field.id: "VND-2231"}, actor=people["ha"])

    assert len(bodies(NotificationEvent.TICKET_FIELD_CHANGED)) == 1


def test_a_database_failure_raising_handed_off_keeps_the_assignment(people, ticket, monkeypatch):
    def broken(*args: Any, **kwargs: Any) -> None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1/0")

    subscribe(people, NotificationEvent.TICKET_HANDED_OFF)
    reach(started(ticket), PipelineStatus.AUTO_ROUTED, Branch.AUTO_ROUTE)
    monkeypatch.setattr(TicketEvents, "emit", broken)

    assignment.assign_after_handoff(ticket, AssignmentTrigger.AUTO_ROUTE)

    assert Ticket.objects.get(pk=ticket.pk).assigned_team == "network"
    assert AuditLog.objects.filter(
        event="notification_emit_failed", payload__event="ticket.handed_off"
    ).exists()
    assert not AuditLog.objects.filter(event="assignment_failed").exists()


def test_the_payload_names_the_ticket_s_workflow_id(people, ticket):
    subscribe(people, NotificationEvent.TICKET_MOVED)

    lifecycle.system_move(started(ticket), PipelineStatus.PENDING_REVIEW)

    body = bodies(NotificationEvent.TICKET_MOVED)[-1]
    assert body["ticket"]["workflow_id"] == str(Workflow.objects.of_ticket(ticket).id)
