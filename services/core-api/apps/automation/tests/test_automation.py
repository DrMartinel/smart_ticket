"""Automation principals and their writes: tokens, tiers, the gate (flag, rate, hops, security
hold, idempotency), the audit trail and governed moves (F18 step 2, ADR-0062)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from django.test import Client, RequestFactory

from apps.accounts.permissions import AccessError, AccessRefusal, AutomationTier, Caller, gate_of
from apps.audit.models import AuditLog
from apps.automation.domain.errors import AutomationError
from apps.automation.domain.vocabulary import GRANTABLE, SERVICE_CHECKS, AutomationRefusal
from apps.automation.models import AutomationWrite
from apps.automation.services.principals import automation_principals
from apps.lifecycle.domain.vocabulary import PipelineStatus, Trigger
from apps.lifecycle.models import Transfer
from apps.lifecycle.tests.conftest import StrictFlow, make_ticket, put_in, status_of
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.notifications.models import Message
from apps.notifications.services.configuration import config
from apps.review.models import ReviewItem
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.tickets.models import Ticket, TicketComment
from config.urls import api

pytestmark = pytest.mark.django_db

ALL = sorted(p.value for p in GRANTABLE)


@pytest.fixture
def ner_finds_nothing(serve_ai_engine):
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/pii/detect":
            return httpx.Response(200, json={"spans": []})
        raise httpx.ConnectError(f"not served: {request.url.path}")

    serve_ai_engine(handle)


@pytest.fixture
def principal(manager_user):
    return automation_principals.create(
        manager_user, name="n8n-ops", description="ops flows", permissions=ALL, reason="test"
    )


@pytest.fixture
def secret(manager_user, principal) -> str:
    return automation_principals.issue_token(manager_user, principal.id, "test").secret


@pytest.fixture
def ticket(employee_user) -> Ticket:
    return make_ticket(employee_user, at=PipelineStatus.PENDING_REVIEW)


def client(secret: str, **headers: str) -> Client:
    c = Client()
    c.defaults.update({"HTTP_AUTHORIZATION": f"Automation {secret}", **headers})
    return c


def comment(c: Client, ticket: Ticket, body: str = "Checked by n8n") -> Any:
    return c.post(
        f"/api/tickets/{ticket.public_id}/comments",
        json.dumps({"body": body, "visibility": "internal"}),
        content_type="application/json",
    )


def refusal(response: Any) -> str:
    return response.json()["code"]


def operations():
    for prefix, router in api._routers:
        for path, path_view in router.path_operations.items():
            for operation in path_view.operations:
                for method in operation.methods:
                    yield method, f"/api{prefix.rstrip('/')}{path}", operation


# ── tokens and tiers ──


def test_an_unknown_token_is_unauthenticated(ticket):
    assert comment(client("sta_not-a-token"), ticket).status_code == 401


@pytest.mark.parametrize("change", ["suspend", "revoke"])
def test_a_suspended_or_revoked_principal_s_token_is_refused(
    manager_user, principal, secret, ticket, change
):
    getattr(automation_principals, change)(manager_user, principal.id, "stop it")

    assert comment(client(secret), ticket).status_code == 401


def test_issuing_a_token_revokes_the_previous_one(manager_user, principal, secret, ticket):
    automation_principals.issue_token(manager_user, principal.id, "rotate")

    assert comment(client(secret), ticket).status_code == 401


def test_a_route_without_an_automation_tier_refuses_an_automation_token(secret):
    response = client(secret).get("/api/automation/principals")

    assert response.status_code == 403
    assert refusal(response) == AccessRefusal.AUTOMATION_TIER_NONE.value


def test_every_route_without_an_automation_tier_refuses_an_automation_token(
    principal, secret, monkeypatch
):
    monkeypatch.setattr(Caller, "holds", lambda self, permission: True)
    refused = 0
    for method, key, operation in operations():
        gate = gate_of(operation.view_func)
        if gate is None:
            continue
        if gate.automation_tier is AutomationTier.WRITE:
            continue
        if gate.automation_tier is AutomationTier.READ and method in ("GET", "HEAD"):
            continue
        request = getattr(RequestFactory(), method.lower())(
            "/", HTTP_AUTHORIZATION=f"Automation {secret}"
        )
        for callback in operation.auth_callbacks:
            with pytest.raises(AccessError) as refused_with:
                callback(request)
            assert refused_with.value.code is AccessRefusal.AUTOMATION_TIER_NONE, key
        refused += 1

    assert refused > 200


def test_the_grantable_set_is_what_the_automation_routes_need_plus_supervision():
    needed = {
        gate.permission
        for _, _, operation in operations()
        if (gate := gate_of(operation.view_func)) is not None
        and gate.automation_tier in (AutomationTier.READ, AutomationTier.WRITE)
    }

    assert GRANTABLE == needed | SERVICE_CHECKS


def test_a_permission_outside_the_grantable_set_is_refused(manager_user):
    with pytest.raises(AutomationError) as refused:
        automation_principals.create(
            manager_user,
            name="too-much",
            description="",
            permissions=["urn:smart-ticket:perm:pii:reveal"],
            reason="test",
        )

    assert refused.value.code is AutomationRefusal.PERMISSION_NOT_GRANTABLE


def test_an_automation_account_cannot_sign_in(principal):
    response = Client().post(
        "/api/auth/login",
        json.dumps({"username": principal.user.username, "password": ""}),
        content_type="application/json",
    )

    assert response.status_code >= 400


def test_the_principal_routes_need_automation_manage(api_as, technician_user, manager_user):
    assert api_as(technician_user).get("/api/automation/principals").status_code == 403
    assert api_as(manager_user).get("/api/automation/principals").status_code == 200


# ── the gate ──


def test_the_automation_flag_off_refuses_every_write(secret, ticket):
    flags_off(FlagBranch.AUTOMATION)

    response = comment(client(secret), ticket)

    assert (response.status_code, refusal(response)) == (423, "automation_off")
    assert not TicketComment.objects.filter(ticket=ticket).exists()


def test_a_ticket_security_holds_refuses_automation_writes(secret, ticket):
    ReviewItem.objects.create(ticket=ticket, queue="injection", priority=1)

    response = comment(client(secret), ticket)

    assert (response.status_code, refusal(response)) == (423, "automation_security_hold")


def test_a_write_past_max_hops_is_refused(manager_user, secret, ticket, settings):
    subscription = config.subscribe(
        manager_user,
        {
            "name": "n8n",
            "url": "http://localhost:5678/hook",
            "events": ["ticket.moved"],
            "secret": "a-long-enough-secret",
        },
    )
    sent = Message.objects.create(
        event_id=uuid.uuid4(),
        event="ticket.moved",
        channel="webhook",
        subject="ticket.moved",
        body=json.dumps({"hops": settings.THRESHOLDS.automation.max_hops}),
        subscription=subscription,
        state="delivered",
    )

    response = comment(client(secret, HTTP_X_AUTOMATION_EVENT=str(sent.event_id)), ticket)

    assert (response.status_code, refusal(response)) == (409, "automation_loop")


def test_an_event_no_subscriber_was_sent_is_refused(secret, ticket):
    response = comment(
        client(secret, HTTP_X_AUTOMATION_EVENT="00000000-0000-0000-0000-000000000001"), ticket
    )

    assert (response.status_code, refusal(response)) == (422, "automation_unknown_event")


def test_writes_past_the_rate_are_refused(principal, secret, ticket, settings):
    AutomationWrite.objects.bulk_create(
        AutomationWrite(principal=principal, method="POST", route="/x", path="/x", status_code=200)
        for _ in range(settings.THRESHOLDS.automation.max_writes_per_minute_per_principal)
    )

    response = comment(client(secret), ticket)

    assert (response.status_code, refusal(response)) == (429, "automation_rate_limited")


def test_an_idempotency_key_replays_the_first_answer_and_changes_nothing(
    secret, ticket, ner_finds_nothing
):
    c = client(secret, HTTP_IDEMPOTENCY_KEY="flow-1-run-7")

    first = comment(c, ticket)
    second = comment(c, ticket)

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["idempotent_replay"] is True
    assert TicketComment.objects.filter(ticket=ticket).count() == 1


def test_an_idempotency_key_reused_for_another_request_conflicts(
    secret, ticket, employee_user, ner_finds_nothing
):
    other = make_ticket(employee_user, at=PipelineStatus.PENDING_REVIEW)
    c = client(secret, HTTP_IDEMPOTENCY_KEY="flow-1-run-8")
    comment(c, ticket)

    response = comment(c, other)

    assert (response.status_code, refusal(response)) == (409, "idempotency_conflict")


# ── what a write does ──


def test_an_automation_write_is_audited_as_the_automation(secret, ticket, ner_finds_nothing):
    assert comment(client(secret), ticket).status_code == 200

    row = AuditLog.objects.filter(ticket_id=ticket.id, payload__automation="n8n-ops").latest(
        "occurred_at"
    )
    assert row.actor_type == "automation"
    write = AutomationWrite.objects.get()
    assert (write.status_code, write.hops, write.refusal) == (200, 1, "")


def test_events_an_automation_write_raises_carry_its_hops(
    manager_user, secret, ticket, ner_finds_nothing
):
    config.subscribe(
        manager_user,
        {
            "name": "n8n",
            "url": "http://localhost:5678/hook",
            "events": [NotificationEvent.TICKET_INTERNAL_NOTE.value],
            "secret": "a-long-enough-secret",
        },
    )

    comment(client(secret), ticket)

    body = json.loads(Message.objects.get(event="ticket.internal_note").body)
    assert body["hops"] == 1


def test_a_strict_workflow_refuses_an_automation_move_it_would_refuse_a_person(
    secret, employee_user, strict: StrictFlow
):
    ticket = put_in(make_ticket(employee_user), strict.review)

    response = client(secret).post(
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        json.dumps({"status_id": str(strict.done.id)}),
        content_type="application/json",
    )

    assert (response.status_code, refusal(response)) == (422, "transition_not_allowed")
    assert Ticket.objects.get(pk=ticket.pk).workflow_status == strict.review


def test_an_automation_move_is_recorded_as_an_automation_trigger(
    secret, employee_user, strict: StrictFlow, celery
):
    ticket = put_in(make_ticket(employee_user), strict.review)

    response = client(secret).post(
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        json.dumps({"status_id": str(strict.working.id)}),
        content_type="application/json",
    )

    assert response.status_code == 200, response.content
    transfer = Transfer.objects.filter(ticket=ticket).latest("created_at")
    assert transfer.trigger == Trigger.AUTOMATION.value
    assert Ticket.objects.get(pk=ticket.pk).workflow_status == status_of(
        strict.workflow, strict.working.key
    )


def test_an_automation_changes_a_ticket_s_priority(secret, ticket):
    ticket.refresh_from_db()

    response = client(secret).patch(
        f"/api/tickets/{ticket.public_id}/priority",
        json.dumps({"priority": "P1", "reason": "Region down", "expected_version": ticket.version}),
        content_type="application/json",
    )

    assert response.status_code == 200, response.content
    assert Ticket.objects.get(pk=ticket.pk).priority == "P1"


def test_an_automation_reads_its_ticket_s_workflow(secret, ticket):
    workflow = ticket.workflow_status.workflow

    response = client(secret).get(f"/api/lifecycle/workflows/{workflow.id}")

    assert response.status_code == 200, response.content
    assert "pending_review" in {s["key"] for s in response.json()["statuses"]}
