"""Idle timers and the sweep that raises ticket.idle once per stay (F18 step 5, UC-F18-02)."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from apps.audit.models import AuditLog
from apps.automation.domain.errors import AutomationError
from apps.automation.domain.vocabulary import AutomationRefusal
from apps.automation.models import AutomationIdleNotice
from apps.automation.services import idle as idle_module
from apps.automation.services.idle import idle_timers
from apps.lifecycle.domain.vocabulary import PipelineStatus
from apps.lifecycle.models import Transfer, Workflow
from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.tests.conftest import make_ticket
from apps.notifications.models import Message
from apps.notifications.services.configuration import config

pytestmark = pytest.mark.django_db


@pytest.fixture
def subscribed(manager_user):
    config.subscribe(
        manager_user,
        {
            "name": "n8n",
            "url": "http://localhost:5678/hook",
            "events": ["ticket.idle"],
            "secret": "a-long-enough-secret",
        },
    )


@pytest.fixture
def timer(manager_user):
    return idle_timers.create(
        manager_user,
        workflow_id=Workflow.objects.default().id,
        status_key=PipelineStatus.PENDING_REVIEW.value,
        business_minutes=60,
        reason="remind after an hour",
    )


def entered_at(ticket):
    return Transfer.objects.filter(ticket=ticket).latest("committed_at").committed_at


def idle_bodies() -> list[dict]:
    rows = Message.objects.filter(event="ticket.idle", channel="webhook").order_by("created_at")
    return [json.loads(m.body) for m in rows]


# ── failure paths ──


def test_a_ticket_that_fails_never_stops_the_sweep(employee_user, timer, subscribed, monkeypatch):
    first = make_ticket(employee_user)
    second = make_ticket(employee_user)
    real = idle_module.IdleTimers.raise_if_idle

    def flaky(self, t, ticket, now):
        if ticket.pk == first.pk:
            raise RuntimeError("boom")
        return real(self, t, ticket, now)

    monkeypatch.setattr(idle_module.IdleTimers, "raise_if_idle", flaky)

    counts = idle_timers.sweep(now=entered_at(second) + timedelta(days=30))

    assert counts == {"raised": 1, "failed": 1}
    assert AuditLog.objects.filter(event="automation_idle_sweep_failed").count() == 1


def test_a_timer_on_a_status_the_workflow_lacks_is_refused(manager_user):
    with pytest.raises(AutomationError) as refused:
        idle_timers.create(
            manager_user,
            workflow_id=Workflow.objects.default().id,
            status_key="no_such_status",
            business_minutes=60,
            reason="test",
        )

    assert refused.value.code is AutomationRefusal.TIMER_STATUS_UNKNOWN


def test_a_timer_change_needs_a_reason(manager_user, timer):
    with pytest.raises(AutomationError) as refused:
        idle_timers.set_active(manager_user, timer.id, active=False, reason=" ")

    assert refused.value.code is AutomationRefusal.REASON_REQUIRED


# ── the sweep ──


def test_a_ticket_past_its_timer_raises_ticket_idle_once_per_stay(employee_user, timer, subscribed):
    ticket = make_ticket(employee_user)
    later = entered_at(ticket) + timedelta(days=30)

    idle_timers.sweep(now=later)
    idle_timers.sweep(now=later + timedelta(hours=1))

    (body,) = idle_bodies()
    assert body["ticket"]["id"] == ticket.public_id
    assert body["data"]["status"] == "pending_review"
    assert body["data"]["business_minutes"] == 60


def test_a_ticket_short_of_its_timer_raises_nothing(employee_user, timer, subscribed):
    ticket = make_ticket(employee_user)

    idle_timers.sweep(now=entered_at(ticket) + timedelta(seconds=30))

    assert idle_bodies() == []
    assert not AutomationIdleNotice.objects.exists()


def test_a_new_stay_in_the_status_raises_again(employee_user, timer, subscribed):
    ticket = make_ticket(employee_user)
    idle_timers.sweep(now=entered_at(ticket) + timedelta(days=30))
    lifecycle.system_move(ticket, PipelineStatus.ESCALATED)
    lifecycle.system_move(ticket, PipelineStatus.PENDING_REVIEW)

    idle_timers.sweep(now=entered_at(ticket) + timedelta(days=30))

    assert len(idle_bodies()) == 2


def test_a_turned_off_timer_raises_nothing(employee_user, manager_user, timer, subscribed):
    ticket = make_ticket(employee_user)
    idle_timers.set_active(manager_user, timer.id, active=False, reason="pause")

    idle_timers.sweep(now=entered_at(ticket) + timedelta(days=30))

    assert idle_bodies() == []


def test_the_idle_timer_routes_need_workflow_management(api_as, technician_user, manager_user):
    assert api_as(technician_user).get("/api/automation/idle-timers").status_code == 403
    assert api_as(manager_user).get("/api/automation/idle-timers").status_code == 200
