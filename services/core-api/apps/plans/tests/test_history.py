"""Resolved tickets as replay cases: their handoff beliefs and what staff did (F23)."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.infra.models import TicketCue
from apps.itsm_mock.models import ExecutionState, Runbook
from apps.plans.domain.vocabulary import IntentionMode, IntentionState
from apps.plans.models import PlanIntention
from apps.plans.services.history import beliefs_of
from apps.plans.services.history import history
from apps.plans.tests.conftest import handed_off, handoff_run, staff_ran, staff_started
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db


def start_server() -> Runbook:
    return Runbook.objects.get(code="RB-START-SERVER")


def resolved(ticket: Ticket, *, reopened: int = 0) -> Ticket:
    Ticket.objects.filter(pk=ticket.pk).update(resolved_at=timezone.now(), reopened_count=reopened)
    ticket.refresh_from_db()
    return ticket


def test_a_resolved_ticket_staff_ran_the_runbook_on_is_a_solved_case(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    staff_ran(ticket, "srv-1")
    resolved(ticket)

    [case] = history.cases(start_server())

    assert case.ticket == ticket.public_id and case.started == frozenset({"srv-1"})
    assert case.solved and case.resources[0].get("server.status") == "SHUTOFF"


@pytest.mark.parametrize("state", [ExecutionState.FAILED, ExecutionState.UNKNOWN])
def test_a_run_that_did_not_succeed_is_not_the_fix(employee_user, state):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    staff_ran(ticket, "srv-1", state)
    resolved(ticket)

    [case] = history.cases(start_server())

    assert case.started == frozenset()


def test_a_start_from_the_cloud_page_leaves_the_ticket_out(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    staff_started(ticket, "srv-1")
    resolved(ticket)

    assert history.cases(start_server()) == []


def test_a_customer_s_own_start_while_the_ticket_is_open_leaves_it_out(employee_user):
    before = handed_off(employee_user)
    handoff_run(before, {"srv-1": "SHUTOFF"})
    during = handed_off(employee_user, "srv-2 is down")
    handoff_run(during, {"srv-2": "SHUTOFF"})
    changed_by_its_owner(employee_user, "srv-2", "start")
    resolved(during)
    resolved(before)
    changed_by_its_owner(employee_user, "srv-1", "start")

    assert [c.ticket for c in history.cases(start_server())] == [before.public_id]


def test_a_run_of_another_runbook_leaves_the_ticket_out(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    other = start_server()
    other.pk, other.code = None, "RB-OTHER"
    other.save(force_insert=True)
    staff_ran(ticket, "srv-1", code="RB-OTHER")
    resolved(ticket)

    assert history.cases(start_server()) == []


def test_a_plan_s_own_start_is_not_what_staff_did(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    staff_started(ticket, "srv-1", actor_type="system")
    resolved(ticket)

    [case] = history.cases(start_server())

    assert case.started == frozenset()


def test_a_reopened_ticket_is_not_solved(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    resolved(ticket, reopened=1)

    [case] = history.cases(start_server())

    assert not case.solved


def test_an_open_ticket_or_one_without_handoff_cues_is_no_case(employee_user):
    handoff_run(handed_off(employee_user))
    resolved(handed_off(employee_user, "no cues"))

    assert history.cases(start_server()) == []


def test_a_simulated_ticket_is_marked_simulated(employee_user):
    ticket = handed_off(employee_user)
    handoff_run(ticket)
    Ticket.objects.filter(pk=ticket.pk).update(is_simulated=True)
    resolved(ticket)

    assert history.cases(start_server())[0].simulated


def live_intention(ticket, run, plan, state: IntentionState) -> None:
    PlanIntention.objects.create(
        ticket=ticket,
        plan=plan,
        cue_run=run,
        resource_id="srv-1",
        project_id="proj-1",
        mode=IntentionMode.LIVE.value,
        state=state.value,
        checked_at=timezone.now(),
    )


def test_a_live_plan_s_verified_success_counts_as_the_fix(employee_user, make_plan):
    ticket = handed_off(employee_user)
    live_intention(ticket, handoff_run(ticket), make_plan(), IntentionState.SUCCEEDED)
    resolved(ticket)

    [case] = history.cases(start_server())

    assert case.started == frozenset({"srv-1"}) and case.solved


@pytest.mark.parametrize(
    "state",
    [IntentionState.GOAL_NOT_REACHED, IntentionState.SEND_FAILED, IntentionState.OUTCOME_UNKNOWN],
)
def test_a_live_plan_s_unverified_start_is_not_the_fix(employee_user, make_plan, state):
    ticket = handed_off(employee_user)
    live_intention(ticket, handoff_run(ticket), make_plan(), state)
    resolved(ticket)

    [case] = history.cases(start_server())

    assert case.started == frozenset()


@pytest.mark.parametrize("outcome", ["done", "unknown"])
def test_a_plan_s_start_a_person_undid_is_a_false_fire(employee_user, make_plan, outcome):
    from datetime import timedelta

    ticket = handed_off(employee_user)
    live_intention(ticket, handoff_run(ticket), make_plan(), IntentionState.SUCCEEDED)
    PlanIntention.objects.update(checked_at=timezone.now() - timedelta(minutes=5))
    AuditLog.objects.record(
        "infra_change",
        actor_type="human",
        ticket_id=ticket.id,
        payload={"change": "stop", "target_id": "srv-1", "outcome": outcome},
    )
    resolved(ticket)

    [case] = history.cases(start_server())

    assert case.started == frozenset()


def changed_by_its_owner(owner, server: str, change: str = "stop") -> None:
    """A customer's own change of `server`, which names no ticket."""
    AuditLog.objects.record(
        "infra_change",
        actor_type="human",
        actor_id=owner.id,
        payload={"change": change, "outcome": "done", "target_id": server},
    )


def test_a_plan_s_start_the_customer_undid_is_a_false_fire(employee_user, make_plan):
    ticket = handed_off(employee_user)
    live_intention(ticket, handoff_run(ticket), make_plan(), IntentionState.SUCCEEDED)
    changed_by_its_owner(employee_user, "srv-1")
    resolved(ticket)

    [case] = history.cases(start_server())

    assert case.started == frozenset()


def test_a_customer_s_change_that_undid_nothing_keeps_the_fix(employee_user, make_plan):
    ticket = handed_off(employee_user)
    run = handoff_run(ticket)
    changed_by_its_owner(employee_user, "srv-1")
    live_intention(ticket, run, make_plan(), IntentionState.SUCCEEDED)
    changed_by_its_owner(employee_user, "srv-2")
    resolved(ticket)
    changed_by_its_owner(employee_user, "srv-1")

    [case] = history.cases(start_server())

    assert case.started == frozenset({"srv-1"})


def test_a_reopened_ticket_a_plan_fixed_is_not_solved(employee_user, make_plan):
    ticket = handed_off(employee_user)
    live_intention(ticket, handoff_run(ticket), make_plan(), IntentionState.SUCCEEDED)
    resolved(ticket, reopened=1)

    [case] = history.cases(start_server())

    assert not case.solved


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


def test_a_stricter_version_is_approved_on_the_live_version_s_verified_fixes(
    django_user_model, manager_user, make_plan, floors
):
    floors(min_counterexamples=2)
    from apps.plans.domain.vocabulary import PlanState
    from apps.plans.services.plans import plans

    v1 = make_plan()
    for n in range(50):
        reporter = django_user_model.objects.create_user(username=f"req{n}", password="x")
        ticket = handed_off(reporter)
        wrong = n % 5 == 0
        run = handoff_run(ticket, services_down=wrong)
        live_intention(
            ticket,
            run,
            v1,
            IntentionState.GOAL_NOT_REACHED if wrong else IntentionState.SUCCEEDED,
        )
        resolved(ticket)
    v2 = make_plan(
        PlanState.DRAFT,
        context=[{"belief": "context.health.concern", "op": "eq", "value": "none"}],
        version=3,
    )

    approved = plans.approve(v2.code, v2.version, manager_user, "only while the cloud is healthy")

    assert approved.state == PlanState.SHADOW
