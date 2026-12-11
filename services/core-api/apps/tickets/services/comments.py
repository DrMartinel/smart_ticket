"""Comments on a ticket: masked inline before they are stored, their PII quarantined, and a comment
whose masking failed held back from staff for a review (F3, BR-F3-06)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from enum import StrEnum
from typing import TYPE_CHECKING

from asgiref.sync import async_to_sync
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.core.errors import CodedError
from apps.lifecycle.domain.vocabulary import TRIAGE_STATUSES, Stage
from apps.notifications.services.notifier import Notice, notifier
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.notifications.services.ticket_events import ticket_events
from apps.tickets.models import (
    WAITING_ON_REQUESTER,
    CommentAuthorKind,
    CommentVisibility,
    PiiQuarantine,
    Ticket,
    TicketComment,
)
from apps.tickets.utils.crypto import build_quarantine_entries
from apps.tickets.domain.masking import MaskedReply, mask_reply
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.domain.router import ReviewQueue

if TYPE_CHECKING:
    from apps.incidents.models import IncidentBroadcast

# Attempts at masking a comment whose placeholders another comment took meanwhile.
_MASK_ATTEMPTS = 3


# The status a person moves a ticket into to wait for its requester (F1, BR-F1-07).


class CommentRefusal(StrEnum):
    NOT_A_COMMENT_REVIEW = "not_a_comment_review"
    REVIEW_CLOSED = "review_closed"
    TICKET_IN_TRIAGE = "ticket_in_triage"
    TICKET_IN_REVIEW = "ticket_in_review"
    MOVE_NOT_DONE = "move_not_done"
    VERSION_CONFLICT = "version_conflict"
    REPLY_HELD = "reply_held"
    NO_WAITING_STATUS = "no_waiting_status"


class CommentError(CodedError):
    """A comment request core-api refuses."""


class CommentReviewChoice(StrEnum):
    SHOW = "show"
    DISCARD = "discard"


class Comments:
    """Adds comments and decides on the ones whose masking failed."""

    def add(
        self,
        ticket: Ticket,
        text: str,
        *,
        author: User | None,
        kind: CommentAuthorKind,
        visibility: CommentVisibility,
    ) -> TicketComment:
        """Masks `text` with both tiers and stores it; updates the caller's `ticket` PII fields."""
        for _ in range(_MASK_ATTEMPTS):
            masked = self.mask(ticket, text)
            with transaction.atomic():
                locked = Ticket.objects.select_for_update().get(pk=ticket.pk)
                if set(masked.placeholder_map) & set(locked.pii_map):
                    ticket.pii_map = locked.pii_map
                    continue
                comment = self.store(
                    locked, masked, author=author, kind=kind, visibility=visibility
                )
            ticket.pii_map, ticket.pii_level = locked.pii_map, locked.pii_level
            return comment
        raise RuntimeError(f"comment placeholders on {ticket.public_id} kept colliding")

    def mask(self, ticket: Ticket, text: str, taken: Sequence[str] = ()) -> MaskedReply:
        """The comment masked like a ticket, numbering placeholders past the ticket's and
        `taken`."""
        return async_to_sync(mask_reply)(
            text, settings.THRESHOLDS.masking.ner_max_share, [*ticket.pii_map, *taken]
        )

    def store(
        self,
        locked: Ticket,
        masked: MaskedReply,
        *,
        author: User | None,
        kind: CommentAuthorKind,
        visibility: CommentVisibility,
    ) -> TicketComment:
        """Writes a masked comment on a locked ticket, with its quarantine rows, review item and
        alert."""
        from apps.review.models import ReviewItem

        hidden = masked.pii_level is PIILevel.MASK_FAILED
        comment = TicketComment.objects.create(
            ticket=locked,
            author=author,
            author_kind=kind.value,
            visibility=visibility.value,
            body_masked=masked.text_masked,
            pii_level=masked.pii_level.value,
            hidden_for_review=hidden,
        )
        self.keep_pii(locked, masked)
        if hidden:
            ReviewItem.objects.create(
                ticket=locked, comment=comment, queue=ReviewQueue.MASK_FAILED.value, priority=1
            )
        AuditLog.objects.record(
            "ticket_comment_added",
            actor_type="human" if author else "system",
            actor_id=author.id if author else None,
            ticket_id=locked.id,
            payload={
                "ticket_public_id": locked.public_id,
                "comment": str(comment.id),
                "author_kind": kind.value,
                "visibility": visibility.value,
                "pii_level": masked.pii_level.value,
                "hidden_for_review": hidden,
            },
        )
        if masked.pii_level is PIILevel.CRITICAL:
            self.alert(locked, author, "credential_in_comment", str(comment.id))
        return comment

    def keep_pii(self, locked: Ticket, masked: MaskedReply) -> None:
        """Quarantines the text's raw values and raises the ticket's PII level to match."""
        quarantine = build_quarantine_entries(masked.placeholder_map)
        PiiQuarantine.objects.store(locked, quarantine)
        locked.pii_map = {**locked.pii_map, **{ph: str(e.ref) for ph, e in quarantine.items()}}
        locked.pii_level = PIILevel(locked.pii_level).worse(masked.pii_level).value
        locked.save(update_fields=["pii_map", "pii_level"])

    def alert(self, ticket: Ticket, author: User | None, reason: str, detail: str) -> None:
        """Raises a `credential_in_reply` security alert for a credential in requester or staff
        text (F8)."""
        from apps.security.services.alerts import security_alerts
        from apps.security.domain.vocabulary import AlertKind

        security_alerts.raise_(
            AlertKind.CREDENTIAL_IN_REPLY,
            actor_type="human" if author else "system",
            actor_id=author.id if author else None,
            ticket=ticket,
            subject_user=author,
            reason=reason,
            payload={"ticket_public_id": ticket.public_id},
            detail=f"{ticket.public_id}: {reason} ({detail})",
        )

    def system(
        self,
        ticket: Ticket,
        text: str,
        broadcast: IncidentBroadcast | None = None,
        visibility: CommentVisibility = CommentVisibility.PUBLIC,
    ) -> TicketComment:
        """A comment the system writes, from fixed or already masked text."""
        comment = TicketComment.objects.create(
            ticket=ticket,
            author=None,
            author_kind=CommentAuthorKind.SYSTEM.value,
            visibility=visibility.value,
            body_masked=text,
            pii_level=PIILevel.ROUTINE.value,
            broadcast=broadcast,
        )
        AuditLog.objects.record(
            "ticket_comment_added",
            actor_type="system",
            ticket_id=ticket.id,
            payload={
                "ticket_public_id": ticket.public_id,
                "comment": str(comment.id),
                "author_kind": CommentAuthorKind.SYSTEM.value,
                "visibility": visibility.value,
                "pii_level": PIILevel.ROUTINE.value,
                "hidden_for_review": False,
            },
        )
        return comment

    # ── staff ──

    def by_staff(
        self,
        ticket: Ticket,
        actor: User,
        text: str,
        *,
        visibility: CommentVisibility,
        move_to_waiting: bool,
        expected_version: int | None,
        reply_draft_id: uuid.UUID | None = None,
    ) -> TicketComment:
        """A public comment or internal note from staff, optionally moving the ticket to
        `waiting_on_requester` in the same action (UC-F3-06); a held comment moves nothing."""
        from apps.lifecycle.models import Workflow
        from apps.lifecycle.services.engine import lifecycle

        self.check_by_staff(ticket, actor, visibility=visibility, expected_version=expected_version)
        masked = self.mask(ticket, text)
        with transaction.atomic():
            if move_to_waiting and masked.pii_level is not PIILevel.MASK_FAILED:
                waiting = (
                    Workflow.objects.of_ticket(ticket)
                    .statuses.filter(key=WAITING_ON_REQUESTER)
                    .first()
                )
                if waiting is None:
                    raise CommentError(
                        409, CommentRefusal.NO_WAITING_STATUS, "the workflow has no such status"
                    )
                lifecycle.move(
                    ticket.id,
                    waiting.id,
                    actor=actor,
                    force=False,
                    expected_version=expected_version,
                )
            return self.store_by_staff(
                ticket.pk, masked, actor, visibility=visibility, reply_draft_id=reply_draft_id
            )

    def check_by_staff(
        self,
        ticket: Ticket,
        actor: User,
        *,
        visibility: CommentVisibility,
        expected_version: int | None,
    ) -> None:
        """Refuses a staff comment the ticket doesn't take now: a public reply waits for review."""
        from apps.teams.services.assignment import assignment

        assignment.check_category_scope(actor, ticket)
        if ticket.status in TRIAGE_STATUSES:
            raise CommentError(
                409, CommentRefusal.TICKET_IN_TRIAGE, "the ticket is still with triage"
            )
        if visibility is CommentVisibility.PUBLIC and ticket.stage() is Stage.REVIEW:
            raise CommentError(
                409, CommentRefusal.TICKET_IN_REVIEW, "the ticket is still in review"
            )
        if expected_version is not None and ticket.version != expected_version:
            raise CommentError(
                409,
                CommentRefusal.VERSION_CONFLICT,
                f"the ticket is at version {ticket.version}, not {expected_version}",
            )

    def store_by_staff(
        self,
        ticket_id: uuid.UUID,
        masked: MaskedReply,
        actor: User,
        *,
        visibility: CommentVisibility,
        reply_draft_id: uuid.UUID | None = None,
    ) -> TicketComment:
        """Stores a masked staff comment and tells the people it is for; a shown public reply
        links to the reply draft it was written from, when it still may (F22)."""
        from apps.sla.services.clocks import sla_clocks
        from apps.tickets.services.reply_drafts import reply_drafts

        with transaction.atomic():
            locked = Ticket.objects.select_for_update().get(pk=ticket_id)
            comment = self.store(
                locked, masked, author=actor, kind=CommentAuthorKind.STAFF, visibility=visibility
            )
            if visibility is CommentVisibility.PUBLIC and not comment.hidden_for_review:
                sla_clocks.responded(locked, actor)
                if reply_draft_id is not None:
                    reply_drafts.link(reply_draft_id, comment, actor)
            self.announce(locked, comment, actor)
        return comment

    # ── a reviewer on a comment whose masking failed ──

    def review(
        self, item_id: uuid.UUID, reviewer: User, choice: CommentReviewChoice
    ) -> TicketComment:
        """Shows the comment to staff or discards it, and resolves its review item (UC-F3-03 3y)."""
        from apps.review.models import ReviewItem
        from apps.sla.services.clocks import sla_clocks

        with transaction.atomic():
            item = (
                ReviewItem.objects.select_for_update(of=("self",))
                .select_related("comment")
                .get(id=item_id)
            )
            comment = item.comment
            if comment is None:
                raise CommentError(
                    422, CommentRefusal.NOT_A_COMMENT_REVIEW, "this review item is not a comment"
                )
            if not item.is_open:
                raise CommentError(409, CommentRefusal.REVIEW_CLOSED, "already decided")
            if choice is CommentReviewChoice.SHOW:
                comment.hidden_for_review = False
            else:
                comment.discarded_at = timezone.now()
            comment.save(update_fields=["hidden_for_review", "discarded_at"])
            item.state = "resolved"
            item.save(update_fields=["state"])
            AuditLog.objects.record(
                "comment_review_decided",
                actor_type="human",
                actor_id=reviewer.id,
                ticket_id=item.ticket_id,
                payload={"comment": str(comment.id), "choice": choice.value},
            )
            if choice is CommentReviewChoice.SHOW:
                if (
                    comment.author is not None
                    and comment.author_kind == CommentAuthorKind.STAFF.value
                    and comment.visibility == CommentVisibility.PUBLIC.value
                ):
                    sla_clocks.responded(item.ticket, comment.author)
                self.announce(item.ticket, comment, reviewer)
        return comment

    def announce(self, ticket: Ticket, comment: TicketComment, actor: User | None) -> None:
        """Tells the other side about a visible public comment, and subscribers about a visible
        staff internal note."""
        if comment.hidden_for_review:
            return
        if comment.visibility == CommentVisibility.INTERNAL.value:
            if comment.author_kind == CommentAuthorKind.STAFF.value:
                ticket_events.internal_note(ticket, comment)
            return
        if comment.visibility != CommentVisibility.PUBLIC.value:
            return
        if comment.author_kind == CommentAuthorKind.REQUESTER.value:
            event = NotificationEvent.TICKET_REQUESTER_REPLIED
        elif comment.author_kind == CommentAuthorKind.STAFF.value:
            event = NotificationEvent.TICKET_PUBLIC_COMMENT
        else:
            return
        author = comment.author
        notifier.emit(
            event,
            ticket,
            Notice(
                actor=author.username if author else (actor.username if actor else "system"),
                message=comment.body_masked,
                data={"comment": str(comment.id)},
            ),
            event_id=uuid.uuid5(uuid.NAMESPACE_URL, f"comment:{comment.id}"),
        )


# --- the comments service ---

comments = Comments()
