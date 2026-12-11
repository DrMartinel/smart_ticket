"""The reply draft a person asks for on a ticket: gathering what it reads, writing it, and linking
the reply sent from it (F22, ADR-0078)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from django.conf import settings
from django.utils import timezone

from apps.accounts.models import User
from apps.core.errors import CodedError
from apps.infra.domain.vocabulary import CueStatus
from apps.infra.models import CueRun
from apps.kb.services.drafts import KbError
from apps.kb.services.search import KbSearch
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.services.rollout import rollout
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.domain.reply_draft import DraftInput, Piece, edit_distance, keep_draft
from apps.tickets.models import (
    CommentAuthorKind,
    CommentVisibility,
    ReplyDraftState,
    ReplyDraftTarget,
    Ticket,
    TicketComment,
    TicketReplyDraft,
)
from apps.tickets.services.solved_before import SolvedBeforeState, solved_before
from infrastructure.ai_engine import AIEngineClient, AIEngineModelFailed, AIEngineUnavailable
from infrastructure.dtos import ReplyDraftRequest

logger = logging.getLogger(__name__)

ai_engine = AIEngineClient()

_SHOWN_CUES = (CueStatus.OK.value, CueStatus.CUT.value)


class ReplyDraftFailure(StrEnum):
    ENGINE_UNAVAILABLE = "reply_draft_unavailable"
    MODEL_FAILED = "reply_draft_model_failed"
    UNSUPPORTED = "reply_draft_unsupported"


class ReplyDraftRefusal(StrEnum):
    OFF = "reply_draft_off"
    RATE_LIMITED = "reply_draft_rate_limited"
    NOT_FOUND = "reply_draft_not_found"


class SourceCode(StrEnum):
    """Why a ticked source added nothing to a draft."""

    NONE_FOUND = "none_found"
    KB_UNAVAILABLE = "kb_unavailable"
    KB_REFUSED = "kb_refused"
    NO_CUES = "no_cues"


class ReplyDraftError(CodedError):
    """A draft request core-api refuses."""


class ReplyDrafts:
    """Writes a reply draft on a person's press, and links the comment sent from it."""

    def write(
        self, ticket: Ticket, person: User, target: ReplyDraftTarget, sources: Sequence[str]
    ) -> TicketReplyDraft:
        """Asks ai-engine for a draft from the ticket's thread and the ticked `sources`, and stores
        its kept lines or the failure with its code."""
        from apps.tickets.services.comments import comments

        if not rollout.is_live(FlagBranch.REPLY_DRAFTING):
            raise ReplyDraftError(409, ReplyDraftRefusal.OFF, "reply drafting is off")
        comments.check_by_staff(
            ticket, person, visibility=CommentVisibility.PUBLIC, expected_version=None
        )
        th = settings.THRESHOLDS.reply_draft
        hour_ago = timezone.now() - timedelta(hours=1)
        if TicketReplyDraft.objects.written_since(ticket, person, hour_ago) >= (
            th.max_per_person_per_hour
        ):
            raise ReplyDraftError(
                429, ReplyDraftRefusal.RATE_LIMITED, "too many drafts on this ticket this hour"
            )
        ticked = list(dict.fromkeys(sources))
        notes: list[dict[str, Any]] = []
        extra: list[Piece] = []
        for source in ticked:
            pieces, code = self.gather(source, ticket, person)
            extra.extend(pieces)
            notes.append({"source": source, "read": len(pieces), "code": code})
        sent = DraftInput.of(
            self.thread(ticket),
            extra,
            max_items=th.max_input_items,
            head_items=th.head_items,
            max_chars=th.max_item_chars,
        )
        row = TicketReplyDraft(
            ticket=ticket,
            requested_by=person,
            target=target.value,
            sources=notes,
            item_count=len(sent.items),
            truncated=sent.truncated,
        )
        if not sent.items:
            row.state, row.failure_code = (
                ReplyDraftState.FAILED.value,
                ReplyDraftFailure.UNSUPPORTED.value,
            )
            row.save()
            return row
        try:
            response = ai_engine.reply_draft(
                ReplyDraftRequest(
                    target=target.value,
                    items=sent.items,
                    max_statements=th.max_statements,
                    max_questions=th.max_questions,
                    truncated=sent.truncated,
                )
            )
        except AIEngineUnavailable as failure:
            code = (
                ReplyDraftFailure.MODEL_FAILED
                if isinstance(failure, AIEngineModelFailed)
                else ReplyDraftFailure.ENGINE_UNAVAILABLE
            )
            logger.warning("reply draft for %s failed: %s", ticket.public_id, code.value)
            row.state, row.failure_code = ReplyDraftState.FAILED.value, code.value
            row.save()
            return row
        kept = keep_draft(
            response,
            sent,
            max_statements=th.max_statements,
            max_questions=th.max_questions,
            max_chars=th.max_line_chars,
        )
        row.withheld_count = len(set(response.withheld_refs))
        row.dropped_count = kept.dropped
        row.prompt_version = response.prompt_version
        row.model = response.model
        row.tokens_in, row.tokens_out = response.tokens_in, response.tokens_out
        row.cost_usd = Decimal(str(response.cost_usd))
        if kept.is_empty():
            row.state, row.failure_code = (
                ReplyDraftState.FAILED.value,
                ReplyDraftFailure.UNSUPPORTED.value,
            )
        else:
            row.state = ReplyDraftState.READY.value
            row.proposed_statements = kept.statements
            row.proposed_questions = kept.questions
            row.offered_text = kept.text()
        row.save()
        return row

    def get(self, ticket: Ticket, draft_id: uuid.UUID, person: User) -> TicketReplyDraft:
        """One of `person`'s drafts on `ticket`."""
        draft = TicketReplyDraft.objects.filter(
            id=draft_id, ticket=ticket, requested_by=person
        ).first()
        if draft is None:
            raise ReplyDraftError(404, ReplyDraftRefusal.NOT_FOUND, "no such draft")
        return draft

    def link(self, draft_id: uuid.UUID, comment: TicketComment, person: User) -> None:
        """Records `comment` as sent from the draft and how far it moved from it, when the draft
        may still take it; else records nothing."""
        since = timezone.now() - timedelta(
            minutes=settings.THRESHOLDS.reply_draft.link_window_minutes
        )
        draft = TicketReplyDraft.objects.linkable(draft_id, comment.ticket, person, since)
        if draft is None:
            return
        draft.sent_comment = comment
        draft.edit_distance = edit_distance(draft.offered_text, comment.body_masked)
        draft.save(update_fields=["sent_comment", "edit_distance"])

    def gather(self, source: str, ticket: Ticket, person: User) -> tuple[list[Piece], str]:
        """The pieces a ticked source adds, and the code when it adds none."""
        if source == "kb":
            return self.kb(ticket)
        if source == "cues":
            return self.cues(ticket)
        return self.similar(ticket, person)

    @staticmethod
    def kb(ticket: Ticket) -> tuple[list[Piece], str]:
        """Passages of authorized pages Jev chose at or above the answering bar for the ticket's
        masked text."""
        if ticket.pii_level == PIILevel.MASK_FAILED.value:
            return [], SourceCode.KB_REFUSED.value
        try:
            results = KbSearch().run_masked(
                f"{ticket.subject_masked}\n\n{ticket.body_masked}", PIILevel(ticket.pii_level)
            )
        except KbError as refused:
            code = SourceCode.KB_UNAVAILABLE if refused.status == 424 else SourceCode.KB_REFUSED
            return [], code.value
        bar = settings.THRESHOLDS.retrieval.min_rerank_confidence
        chosen = [r for r in results if r.score >= bar][
            : settings.THRESHOLDS.reply_draft.max_kb_passages
        ]
        pieces = [Piece(kind="kb", id=r.slug, label=r.title, text=r.passage) for r in chosen]
        return pieces, "" if pieces else SourceCode.NONE_FOUND.value

    @staticmethod
    def cues(ticket: Ticket) -> tuple[list[Piece], str]:
        """The latest cue run's answered cues, as code wrote them."""
        run = CueRun.objects.recheckable(ticket.id)
        if run is None:
            return [], SourceCode.NO_CUES.value
        shown = run.cues.filter(status__in=_SHOWN_CUES).order_by("seq")
        pieces = [
            Piece(kind="cue", id=str(c.id), label=c.template, text=c.summary)
            for c in shown[: settings.THRESHOLDS.reply_draft.max_cues]
        ]
        return pieces, "" if pieces else SourceCode.NO_CUES.value

    @staticmethod
    def similar(ticket: Ticket, person: User) -> tuple[list[Piece], str]:
        """F22's view of F20: the similar tickets `person` may read, as their masked resolution and
        outcome."""
        found = solved_before.for_ticket(ticket, person)
        if found.state is not SolvedBeforeState.OK:
            return [], found.state.value
        pieces: list[Piece] = []
        for item in found.items[: settings.THRESHOLDS.reply_draft.max_similar]:
            r, o = item.resolution, item.outcome
            parts = [
                f"Reply to its requester: {r.reply}" if r.reply else "",
                f"Staff note: {r.note}" if r.note else "",
                f"Runbooks run: {', '.join(r.runbooks)}" if r.runbooks else "",
                f"Cloud changes: {', '.join(r.cloud_changes)}" if r.cloud_changes else "",
                "It was reopened afterwards." if o.reopened else "",
                "Its requester rated the resolution low." if o.rated_low else "",
            ]
            text = "\n".join(p for p in parts if p)
            if text:
                pieces.append(
                    Piece(
                        kind="similar",
                        id=item.public_id,
                        label=f"resolved {item.resolved_at:%Y-%m-%d}, {item.band.value}",
                        text=text,
                    )
                )
        return pieces, "" if pieces else SourceCode.NONE_FOUND.value

    @staticmethod
    def thread(ticket: Ticket) -> list[Piece]:
        """The ticket and its visible comments, masked, as the draft reads them."""
        pieces: list[Piece] = []
        if ticket.pii_level != PIILevel.MASK_FAILED.value:
            pieces.append(
                Piece(
                    kind="ticket",
                    id=ticket.public_id,
                    label="the requester",
                    text=f"{ticket.subject_masked}\n\n{ticket.body_masked}",
                    at=ticket.created_at,
                )
            )
        shown = (
            TicketComment.objects.filter(
                ticket=ticket, hidden_for_review=False, discarded_at__isnull=True
            )
            .exclude(pii_level=PIILevel.MASK_FAILED.value)
            .exclude(author_kind=CommentAuthorKind.SYSTEM.value)
            .select_related("author")
        )
        for c in shown:
            if c.author_kind == CommentAuthorKind.REQUESTER.value:
                label = "the requester"
            elif c.visibility == CommentVisibility.INTERNAL.value:
                label = "staff, internal note"
            else:
                label = "staff, reply to the requester"
            pieces.append(
                Piece(
                    kind="comment",
                    id=str(c.id),
                    label=f"{label} · {c.created_at:%Y-%m-%d %H:%M}",
                    text=c.body_masked,
                    at=c.created_at,
                )
            )
        return pieces


reply_drafts = ReplyDrafts()
