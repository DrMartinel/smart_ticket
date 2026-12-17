"""The beliefs a handoff cue run verified, and resolved tickets as replay cases: those beliefs
and what staff did (F23 BR-F23-01, BR-F23-12)."""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.infra.domain.vocabulary import CueRunOutcome, ResourceKind
from apps.infra.models import CueRun
from apps.plans.domain.beliefs import CueRow, ResourceBeliefs, resource_beliefs
from apps.plans.domain.replay import Case
from apps.tickets.models import Ticket


def beliefs_of(run: CueRun) -> list[ResourceBeliefs]:
    """The verified beliefs about each resource `run` linked, in link order."""
    resources = list(run.resources.order_by("seq"))
    cues = list(run.cues.order_by("seq"))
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
        )
        for r in resources
    ]


class History:
    """Resolved tickets with a finished handoff cue run, as replay cases."""

    def handoff_run(self, ticket: Ticket) -> CueRun | None:
        """The ticket's latest handoff cue run that finished with resources linked."""
        return (
            CueRun.objects.filter(
                ticket=ticket, transfer__isnull=False, outcome=CueRunOutcome.DONE.value
            )
            .order_by("-started_at")
            .first()
        )

    def started(self, ticket: Ticket) -> frozenset[str]:
        """The servers a person started for the ticket, by the audit trail."""
        rows = AuditLog.objects.filter(
            ticket_id=ticket.id, event="infra_change", actor_type="human"
        ).values_list("payload", flat=True)
        return frozenset(
            str(p.get("target_id"))
            for p in rows
            if p.get("change") == "start" and p.get("outcome") == "done"
        )

    def cases(self) -> list[Case]:
        """Resolved tickets of the last `plans.history_days`, newest first, at most
        `plans.max_cases`, each with its handoff beliefs and what staff did."""
        caps = settings.THRESHOLDS.plans
        since = timezone.now() - timedelta(days=caps.history_days)
        latest_run = (
            CueRun.objects.filter(
                ticket=OuterRef("pk"), transfer__isnull=False, outcome=CueRunOutcome.DONE.value
            )
            .order_by("-started_at")
            .values("pk")[:1]
        )
        tickets = (
            Ticket.objects.filter(resolved_at__isnull=False, created_at__gte=since)
            .annotate(handoff_run=Subquery(latest_run))
            .filter(handoff_run__isnull=False)
            .select_related("reporter")
            .order_by("-created_at")[: caps.max_cases]
        )
        runs = CueRun.objects.in_bulk([t.handoff_run for t in tickets])
        return [self.case(ticket, runs[ticket.handoff_run]) for ticket in tickets]

    def case(self, ticket: Ticket, run: CueRun) -> Case:
        return Case(
            ticket=ticket.public_id,
            created_at=ticket.created_at,
            requester=str(ticket.reporter_id),
            incident=str(ticket.incident_id) if ticket.incident_id else None,
            simulated=ticket.is_simulated,
            held_by_security=ticket.is_held_by_security(),
            resources=tuple(beliefs_of(run)),
            started=self.started(ticket),
            solved=ticket.reopened_count == 0,
        )


history = History()
