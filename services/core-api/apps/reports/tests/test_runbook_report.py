"""The runbook report: fixes by hand beside runs, how runs end, and what waits for a person."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.infra import tasks as infra_tasks
from apps.infra.tests.test_cues import opened
from apps.itsm_mock.models import Runbook, RunbookExecution
from apps.lifecycle.domain.vocabulary import PipelineStatus
from apps.lifecycle.services.engine import lifecycle
from apps.notifications import tasks as notification_tasks
from apps.reports.services.runbooks import runbook_reports
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """No task reaches the broker."""
    monkeypatch.setattr(infra_tasks.ticket_cues, "delay", lambda *a: None)
    monkeypatch.setattr(notification_tasks.dispatch, "delay", lambda *a: None)


def handed_off(reporter: User) -> Ticket:
    ticket = opened(reporter, "srv-web-01 is down")
    with TestCase.captureOnCommitCallbacks(execute=True):
        lifecycle.system_move(ticket, PipelineStatus.PENDING_REVIEW)
    ticket.refresh_from_db()
    return ticket


def started_by_hand(ticket: Ticket, actor_type: str = "human") -> None:
    AuditLog.objects.record(
        "infra_change",
        actor_type=actor_type,
        ticket_id=ticket.id,
        payload={"change": "start", "target_id": "srv-1", "outcome": "done"},
    )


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


def test_fixes_by_hand_are_counted_apart_from_runs(employee_user, manager_user):
    started_by_hand(handed_off(employee_user))
    run_by_staff(manager_user, handed_off(employee_user), "failed")
    run_by_staff(manager_user, handed_off(employee_user), "running")
    run_by_staff(manager_user, handed_off(employee_user), "succeeded")

    report = runbook_reports.report(manager_user, 30)

    total = report.total
    assert (total.by_hand, total.runs, total.worked, total.failed) == (1, 3, 1, 1)
    today = report.by_day[-1]
    assert len(report.by_day) == 30
    assert (today.by_hand, today.by_staff) == (1, 3)
    rows = {r.code: r for r in report.rows}
    assert rows["RB-START-SERVER"].counts.by_hand == 1
    assert rows["RB-START-SERVER"].hand_tracked
    assert not rows["RB-RESET-PASSWORD"].hand_tracked


def test_the_last_run_is_the_latest_ever(employee_user, manager_user):
    run_by_staff(manager_user, handed_off(employee_user), "succeeded", days_ago=400)

    rows = {r.code: r for r in runbook_reports.report(manager_user, 7).rows}

    last = rows["RB-RESET-PASSWORD"].last_run_at
    assert last is not None and last < timezone.now() - timedelta(days=399)
    assert rows["RB-START-SERVER"].last_run_at is None


def test_only_a_person_s_finished_change_on_a_ticket_is_a_fix_by_hand(employee_user, manager_user):
    ticket = handed_off(employee_user)
    started_by_hand(ticket, actor_type="system")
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
    employee_user, manager_user
):
    waits = handed_off(employee_user)
    run_by_staff(manager_user, waits, "unknown", days_ago=40)
    newer = handed_off(employee_user)
    run_by_staff(manager_user, newer, "failed")
    settled = run_by_staff(manager_user, handed_off(employee_user), "unknown")
    RunbookExecution.objects.filter(pk=settled.pk).update(resolved_at=timezone.now())
    again = handed_off(employee_user)
    run_by_staff(manager_user, again, "failed", days_ago=1)
    run_by_staff(manager_user, again, "succeeded")
    closed = handed_off(employee_user)
    run_by_staff(manager_user, closed, "failed")
    Ticket.objects.filter(pk=closed.pk).update(resolved_at=timezone.now())

    waiting = runbook_reports.report(manager_user, 30).waiting

    assert [w.ticket for w in waiting] == [waits.public_id, newer.public_id]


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
    started_by_hand(handed_off(employee_user))

    body = api_as(manager_user).get("/api/reports/runbooks?days=7").json()
    export = api_as(manager_user).get("/api/reports/runbooks.csv?days=7").content.decode()

    assert (body["days"], body["total"]["by_hand"], body["total"]["runs"]) == (7, 1, 0)
    assert "RB-START-SERVER,0,0,0,1," in export
    assert "RB-RESET-PASSWORD,0,0,0,," in export
    assert api_as(employee_user).get("/api/reports/runbooks").status_code == 403
