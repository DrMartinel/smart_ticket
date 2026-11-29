"""Request bodies for the agent's routes (F15 §h.2)."""

from __future__ import annotations

import uuid

from ninja import Schema
from pydantic import ConfigDict, Field, model_validator

from apps.agent.models import AgentSurface
from apps.tickets.request_schema import TicketBody, TicketIn, TicketSubject


class AgentTurnIn(Schema):
    """One message to the agent."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    message: str = Field(min_length=1, max_length=4_000)
    surface: AgentSurface
    # The conversation the message continues; none starts a new one.
    conversation_id: uuid.UUID | None = None


class AgentTicketIn(Schema):
    """The subject and body the person sends with a turn's ticket, or neither for the ticket as
    offered (ADR-0059)."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    subject: TicketSubject | None = None
    body: TicketBody | None = None

    @model_validator(mode="after")
    def both_or_neither(self) -> AgentTicketIn:
        if (self.subject is None) != (self.body is None):
            raise ValueError("send both a subject and a body, or neither")
        return self

    def ticket_in(self) -> TicketIn | None:
        """The ticket as the person sent it; none for the ticket as offered."""
        if self.subject is None or self.body is None:
            return None
        return TicketIn(subject=self.subject, body=self.body)


class AgentConversationsDeleteIn(Schema):
    """Conversations to remove in one call."""

    model_config = ConfigDict(extra="forbid")

    conversation_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
