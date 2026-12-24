"""The runbook report: fixes by hand beside runs, how runs end, and what waits for a person."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.itsm_mock.models import Runbook, RunbookExecution
from apps.plans.domain.vocabulary import IntentionMode, IntentionState, PlanState
from apps.plans.models import Plan, PlanIntention
from apps.plans.tests.conftest import (  # noqa: F401
    handed_off,
    handoff_run,
    make_plan,
    runbook,
    staff_started,
)
from apps.reports.services.runbooks import runbook_reports
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db


def run_by_staff(user: User, ticket: Ticket, state: str, days_ago: int = 0) -> RunbookExecution:
    used = Runbook.objects.get(code="RB-RESET-PASSWORD")
    run = RunbookExecution.objects.create(
        ticket=ticket,
        runbook=used,
        runbook_code=used.code,
        payload={},
        executed_by=user,
        state=state,
    )
    move(run, days_ago)
    return run


def move(run: RunbookExecution, days_ago: int) -> None:
    at: datetime = timezone.now() - timedelta(days=days_ago)
    RunbookExecution.objects.filter(pk=run.pk).update(executed_at=at)


def run_by_plan(
    plan: Plan, ticket: Ticket, state: IntentionState, mode: IntentionMode = IntentionMode.LIVE
) -> None:
    PlanIntention.objects.create(
        ticket=ticket,
        plan=plan,
        cue_run=handoff_run(ticket),
        resource_id="srv-1",
        project_id="proj-1",
        mode=mode.value,
        state=state.value,
    )


def test_fixes_by_hand_are_counted_apart_from_runs(make_plan, employee_user, manager_user):  # noqa: F811
    plan = make_plan()
    staff_started(handed_off(employee_user), "srv-1")
    run_by_plan(plan, handed_off(employee_user), IntentionState.SUCCEEDED)
    run_by_plan(plan, handed_off(employee_user), IntentionState.SHADOW, IntentionMode.SHADOW)
    run_by_staff(manager_user, handed_off(employee_user), "failed")
    run_by_staff(manager_user, handed_off(employee_user), "running")

    report = runbook_reports.report(manager_user, 30)

    total = report.total
    assert (total.by_hand, total.by_staff, total.by_itself) == (1, 2, 1)
    assert (total.runs, total.worked, total.failed) == (3, 1, 1)
    today = report.by_day[-1]
    assert len(report.by_day) == 30
    assert (today.by_hand, today.by_staff, today.by_itself) == (1, 2, 1)
    rows = {r.code: r for r in report.rows}
    assert rows["RB-START-SERVER"].counts.by_hand == 1
    assert rows["RB-START-SERVER"].hand_tracked
    assert not rows["RB-RESET-PASSWORD"].hand_tracked


def test_the_last_run_is_the_latest_ever_and_never_one_a_plan_only_watched(
    make_plan,  # noqa: F811
    employee_user,
    manager_user,
):
    ticket = handed_off(employee_user)
    run_by_staff(manager_user, ticket, "succeeded", days_ago=400)
    run_by_plan(make_plan(), ticket, IntentionState.SHADOW, IntentionMode.SHADOW)

    rows = {r.code: r for r in runbook_reports.report(manager_user, 7).rows}

    last = rows["RB-RESET-PASSWORD"].last_run_at
    assert last is not None and last < timezone.now() - timedelta(days=399)
    assert rows["RB-START-SERVER"].last_run_at is None


def test_only_a_person_s_finished_change_on_a_ticket_is_a_fix_by_hand(employee_user, manager_user):
    ticket = handed_off(employee_user)
    staff_started(ticket, "srv-1", actor_type="system")
    for ticket_id, change, outcome in [
        (None, "start", "done"),
        (ticket.id, "stop", "done"),
        (ticket.id, "start", "unknown"),
    ]:
        AuditLog.objects.record(
            "infra_change",
            actor_type="human",
            ticket_id=ticket_id,
            payload={"change": change, "target_id": "srv-1", "outcome": outcome},
        )

    assert runbook_reports.report(manager_user, 30).total.by_hand == 0


def test_the_days_before_are_counted_apart(employee_user, manager_user):
    ticket = handed_off(employee_user)
    run_by_staff(manager_user, ticket, "succeeded", days_ago=6)
    run_by_staff(manager_user, ticket, "succeeded", days_ago=7)
    run_by_staff(manager_user, ticket, "succeeded", days_ago=14)

    report = runbook_reports.report(manager_user, 7)

    assert (report.total.runs, report.previous.runs) == (1, 1)


def test_a_failed_run_waits_until_it_is_settled_run_again_or_its_ticket_closes(
    make_plan,  # noqa: F811
    employee_user,
    manager_user,
):
    waits = handed_off(employee_user)
    run_by_staff(manager_user, waits, "unknown", days_ago=40)
    planned = handed_off(employee_user)
    run_by_plan(make_plan(), planned, IntentionState.GOAL_NOT_REACHED)
    settled = run_by_staff(manager_user, handed_off(employee_user), "unknown")
    RunbookExecution.objects.filter(pk=settled.pk).update(resolved_at=timezone.now())
    again = handed_off(employee_user)
    run_by_staff(manager_user, again, "failed", days_ago=1)
    run_by_staff(manager_user, again, "succeeded")
    closed = handed_off(employee_user)
    run_by_staff(manager_user, closed, "failed")
    Ticket.objects.filter(pk=closed.pk).update(resolved_at=timezone.now())

    waiting = runbook_reports.report(manager_user, 30).waiting

    assert [w.ticket for w in waiting] == [waits.public_id, planned.public_id]


def test_a_failed_automatic_start_stops_waiting_once_someone_acted(
    make_plan,  # noqa: F811
    api_as,
    employee_user,
    manager_user,
):
    plan = make_plan()
    by_hand, again, other_server, before = (handed_off(employee_user) for _ in range(4))
    staff_started(before, "srv-1")
    for ticket in (by_hand, again, other_server, before):
        run_by_plan(plan, ticket, IntentionState.SEND_FAILED)
    staff_started(by_hand, "srv-1")
    staff_started(other_server, "srv-2")
    first = PlanIntention.objects.get(ticket=again)
    PlanIntention.objects.create(
        ticket=again,
        plan=make_plan(version=3, state=PlanState.RETIRED),
        cue_run=first.cue_run,
        resource_id="srv-1",
        project_id="proj-1",
        mode=IntentionMode.LIVE.value,
        state=IntentionState.SUCCEEDED.value,
    )

    waiting = {w.ticket for w in runbook_reports.report(manager_user, 30).waiting}
    shown = api_as(manager_user).get("/api/plans/intentions").json()

    left = {other_server.public_id, before.public_id}
    assert waiting == left == {i["ticket"] for i in shown if i["needs_person"]}
    assert not next(i for i in shown if i["id"] == str(first.id))["needs_person"]


def test_a_ticket_assigned_to_someone_who_may_not_open_it_is_not_listed(
    employee_user, manager_user
):
    ticket = handed_off(employee_user)
    run_by_staff(manager_user, ticket, "failed")
    Ticket.objects.filter(pk=ticket.pk).update(assigned_to=employee_user)

    assert runbook_reports.report(employee_user, 30).waiting == []


def test_a_ticket_the_reader_may_not_open_is_not_listed(employee_user, manager_user):
    run_by_staff(manager_user, handed_off(employee_user), "failed")

    report = runbook_reports.report(employee_user, 30)

    assert report.waiting == []
    assert report.total.failed == 1


def test_the_route_answers_and_exports_the_same_figures(api_as, employee_user, manager_user):
    staff_started(handed_off(employee_user), "srv-1")

    body = api_as(manager_user).get("/api/reports/runbooks?days=7").json()
    export = api_as(manager_user).get("/api/reports/runbooks.csv?days=7").content.decode()

    assert (body["days"], body["total"]["by_hand"], body["total"]["runs"]) == (7, 1, 0)
    assert "RB-START-SERVER,0,0,0,0,0,1," in export
    assert "RB-RESET-PASSWORD,0,0,0,0,0,," in export
    assert api_as(employee_user).get("/api/reports/runbooks").status_code == 403
