"""The runbook report: who fixes tickets a runbook could fix, how the runs end, and which fixes
wait for a person."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum

from django.utils import timezone

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.itsm_mock.models import ExecutionState, ExecutorKind, Runbook, RunbookExecution
from apps.plans.domain.vocabulary import FAILED_STATES, IntentionMode, IntentionState
from apps.plans.models import PlanIntention
from apps.reports.services.facts import report_zone
from apps.reports.services.reports import Period
from apps.tickets.models import Ticket

WORKED = frozenset({ExecutionState.SUCCEEDED.value, IntentionState.SUCCEEDED.value})
DID_NOT_WORK = frozenset(
    {
        ExecutionState.FAILED.value,
        ExecutionState.UNKNOWN.value,
        *(s.value for s in FAILED_STATES),
    }
)


class FixedBy(StrEnum):
    HAND = "hand"
    STAFF = "staff"
    ITSELF = "itself"


@dataclass(frozen=True)
class Fix:
    """One fix: made by hand, by staff running a runbook, or by a runbook's live plan."""

    runbook: str
    at: datetime
    by: FixedBy
    state: str


@dataclass(frozen=True)
class FixCounts:
    """Runs by who started them and how they ended, beside the fixes made by hand."""

    by_staff: int
    by_itself: int
    worked: int
    failed: int
    by_hand: int

    @property
    def runs(self) -> int:
        return self.by_staff + self.by_itself

    @classmethod
    def of(cls, fixes: Iterable[Fix]) -> FixCounts:
        found = list(fixes)
        by = Counter(f.by for f in found)
        runs = [f.state for f in found if f.by != FixedBy.HAND]
        return cls(
            by_staff=by[FixedBy.STAFF],
            by_itself=by[FixedBy.ITSELF],
            worked=sum(s in WORKED for s in runs),
            failed=sum(s in DID_NOT_WORK for s in runs),
            by_hand=by[FixedBy.HAND],
        )


@dataclass(frozen=True)
class RunbookDay:
    day: date
    by_hand: int
    by_staff: int
    by_itself: int


@dataclass(frozen=True)
class RunbookRow:
    code: str
    counts: FixCounts
    # Whether the audit trail can tell this runbook's fix when a person makes it by hand.
    hand_tracked: bool
    last_run_at: datetime | None


@dataclass(frozen=True)
class WaitingFix:
    """A run that did not work, on a ticket still open."""

    ticket: str
    runbook: str
    state: str
    since: datetime


@dataclass(frozen=True)
class RunbookReport:
    days: int
    total: FixCounts
    previous: FixCounts
    by_day: list[RunbookDay]
    rows: list[RunbookRow]
    waiting: list[WaitingFix]


class RunbookReports:
    """What the runbook report counts."""

    def report(self, viewer: User, days: int) -> RunbookReport:
        zone = report_zone()
        today = timezone.now().astimezone(zone).date()
        first = today - timedelta(days=days - 1)
        now = Period.days(first, today, zone)
        before = Period.days(first - timedelta(days=days), first - timedelta(days=1), zone)
        runbooks = list(Runbook.objects.all())
        last_runs = Runbook.objects.last_runs()
        by_change = self.by_change(runbooks)
        fixes = self.fixes(now, by_change)
        per_day = Counter((f.at.astimezone(zone).date(), f.by) for f in fixes)
        return RunbookReport(
            days=days,
            total=FixCounts.of(fixes),
            previous=FixCounts.of(self.fixes(before, by_change)),
            by_day=[
                RunbookDay(
                    day,
                    per_day[(day, FixedBy.HAND)],
                    per_day[(day, FixedBy.STAFF)],
                    per_day[(day, FixedBy.ITSELF)],
                )
                for day in (first + timedelta(days=n) for n in range(days))
            ],
            rows=[
                RunbookRow(
                    code=r.code,
                    counts=FixCounts.of(f for f in fixes if f.runbook == r.code),
                    hand_tracked=r.code in by_change.values(),
                    last_run_at=last_runs[r.code],
                )
                for r in runbooks
            ],
            waiting=self.waiting(viewer),
        )

    def by_change(self, runbooks: list[Runbook]) -> dict[str, str]:
        """The cloud changes a runbook makes, and that runbook's code."""
        return {
            str(r.config.get("change")): r.code
            for r in runbooks
            if r.executor == ExecutorKind.INFRA.value and r.config.get("change")
        }

    def fixes(self, period: Period, by_change: dict[str, str]) -> list[Fix]:
        """Every fix of `period`; a change made by hand counts when it was made for a ticket."""
        window = (period.start, period.end)
        staff = RunbookExecution.objects.filter(
            runbook__isnull=False, executed_at__gte=window[0], executed_at__lt=window[1]
        ).values_list("runbook__code", "executed_at", "state")
        itself = PlanIntention.objects.filter(
            mode=IntentionMode.LIVE.value, created_at__gte=window[0], created_at__lt=window[1]
        ).values_list("plan__runbook__code", "created_at", "state")
        hand = (
            AuditLog.objects.filter(
                event="infra_change",
                actor_type="human",
                ticket_id__isnull=False,
                payload__outcome="done",
                payload__change__in=list(by_change),
                occurred_at__gte=window[0],
                occurred_at__lt=window[1],
            )
            .exclude(payload__has_key="runbook")
            .values_list("payload__change", "occurred_at")
        )
        return [
            *(Fix(code, at, FixedBy.STAFF, state) for code, at, state in staff),
            *(Fix(code, at, FixedBy.ITSELF, state) for code, at, state in itself),
            *(Fix(by_change[change], at, FixedBy.HAND, "") for change, at in hand),
        ]

    def waiting(self, viewer: User) -> list[WaitingFix]:
        """The runs that did not work on open tickets `viewer` may read, oldest first."""
        tickets = Ticket.objects.filter(
            Access.of(viewer).ticket_filter(Permission.TICKETS_READ), resolved_at__isnull=True
        )
        staff = RunbookExecution.objects.unsettled().filter(ticket__in=tickets)
        itself = PlanIntention.objects.waiting().filter(ticket__in=tickets)
        found = [
            *staff.values_list("ticket__public_id", "runbook__code", "state", "executed_at"),
            *itself.values_list("ticket__public_id", "plan__runbook__code", "state", "created_at"),
        ]
        return sorted((WaitingFix(*row) for row in found), key=lambda w: w.since)


# --- the service ---

runbook_reports = RunbookReports()
