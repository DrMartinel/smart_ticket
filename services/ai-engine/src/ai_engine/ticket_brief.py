"""TicketBriefer: writes the catch-up brief a staff member asks for on a ticket (F21, ADR-0077)."""

from __future__ import annotations

from pydantic import BaseModel, ValidationError

from ai_engine.agent.tools.projection import screened
from ai_engine.core.config import settings
from ai_engine.core.prompts import TICKET_BRIEF_PROMPT
from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import AllLLMDownError
from ai_engine.graph.nodes.agent.choose import first_object
from ai_engine.schemas import BriefItem, BriefLine, BriefRequest, BriefResponse


class TicketBriefError(Exception):
    """The model wrote no brief that could be read."""


class _Written(BaseModel):
    happened: list[BriefLine]
    tried: list[BriefLine]
    waiting: list[BriefLine]


class TicketBriefer:
    """Writes a brief from a ticket's masked record, the items the injection screen flags left out."""

    def brief(self, request: BriefRequest) -> BriefResponse:
        """Raises `TicketBriefError` when the model fails or writes no valid brief."""
        kept = [item for item in request.items if not self.flagged(item)]
        withheld = [item.ref for item in request.items if self.flagged(item)]
        if not kept:
            return BriefResponse(
                withheld_refs=withheld,
                prompt_version=settings.brief_prompt_version,
                model=clients.brief.model,
            )
        try:
            result = clients.brief.complete(
                TICKET_BRIEF_PROMPT,
                self.prompt(request, kept),
                schema_name="ticket_brief",
                schema=_Written.model_json_schema(),
                temperature=settings.brief_temperature,
            )
            written = _Written.model_validate(first_object(result.text))
        except (AllLLMDownError, ValueError, ValidationError) as failure:
            raise TicketBriefError(type(failure).__name__) from failure
        return BriefResponse(
            happened=written.happened,
            tried=written.tried,
            waiting=written.waiting,
            withheld_refs=withheld,
            prompt_version=settings.brief_prompt_version,
            model=result.model,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            cost_usd=result.cost_usd,
        )

    @staticmethod
    def flagged(item: BriefItem) -> bool:
        """Whether the injection screen finds anything in the item's text."""
        return screened(item.text)

    @staticmethod
    def prompt(request: BriefRequest, items: list[BriefItem]) -> str:
        """The section size, and the record, one item per paragraph with its ref."""
        lines = [f"## Lines per section\n{request.max_lines_per_section}", "## Record"]
        if request.truncated:
            lines.append("(Part of the middle of the record was left out.)")
        for item in items:
            lines.append(f"[{item.ref}] {item.at} · {item.author}\n{item.text}")
        return "\n\n".join(lines)


ticket_briefer = TicketBriefer()
