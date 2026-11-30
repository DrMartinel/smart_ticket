"""What a requester sees of a chat ticket, read off what the pipeline already did."""

from __future__ import annotations

from apps.chat.response_schema import ChatState, ChatTurnOut
from apps.incidents.response_schema import IncidentBannerOut
from apps.lifecycle.domain.vocabulary import PipelineStatus
from apps.tickets.models import Ticket

# How much of the question becomes the ticket's subject: a reviewer's
# one-line summary, not a limit on what is asked (the body keeps it all).
_SUBJECT_CHARS = 120


def subject_of(message: str) -> str:
    """The message on one line, cut to a ticket subject's length."""
    words = " ".join(message.split())
    return words if len(words) <= _SUBJECT_CHARS else words[: _SUBJECT_CHARS - 1] + "…"


def chat_turn(ticket: Ticket) -> ChatTurnOut:
    """The requester's view of one chat ticket."""
    return ChatTurnOut(
        public_id=ticket.public_id,
        question_masked=ticket.body_masked,
        state=(
            ChatState.THINKING
            if ticket.status == PipelineStatus.NEW.value
            else ChatState.WITH_SUPPORT
        ),
        created_at=ticket.created_at,
        status_name=_support_status_name(ticket),
        resolved=ticket.resolved_at is not None,
        conversation_id=ticket.conversation_id,
        incident=IncidentBannerOut.of(ticket),
    )


def _support_status_name(ticket: Ticket) -> str | None:
    """The status a person moved the ticket into; none for the pipeline's own statuses."""
    status = ticket.workflow_status
    return status.name if status is not None and not status.is_pipeline else None
