"""PlanDrafter: proposes a runbook plan's context from the verified beliefs of training cases the
current context got right and wrong (F23, ADR-0079). It proposes only; core-api lints, replays and keeps
or drops it."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ValidationError

from ai_engine.core.config import settings
from ai_engine.core.prompts import PLAN_DRAFT_PROMPT
from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import AllLLMDownError
from ai_engine.graph.nodes.agent.choose import first_object
from ai_engine.schemas import PlanDraftRequest, PlanDraftResponse


class PlanDraftError(Exception):
    """The model wrote no draft that could be read."""


class _Written(BaseModel):
    context: list[dict[str, Any]]
    rationale: str = ""


class PlanDrafter:
    """Writes one proposed context for the request's goal."""

    def draft(self, request: PlanDraftRequest) -> PlanDraftResponse:
        """Raises `PlanDraftError` when the model fails or writes no valid object."""
        try:
            result = clients.plan_draft.complete(
                PLAN_DRAFT_PROMPT,
                self.prompt(request),
                schema_name="plan_draft",
                schema=_Written.model_json_schema(),
                temperature=settings.plan_draft_temperature,
            )
            written = _Written.model_validate(first_object(result.text))
        except (AllLLMDownError, ValueError, ValidationError) as failure:
            raise PlanDraftError(type(failure).__name__) from failure
        return PlanDraftResponse(
            proposed_context=written.context,
            proposed_rationale=written.rationale[:1000],
            prompt_version=settings.plan_draft_prompt_version,
            model=result.model,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            cost_usd=result.cost_usd,
        )

    @staticmethod
    def prompt(request: PlanDraftRequest) -> str:
        """The goal, the grammar, the current context and its score, and the training cases."""
        beliefs = [b.model_dump() for b in request.beliefs]
        failures = [f.model_dump() for f in request.failures]
        successes = [s.model_dump() for s in request.successes]
        parts = [
            f"## Goal\n{request.goal}: {request.goal_meaning}",
            f"## Beliefs you may name\n{json.dumps(beliefs, indent=1)}",
            f"## Bounds a number may be compared with\n{json.dumps(request.bounds)}",
            f"## At most\n{request.max_predicates} predicates",
            f"## Current context\n{json.dumps(request.current_context)}",
            f"## Its score on the training cases\n{json.dumps(request.train_score)}",
            f"## Correct starts on the training cases\n{json.dumps(successes, indent=1)}",
            f"## Training cases it got wrong\n{json.dumps(failures, indent=1)}",
        ]
        if request.lint_problems:
            parts.append(
                "## Your last context was refused for\n" + "\n".join(request.lint_problems)
            )
        return "\n\n".join(parts)


plan_drafter = PlanDrafter()
