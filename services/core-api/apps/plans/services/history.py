"""The beliefs a handoff cue run verified, and resolved tickets as replay cases: those beliefs
and what staff did (F23 BR-F23-01, BR-F23-12)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta

from django.conf import settings
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.infra.domain.vocabulary import CueRunOutcome, ResourceKind
from apps.infra.models import CueRun
from apps.plans.domain.beliefs import CueRow, ResourceBeliefs, resource_beliefs
from apps.plans.domain.replay import Case
from apps.plans.domain.vocabulary import IntentionMode, IntentionState
from apps.plans.models import PlanIntention
from apps.tickets.models import Ticket


def starts_allowed(ticket: Ticket) -> frozenset[str]:
    """The servers the reporter let support start when they sent the ticket from the chat."""
    turn = ticket.agent_turn
    return frozenset(turn.support_may_start) if turn is not None else frozenset()


def beliefs_of(run: CueRun, requested: frozenset[str]) -> list[ResourceBeliefs]:
    """The verified beliefs about each resource `run` linked, in link order; the reporter let
    support start the `requested` ones."""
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
            r.resource_id in requested,
            run.finished_at,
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

    def started(self, ticket_ids: list[uuid.UUID]) -> dict[uuid.UUID, frozenset[str]]:
        """The servers started for each ticket that count as the right fix: a person's start by
        the audit trail, or a live plan's start whose goal check read `cleared` and that no
        person changed again afterwards: for the ticket at any time, or without it or for
        another one until the ticket was resolved."""
        rows = AuditLog.objects.filter(
            ticket_id__in=ticket_ids, event="infra_change", actor_type="human"
        ).values_list("ticket_id", "payload", "occurred_at")
        found: dict[uuid.UUID, set[str]] = defaultdict(set)
        changed: dict[tuple[uuid.UUID, str], list[datetime]] = defaultdict(list)
        for ticket_id, p, at in rows:
            if not ticket_id:
                continue
            target = str(p.get("target_id"))
            changed[(ticket_id, target)].append(at)
            if p.get("change") == "start" and p.get("outcome") == "done":
                found[ticket_id].add(target)
        verified = list(
            PlanIntention.objects.filter(
                ticket_id__in=ticket_ids,
                mode=IntentionMode.LIVE.value,
                state=IntentionState.SUCCEEDED.value,
            ).values_list("ticket_id", "resource_id", "checked_at", "ticket__resolved_at")
        )
        # A customer's own change names no ticket.
        anywhere: dict[str, list[datetime]] = defaultdict(list)
        servers = {resource_id for _, resource_id, _, _ in verified}
        for target, at in AuditLog.objects.filter(
            event="infra_change", actor_type="human", payload__target_id__in=servers
        ).values_list("payload__target_id", "occurred_at"):
            anywhere[target].append(at)
        for ticket_id, resource_id, checked_at, resolved_at in verified:
            times = changed[(ticket_id, resource_id)] + [
                at for at in anywhere[resource_id] if resolved_at is None or at <= resolved_at
            ]
            if not any(checked_at is None or at > checked_at for at in times):
                found[ticket_id].add(resource_id)
        return {t: frozenset(found.get(t, ())) for t in ticket_ids}

    def cases(self) -> list[Case]:
        """Resolved tickets of the last `plans.history_days`, newest first, at most
        `plans.max_cases`, each with its handoff beliefs and the starts that count as the fix."""
        caps = settings.THRESHOLDS.plans
        since = timezone.now() - timedelta(days=caps.history_days)
        latest_run = (
            CueRun.objects.filter(
                ticket=OuterRef("pk"), transfer__isnull=False, outcome=CueRunOutcome.DONE.value
            )
            .order_by("-started_at")
            .values("pk")[:1]
        )
        tickets = list(
            Ticket.objects.filter(resolved_at__isnull=False, created_at__gte=since)
            .select_related("agent_turn")
            .annotate(handoff_run=Subquery(latest_run))
            .filter(handoff_run__isnull=False)
            .order_by("-created_at")[: caps.max_cases]
        )
        ids = [t.id for t in tickets]
        runs = CueRun.objects.prefetch_related("resources", "cues").in_bulk(
            [t.handoff_run for t in tickets]
        )
        started = self.started(ids)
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
                resources=tuple(beliefs_of(runs[t.handoff_run], starts_allowed(t))),
                started=started[t.id],
                solved=t.reopened_count == 0,
            )
            for t in tickets
        ]


history = History()
