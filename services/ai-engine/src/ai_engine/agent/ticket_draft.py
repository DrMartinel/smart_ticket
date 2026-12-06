"""TicketDrafter: drafts the ticket a chat turn offers when the turn wrote none (ADR-0073)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from ai_engine.core.config import settings
from ai_engine.core.prompts import TICKET_DRAFT_PROMPT
from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import AllLLMDownError
from ai_engine.graph.agent_state import AgentEarlierTurn
from ai_engine.graph.nodes.agent.choose import TicketBody, TicketSubject, first_object

_LANGUAGES = {"vi": "Vietnamese", "en": "English"}


class TicketDraftError(Exception):
    """The model did not draft a ticket that could be offered."""


class TicketDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: TicketSubject
    body: TicketBody


class TicketDrafter:
    """Drafts a ticket from a conversation's masked messages and replies."""

    def draft(self, language: Literal["vi", "en"], turns: list[AgentEarlierTurn]) -> TicketDraft:
        """Raises `TicketDraftError` when the model fails or writes no valid draft."""
        try:
            result = clients.agent.complete(
                TICKET_DRAFT_PROMPT,
                self.prompt(language, turns),
                schema_name="ticket_draft",
                schema=TicketDraft.model_json_schema(),
                temperature=settings.agent_temperature,
            )
            return TicketDraft.model_validate(first_object(result.text))
        except (AllLLMDownError, ValueError, ValidationError) as failure:
            raise TicketDraftError(type(failure).__name__) from failure

    @staticmethod
    def prompt(language: Literal["vi", "en"], turns: list[AgentEarlierTurn]) -> str:
        """The language and the conversation, each message with its reply."""
        lines = [f"## Language\n{_LANGUAGES[language]}", "## Conversation"]
        for turn in turns:
            lines.append(f"Person: {turn.message_masked}")
            if turn.reply.strip():
                lines.append(f"Assistant: {turn.reply}")
        return "\n\n".join(lines)


ticket_drafter = TicketDrafter()
