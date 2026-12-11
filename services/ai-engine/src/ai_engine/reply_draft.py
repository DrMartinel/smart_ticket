"""ReplyDrafter: writes the reply draft a staff member asks for on a ticket (F22, ADR-0078)."""

from __future__ import annotations

from pydantic import BaseModel, ValidationError

from ai_engine.agent.tools.projection import screened
from ai_engine.core.config import settings
from ai_engine.core.prompts import REPLY_DRAFT_PROMPT
from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import AllLLMDownError
from ai_engine.graph.nodes.agent.choose import first_object
from ai_engine.schemas import (
    ReplyDraftItem,
    ReplyDraftLine,
    ReplyDraftRequest,
    ReplyDraftResponse,
)


class ReplyDraftError(Exception):
    """The model wrote no draft that could be read."""


class _Written(BaseModel):
    statements: list[ReplyDraftLine]
    questions: list[ReplyDraftLine]


_TARGETS = {
    "reply": "A reply to the requester while the ticket is being worked on.",
    "resolve": "The message that goes to the requester with resolving the ticket.",
}


class ReplyDrafter:
    """Writes a draft from the items core-api sent, the items the injection screen flags left out."""

    def draft(self, request: ReplyDraftRequest) -> ReplyDraftResponse:
        """Raises `ReplyDraftError` when the model fails or writes no valid draft."""
        kept = [item for item in request.items if not screened(item.text)]
        withheld = [item.ref for item in request.items if screened(item.text)]
        if not kept:
            return ReplyDraftResponse(
                withheld_refs=withheld,
                prompt_version=settings.reply_draft_prompt_version,
                model=clients.reply_draft.model,
            )
        try:
            result = clients.reply_draft.complete(
                REPLY_DRAFT_PROMPT,
                self.prompt(request, kept),
                schema_name="reply_draft",
                schema=_Written.model_json_schema(),
                temperature=settings.reply_draft_temperature,
            )
            written = _Written.model_validate(first_object(result.text))
        except (AllLLMDownError, ValueError, ValidationError) as failure:
            raise ReplyDraftError(type(failure).__name__) from failure
        return ReplyDraftResponse(
            statements=written.statements,
            questions=written.questions,
            withheld_refs=withheld,
            prompt_version=settings.reply_draft_prompt_version,
            model=result.model,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            cost_usd=result.cost_usd,
        )

    @staticmethod
    def prompt(request: ReplyDraftRequest, items: list[ReplyDraftItem]) -> str:
        """What to write, the caps, and the items, one per paragraph with its ref and kind."""
        lines = [
            f"## Writing\n{_TARGETS[request.target]}",
            f"## At most\n{request.max_statements} statements, {request.max_questions} questions",
            "## Items",
        ]
        if request.truncated:
            lines.append("(Part of the middle of the thread was left out.)")
        for item in items:
            lines.append(f"[{item.ref}] {item.kind} · {item.label}\n{item.text}")
        return "\n\n".join(lines)


reply_drafter = ReplyDrafter()
