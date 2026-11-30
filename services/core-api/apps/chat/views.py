"""The requester's chat ticket view: polling a chat ticket's state. It sees only the caller's own
chat tickets."""

from __future__ import annotations

from ninja import Router
from ninja.errors import HttpError

from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import AgentTier, AuthedRequest, SessionAuth, require
from apps.chat.response_schema import ChatTurnOut
from apps.chat.services.turns import chat_turn
from apps.tickets.models import Ticket, TicketSource

router = Router(tags=["chat"])


@router.get("/tickets/{public_id}", auth=SessionAuth(), response=ChatTurnOut)
@require(Permission.REQUESTER_CHAT, agent=AgentTier.NONE)
def turn(request: AuthedRequest, public_id: str) -> ChatTurnOut:
    # Someone else's ticket is a 404, not a 403: it does not say it exists.
    ticket = (
        Ticket.objects.filter(
            reporter=request.auth.user, source=TicketSource.CHAT.value, public_id=public_id
        )
        .select_related("workflow_status")
        .first()
    )
    if ticket is None:
        raise HttpError(404, "conversation not found")
    return chat_turn(ticket)
