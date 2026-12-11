"""The catch-up brief a person asks for on a ticket: writing it, reusing it, and its feedback (F21,
ADR-0077)."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from django.conf import settings

from apps.accounts.models import User
from apps.core.errors import CodedError
from apps.events.models import DomainEvent
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.services.rollout import rollout
from apps.tickets.domain.brief import (
    ALLOWED_EVENTS,
    REQUESTER,
    BriefInput,
    Entry,
    event_text,
    keep_lines,
)
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.models import (
    BriefState,
    CommentAuthorKind,
    CommentVisibility,
    Ticket,
    TicketBrief,
    TicketBriefFeedback,
    TicketComment,
)
from infrastructure.ai_engine import AIEngineClient, AIEngineModelFailed, AIEngineUnavailable
from infrastructure.dtos import BriefRequest

logger = logging.getLogger(__name__)

ai_engine = AIEngineClient()

_HIGHLIGHTING = ("ticket.reassigned", "ticket.reopened", "ticket.escalated")


class BriefCardState(StrEnum):
    """What the card shows."""

    OK = "ok"
    NONE = "none"
    FAILED = "failed"
    TOO_FEW_ITEMS = "too_few_items"
    OFF = "off"


class BriefFailure(StrEnum):
    ENGINE_UNAVAILABLE = "brief_engine_unavailable"
    MODEL_FAILED = "brief_model_failed"
    UNSUPPORTED = "brief_unsupported"


class BriefRefusal(StrEnum):
    NOT_CURRENT = "brief_not_current"


class BriefError(CodedError):
    """Feedback on a brief that is not the ticket's current one."""


@dataclass(frozen=True)
class BriefView:
    """The card's state, the brief it shows, and what the viewer and the record add to it."""

    state: BriefCardState
    brief: TicketBrief | None = None
    failure_code: str = ""
    stale: bool = False
    highlighted: bool = False
    items_available: int = 0
    my_feedback: bool | None = None


class CatchUpBriefs:
    """Writes a ticket's brief on a person's press and shows the latest one."""

    def latest(self, ticket: Ticket, viewer: User) -> BriefView:
        """The ticket's current brief, or why there is none, for `viewer`."""
        if not rollout.is_live(FlagBranch.CATCH_UP_BRIEF):
            return BriefView(BriefCardState.OFF)
        return self.view(ticket, viewer, self.record(ticket))

    def press(self, ticket: Ticket, person: User) -> BriefView:
        """Writes a brief unless the current one already covers the ticket's newest item."""
        if not rollout.is_live(FlagBranch.CATCH_UP_BRIEF):
            return BriefView(BriefCardState.OFF)
        record = self.record(ticket)
        th = settings.THRESHOLDS.brief
        if len(record) < th.min_items:
            return BriefView(BriefCardState.TOO_FEW_ITEMS, items_available=len(record))
        sent = BriefInput.of(
            record,
            max_items=th.max_input_items,
            head_items=th.head_items,
            max_chars=th.max_item_chars,
        )
        current = TicketBrief.objects.current_for(ticket)
        if current is None or not current.covers(sent.through_ref):
            self.write(ticket, person, sent)
        return self.view(ticket, person, record)

    def feedback(
        self, ticket: Ticket, brief_id: uuid.UUID, person: User, accurate: bool | None
    ) -> BriefView:
        """Records `person`'s mark on the ticket's current brief, or removes it with None."""
        current = TicketBrief.objects.current_for(ticket)
        if current is None or current.id != brief_id:
            raise BriefError(422, BriefRefusal.NOT_CURRENT)
        if accurate is None:
            TicketBriefFeedback.objects.filter(brief=current, person=person).delete()
        else:
            TicketBriefFeedback.objects.update_or_create(
                brief=current, person=person, defaults={"accurate": accurate}
            )
        return self.latest(ticket, person)

    def write(self, ticket: Ticket, person: User, sent: BriefInput) -> TicketBrief:
        """Asks ai-engine and stores the brief's kept lines, or the failure with its code."""
        th = settings.THRESHOLDS.brief
        row = TicketBrief(
            ticket=ticket,
            requested_by=person,
            through_ref=sent.through_ref,
            item_count=len(sent.items),
            truncated=sent.truncated,
        )
        try:
            response = ai_engine.brief(
                BriefRequest(
                    items=sent.items,
                    max_lines_per_section=th.max_lines_per_section,
                    truncated=sent.truncated,
                )
            )
        except AIEngineUnavailable as failure:
            code = (
                BriefFailure.MODEL_FAILED
                if isinstance(failure, AIEngineModelFailed)
                else BriefFailure.ENGINE_UNAVAILABLE
            )
            logger.warning("brief for %s failed: %s", ticket.public_id, code.value)
            row.state, row.failure_code = BriefState.FAILED.value, code.value
            row.save()
            return row
        kept = keep_lines(
            response, sent, max_lines=th.max_lines_per_section, max_chars=th.max_line_chars
        )
        row.withheld_count = len(set(response.withheld_refs))
        row.dropped_line_count = kept.dropped
        row.prompt_version = response.prompt_version
        row.model = response.model
        row.tokens_in, row.tokens_out = response.tokens_in, response.tokens_out
        row.cost_usd = Decimal(str(response.cost_usd))
        if kept.is_empty():
            row.state, row.failure_code = BriefState.FAILED.value, BriefFailure.UNSUPPORTED.value
        else:
            row.state = BriefState.OK.value
            row.proposed_happened = kept.sections["happened"]
            row.proposed_tried = kept.sections["tried"]
            row.proposed_waiting = kept.sections["waiting"]
        row.save()
        return row

    def view(self, ticket: Ticket, viewer: User, record: list[Entry]) -> BriefView:
        """The card for `viewer` from the stored briefs and the record as it stands."""
        current = TicketBrief.objects.current_for(ticket)
        latest = TicketBrief.objects.latest_for(ticket)
        if current is None and len(record) < settings.THRESHOLDS.brief.min_items:
            return BriefView(BriefCardState.TOO_FEW_ITEMS, items_available=len(record))
        failed = latest is not None and latest.state == BriefState.FAILED.value
        mine = (
            TicketBriefFeedback.objects.filter(brief=current, person=viewer).first()
            if current is not None
            else None
        )
        newest = max(record, key=lambda e: e.at).key if record else ""
        return BriefView(
            state=(
                BriefCardState.FAILED
                if failed
                else BriefCardState.OK
                if current is not None
                else BriefCardState.NONE
            ),
            brief=current,
            failure_code=latest.failure_code if failed and latest is not None else "",
            stale=current is not None and current.through_ref != newest,
            highlighted=self.highlighted(ticket, current, len(record)),
            items_available=len(record),
            my_feedback=None if mine is None else mine.accurate,
        )

    @staticmethod
    def highlighted(ticket: Ticket, current: TicketBrief | None, items: int) -> bool:
        """Whether the ticket was reassigned, reopened or escalated since its brief, or is long and
        has none."""
        events = DomainEvent.objects.filter(ticket=ticket, name__in=_HIGHLIGHTING)
        if current is not None:
            events = events.filter(occurred_at__gt=current.created_at)
        elif items >= settings.THRESHOLDS.brief.long_thread_items:
            return True
        return events.exists()

    @staticmethod
    def record(ticket: Ticket) -> list[Entry]:
        """The ticket, its visible comments and its allowlisted events, as the brief reads them."""
        requester = ticket.reporter.username

        def who(username: str) -> str:
            return REQUESTER if username == requester else username

        record: list[Entry] = []
        if ticket.pii_level != PIILevel.MASK_FAILED.value:
            record.append(
                Entry(
                    kind="ticket",
                    id=ticket.public_id,
                    at=ticket.created_at,
                    author=REQUESTER,
                    text=f"{ticket.subject_masked}\n\n{ticket.body_masked}",
                )
            )
        comments = (
            TicketComment.objects.filter(
                ticket=ticket, hidden_for_review=False, discarded_at__isnull=True
            )
            .exclude(pii_level=PIILevel.MASK_FAILED.value)
            .select_related("author")
        )
        for c in comments:
            if c.author_kind == CommentAuthorKind.REQUESTER.value:
                author = REQUESTER
            elif c.author_kind == CommentAuthorKind.SYSTEM.value:
                author = "system"
            else:
                kind = (
                    "internal note"
                    if c.visibility == CommentVisibility.INTERNAL.value
                    else "reply to the requester"
                )
                author = f"staff {c.author.username if c.author else 'unknown'} ({kind})"
            record.append(
                Entry(
                    kind="comment", id=str(c.id), at=c.created_at, author=author, text=c.body_masked
                )
            )
        events = DomainEvent.objects.filter(ticket=ticket, name__in=ALLOWED_EVENTS)
        for e in events:
            text = event_text(e.name, e.data, who)
            if text is not None:
                record.append(
                    Entry(kind="event", id=str(e.id), at=e.occurred_at, author="system", text=text)
                )
        return record


catch_up = CatchUpBriefs()
