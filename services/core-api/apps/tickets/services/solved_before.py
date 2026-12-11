"""The resolved tickets nearest a ticket, how each was resolved and whether it held (F20,
ADR-0076)."""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from django.conf import settings
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.core.errors import CodedError
from apps.itsm_mock.models import ExecutionState, RunbookExecution
from apps.lifecycle.domain.rules import FREE_TEXT_TYPES
from apps.lifecycle.models import TicketFieldValue
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.services.rollout import rollout
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.models import (
    CommentAuthorKind,
    CommentVisibility,
    Ticket,
    TicketComment,
    TicketEmbedding,
    TicketRating,
    TicketSimilarUse,
)

logger = logging.getLogger(__name__)


class SolvedBeforeState(StrEnum):
    """Whether the search ran, and what it found."""

    OK = "ok"
    NONE_FOUND = "none_found"
    NO_EMBEDDING = "no_embedding"
    SEARCH_FAILED = "search_failed"
    OFF = "off"


class SolvedBeforeBand(StrEnum):
    VERY_CLOSE = "very_close"
    RELATED = "related"


class SolvedBeforeRefusal(StrEnum):
    NOT_OFFERED = "solved_before_not_offered"


class SolvedBeforeError(CodedError):
    """A "This helped" press on a ticket the panel does not offer."""


@dataclass(frozen=True)
class Resolution:
    """How a source ticket was resolved, from its masked records."""

    reply: str = ""
    note: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    runbooks: list[str] = field(default_factory=list)
    cloud_changes: list[str] = field(default_factory=list)
    incident: str | None = None


@dataclass(frozen=True)
class Outcome:
    """Whether a source ticket's resolution held."""

    reopened: bool
    rating: int | None
    rated_low: bool


@dataclass(frozen=True)
class SolvedTicket:
    public_id: str
    subject_masked: str
    pii_level: str
    category: str | None
    team: str | None
    resolved_at: datetime
    similarity: float
    band: SolvedBeforeBand
    resolution: Resolution
    outcome: Outcome
    helped_by_me: bool


@dataclass(frozen=True)
class SolvedBeforeResult:
    state: SolvedBeforeState
    items: list[SolvedTicket] = field(default_factory=list)


@dataclass(frozen=True)
class Helped:
    source: str
    helped: bool


class SolvedBefore:
    """Lists a ticket's similar resolved tickets for one viewer, and records their presses."""

    def for_ticket(self, ticket: Ticket, viewer: User) -> SolvedBeforeResult:
        """The resolved tickets nearest `ticket` that `viewer` may read, or why there are none."""
        if not rollout.is_live(FlagBranch.SOLVED_BEFORE):
            return SolvedBeforeResult(SolvedBeforeState.OFF)
        near = TicketEmbedding.objects.filter(ticket=ticket).first()
        if near is None:
            return SolvedBeforeResult(SolvedBeforeState.NO_EMBEDDING)
        try:
            with transaction.atomic():
                sources = self.nearest(ticket, near, viewer)
        except DatabaseError:
            logger.exception("solved_before: search for %s failed", ticket.public_id)
            return SolvedBeforeResult(SolvedBeforeState.SEARCH_FAILED)
        if not sources:
            return SolvedBeforeResult(SolvedBeforeState.NONE_FOUND)
        return SolvedBeforeResult(SolvedBeforeState.OK, self.described(ticket, sources, viewer))

    def nearest(self, ticket: Ticket, near: TicketEmbedding, viewer: User) -> list[Ticket]:
        """The top resolved tickets by cosine that `viewer` reaches, leaving out `ticket`'s
        duplicates and its incident's tickets."""
        th = settings.THRESHOLDS.solved_before
        since = timezone.now() - timedelta(days=th.window_days)
        found = Ticket.objects.resolved_near(near, since, th.min_similarity).filter(
            Ticket.objects.reach(viewer)
        )
        found = (
            Ticket.objects.unheld(found, viewer)
            .exclude(pii_level=PIILevel.MASK_FAILED.value)
            .exclude(duplicate_of=ticket)
        )
        if ticket.duplicate_of_id is not None:
            found = found.exclude(pk=ticket.duplicate_of_id)
        if ticket.incident_id is not None:
            found = found.exclude(incident_id=ticket.incident_id)
        return list(found.select_related("team", "incident")[: th.max_shown])

    def described(self, ticket: Ticket, sources: list[Ticket], viewer: User) -> list[SolvedTicket]:
        """Each source with its resolution, its outcome and whether `viewer` pressed it."""
        th = settings.THRESHOLDS.solved_before
        resolutions = self.resolutions(sources, th.excerpt_chars)
        outcomes = self.outcomes(sources)
        pressed = TicketSimilarUse.objects.pressed_by(ticket, viewer)
        return [
            SolvedTicket(
                public_id=s.public_id,
                subject_masked=s.subject_masked,
                pii_level=s.pii_level,
                category=s.category,
                team=s.team.name if s.team else None,
                resolved_at=s.resolved_at,  # type: ignore[arg-type]
                similarity=round(s.similarity, 4),  # type: ignore[attr-defined]
                band=(
                    SolvedBeforeBand.VERY_CLOSE
                    if s.similarity >= th.close_similarity  # type: ignore[attr-defined]
                    else SolvedBeforeBand.RELATED
                ),
                resolution=resolutions[s.id],
                outcome=outcomes[s.id],
                helped_by_me=s.id in pressed,
            )
            for s in sources
        ]

    def resolutions(self, sources: list[Ticket], cut: int) -> dict[uuid.UUID, Resolution]:
        """How each source was resolved: its last public reply and internal note by staff up to
        its resolution, its free-text fields, its succeeded runbooks and its cloud changes."""
        ids = [s.id for s in sources]
        resolved_at = {s.id: s.resolved_at for s in sources}
        last: dict[tuple[uuid.UUID, str], str] = {}
        shown = (
            TicketComment.objects.filter(
                ticket_id__in=ids,
                author_kind=CommentAuthorKind.STAFF.value,
                hidden_for_review=False,
                discarded_at__isnull=True,
            )
            .exclude(pii_level=PIILevel.MASK_FAILED.value)
            .order_by("created_at")
        )
        for c in shown:
            at = resolved_at[c.ticket_id]
            if at is not None and c.created_at <= at:
                last[(c.ticket_id, c.visibility)] = c.body_masked[:cut]
        fields: dict[uuid.UUID, dict[str, str]] = defaultdict(dict)
        values = TicketFieldValue.objects.filter(
            ticket_id__in=ids, field__field_type__in=[t.value for t in FREE_TEXT_TYPES]
        ).select_related("field")
        for v in values:
            if isinstance(v.value, str) and v.value.strip():
                fields[v.ticket_id][v.field.name] = v.value[:cut]
        runbooks: dict[uuid.UUID, list[str]] = defaultdict(list)
        succeeded = RunbookExecution.objects.filter(
            ticket_id__in=ids, state=ExecutionState.SUCCEEDED.value
        ).select_related("runbook")
        for r in succeeded:
            runbooks[r.ticket_id].append(r.runbook.title if r.runbook else r.runbook_code)
        changes: dict[uuid.UUID, list[str]] = defaultdict(list)
        made = AuditLog.objects.filter(
            event="infra_change", ticket_id__in=ids, payload__outcome="done"
        ).order_by("occurred_at")
        for a in made:
            p = a.payload
            changes[a.ticket_id].append(  # type: ignore[index]
                f"{p.get('change')} {p.get('target_kind')} {p.get('target_id')}"
            )
        return {
            s.id: Resolution(
                reply=last.get((s.id, CommentVisibility.PUBLIC.value), ""),
                note=last.get((s.id, CommentVisibility.INTERNAL.value), ""),
                fields=fields[s.id],
                runbooks=runbooks[s.id],
                cloud_changes=changes[s.id],
                incident=s.incident.public_id if s.incident else None,
            )
            for s in sources
        }

    def outcomes(self, sources: list[Ticket]) -> dict[uuid.UUID, Outcome]:
        """Whether each source was reopened, and its latest resolution's rating."""
        low = settings.THRESHOLDS.requester.low_rating_at_most
        reopened_into = set(
            Ticket.objects.filter(reopened_from__in=sources).values_list(
                "reopened_from_id", flat=True
            )
        )
        scores = {
            (r.ticket_id, r.resolution_seq): r.score
            for r in TicketRating.objects.filter(ticket__in=sources)
        }
        outcomes = {}
        for s in sources:
            score = scores.get((s.id, s.resolution_seq))
            outcomes[s.id] = Outcome(
                reopened=s.reopened_count > 0 or s.id in reopened_into,
                rating=score,
                rated_low=score is not None and score <= low,
            )
        return outcomes

    def mark_helped(self, ticket: Ticket, source_id: str, person: User) -> Helped:
        """Records that the offered ticket `source_id` helped `person` with `ticket`."""
        offered = self.offered(ticket, source_id, person)
        TicketSimilarUse.objects.get_or_create(
            ticket=ticket,
            source=offered.source,
            person=person,
            defaults={"similarity": offered.similarity},
        )
        return Helped(source=source_id, helped=True)

    def unmark_helped(self, ticket: Ticket, source_id: str, person: User) -> Helped:
        """Removes `person`'s mark that `source_id` helped with `ticket`."""
        TicketSimilarUse.objects.filter(
            ticket=ticket, source__public_id=source_id, person=person
        ).delete()
        return Helped(source=source_id, helped=False)

    def offered(self, ticket: Ticket, source_id: str, person: User) -> _Offered:
        """The ticket `source_id` as the panel offers it to `person`, or a refusal."""
        result = self.for_ticket(ticket, person)
        for item in result.items:
            if item.public_id == source_id:
                return _Offered(Ticket.objects.get(public_id=source_id), item.similarity)
        raise SolvedBeforeError(422, SolvedBeforeRefusal.NOT_OFFERED)


@dataclass(frozen=True)
class _Offered:
    source: Ticket
    similarity: float


solved_before = SolvedBefore()
