"""Resolved tickets as replay cases: their handoff beliefs and what staff did (F23)."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.infra.models import TicketCue
from apps.plans.domain.vocabulary import IntentionMode, IntentionState
from apps.plans.models import PlanIntention
from apps.plans.services.history import beliefs_of
from apps.plans.services.history import history
from apps.plans.tests.conftest import handed_off, handoff_run
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db


def resolved(ticket: Ticket, *, reopened: int = 0) -> Ticket:
    Ticket.objects.filter(pk=ticket.pk).update(resolved_at=timezone.now(), reopened_count=reopened)
    ticket.refresh_from_db()
    return ticket


def staff_started(ticket: Ticket, server_id: str, actor_type: str = "human") -> None:
    AuditLog.objects.record(
        "infra_change",
        actor_type=actor_type,
        ticket_id=ticket.id,
        payload={"change": "start", "target_id": server_id, "outcome": "done"},
    )


def test_a_resolved_ticket_with_a_staff_start_is_a_solved_case(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    staff_started(ticket, "srv-1")
    resolved(ticket)

    [case] = history.cases()

    assert case.ticket == ticket.public_id and case.started == frozenset({"srv-1"})
    assert case.solved and case.resources[0].get("server.status") == "SHUTOFF"


def test_a_plan_s_own_start_is_not_what_staff_did(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    staff_started(ticket, "srv-1", actor_type="system")
    resolved(ticket)

    [case] = history.cases()

    assert case.started == frozenset()


def test_a_reopened_ticket_is_not_solved(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    resolved(ticket, reopened=1)

    [case] = history.cases()

    assert not case.solved


def test_an_open_ticket_or_one_without_handoff_cues_is_no_case(employee_user):
    handoff_run(handed_off(employee_user))
    resolved(handed_off(employee_user, "no cues"))

    assert history.cases() == []


def test_a_simulated_ticket_is_marked_simulated(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    Ticket.objects.filter(pk=ticket.pk).update(is_simulated=True)
    resolved(ticket)

    assert history.cases()[0].simulated


def test_a_ticket_a_live_plan_acted_on_is_no_case(employee_user, make_plan):
    ticket = handed_off(employee_user)
    run = handoff_run(ticket)
    PlanIntention.objects.create(
        ticket=ticket,
        plan=make_plan(),
        cue_run=run,
        resource_id="srv-1",
        project_id="proj-1",
        mode=IntentionMode.LIVE.value,
        state=IntentionState.SUCCEEDED.value,
    )
    resolved(ticket)

    assert history.cases() == []


def test_a_server_with_no_fault_cue_has_an_unknown_fault(employee_user):
    run = handoff_run(handed_off(employee_user))
    TicketCue.objects.filter(run=run, template="server.fault").delete()

    [server] = beliefs_of(run)

    assert server.get("server.fault.present") is None


def test_the_changes_cue_stored_on_the_resource_is_read(employee_user):
    run = handoff_run(handed_off(employee_user))
    resource = run.resources.get()
    TicketCue.objects.create(
        run=run,
        resource=resource,
        seq=99,
        template="context.changes",
        status="empty",
        summary="no failed changes",
        evidence={},
    )

    [server] = beliefs_of(run)

    assert server.get("context.changes.concern") == "none"
