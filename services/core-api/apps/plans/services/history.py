"""The beliefs a handoff cue run verified, and resolved tickets as replay cases: those beliefs
and what staff did (F23 BR-F23-01, BR-F23-12)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.infra.domain.changes import ChangeOutcome
from apps.infra.domain.vocabulary import CueRunOutcome, ResourceKind
from apps.infra.models import CueRun
from apps.itsm_mock.models import ExecutionState, Runbook, RunbookExecution
from apps.plans.domain.beliefs import CueRow, ResourceBeliefs, resource_beliefs
from apps.plans.domain.goals import GOALS, goal_of
from apps.plans.domain.replay import Case
from apps.plans.domain.vocabulary import IntentionMode, IntentionState
from apps.plans.models import PlanIntention
from apps.tickets.models import Ticket


def beliefs_of(run: CueRun) -> list[ResourceBeliefs]:
    """The verified beliefs about each resource `run` linked, in link order."""
    resources = sorted(run.resources.all(), key=lambda r: r.seq)
    cues = sorted(run.cues.all(), key=lambda c: c.seq)
    ticket_wide: list[CueRow] = [
        (c.template, c.status, c.evidence) for c in cues if c.resource_id is None
    ]
    servers = sum(r.kind == ResourceKind.SERVER.value for r in resources)
    return [
        resource_beliefs(
            r.resource_id,
            r.project_id,
            r.kind,
            r.source,
            [(c.template, c.status, c.evidence) for c in cues if c.resource_id == r.id],
            ticket_wide,
            servers,
            run.finished_at,
        )
        for r in resources
    ]


@dataclass(frozen=True)
class SentChange:
    """One change the audit trail holds for a server."""

    ticket_id: uuid.UUID | None
    at: datetime
    by_person: bool
    # The runbook whose run sent it; empty for one made from the cloud page.
    runbook: str
    change: str
    may_have_worked: bool

    def is_within(self, ticket: Ticket) -> bool:
        """Whether it was made for the ticket, or for anything else until it was resolved."""
        return (
            self.ticket_id == ticket.id
            or ticket.resolved_at is None
            or self.at <= ticket.resolved_at
        )

    def is_start_outside(self, ticket: Ticket, runbook: Runbook) -> bool:
        """Whether it fixed the server while the ticket was open, by neither the ticket's own
        run of `runbook` nor its plan."""
        own = self.ticket_id == ticket.id and (not self.by_person or self.runbook == runbook.code)
        during = self.ticket_id == ticket.id or self.at >= ticket.created_at
        goal = goal_of(runbook.config.get("change", ""))
        fixes = goal is not None and self.change in GOALS[goal].fixed_by
        return self.may_have_worked and fixes and not own and during and self.is_within(ticket)


class History:
    """Resolved tickets with a finished handoff cue run, as replay cases."""

    def started(
        self, runs: Iterable[CueRun], runbook: Runbook
    ) -> dict[uuid.UUID, frozenset[str] | None]:
        """For each run's ticket, the servers whose start counts as the right fix: by a succeeded
        run of `runbook`, or by a live plan whose goal check read `cleared` and that no person
        changed again afterwards. None for a ticket one of whose servers was started without
        the runbook."""
        servers = {r.ticket: {x.resource_id for x in r.resources.all()} for r in runs}
        ids = [t.id for t in servers]
        changes = self.changes(set().union(*servers.values()))
        found: dict[uuid.UUID, set[str]] = defaultdict(set)
        for ticket_id, server_id in RunbookExecution.objects.filter(
            ticket_id__in=ids, runbook=runbook, state=ExecutionState.SUCCEEDED.value
        ).values_list("ticket_id", "executed_payload__server_id"):
            found[ticket_id].add(str(server_id))
        for i in PlanIntention.objects.filter(
            ticket_id__in=ids,
            mode=IntentionMode.LIVE.value,
            state=IntentionState.SUCCEEDED.value,
        ).select_related("ticket"):
            if not any(
                c.by_person
                and c.is_within(i.ticket)
                and (i.checked_at is None or c.at > i.checked_at)
                for c in changes[i.resource_id]
            ):
                found[i.ticket_id].add(i.resource_id)
        return {
            t.id: None
            if any(c.is_start_outside(t, runbook) for s in linked for c in changes[s])
            else frozenset(found[t.id])
            for t, linked in servers.items()
        }

    @staticmethod
    def changes(servers: set[str]) -> dict[str, list[SentChange]]:
        """Every change the audit trail holds for each of `servers`."""
        found: dict[str, list[SentChange]] = defaultdict(list)
        for ticket_id, at, actor, p in AuditLog.objects.filter(
            event="infra_change", payload__target_id__in=servers
        ).values_list("ticket_id", "occurred_at", "actor_type", "payload"):
            found[p["target_id"]].append(
                SentChange(
                    ticket_id=ticket_id,
                    at=at,
                    by_person=actor == "human",
                    runbook=p.get("runbook") or "",
                    change=p.get("change") or "",
                    may_have_worked=p.get("outcome")
                    in (ChangeOutcome.DONE.value, ChangeOutcome.UNKNOWN.value),
                )
            )
        return found

    def cases(self, runbook: Runbook) -> list[Case]:
        """Resolved tickets of the last `plans.history_days`, newest first, at most
        `plans.max_cases`, each with its handoff beliefs and the starts that count as the fix; one
        whose server was started without `runbook` is left out."""
        caps = settings.THRESHOLDS.plans
        since = timezone.now() - timedelta(days=caps.history_days)
        first_run = (
            CueRun.objects.of_first_handoff()
            .filter(ticket=OuterRef("pk"), outcome=CueRunOutcome.DONE.value)
            .values("pk")[:1]
        )
        tickets = list(
            Ticket.objects.filter(resolved_at__isnull=False, created_at__gte=since)
            .annotate(handoff_run=Subquery(first_run))
            .filter(handoff_run__isnull=False)
            .order_by("-created_at")[: caps.max_cases]
        )
        ids = [t.id for t in tickets]
        runs = (
            CueRun.objects.select_related("ticket")
            .prefetch_related("resources", "cues")
            .in_bulk([t.handoff_run for t in tickets])
        )
        by_ticket = {t.id: runs[t.handoff_run] for t in tickets}
        started = self.started(by_ticket.values(), runbook)
        held = set(
            Ticket.objects.filter(pk__in=ids)
            .filter(Ticket.objects.security_hold())
            .values_list("pk", flat=True)
        )
        return [
            Case(
                ticket=t.public_id,
                created_at=t.created_at,
                requester=str(t.reporter_id),
                incident=str(t.incident_id) if t.incident_id else None,
                simulated=t.is_simulated,
                held_by_security=t.id in held,
                resources=tuple(beliefs_of(by_ticket[t.id])),
                started=fixes,
                solved=t.reopened_count == 0,
            )
            for t in tickets
            if (fixes := started[t.id]) is not None
        ]


history = History()
