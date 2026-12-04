"""What InferNode's LLM may propose: one of three shapes, told apart by `proposed_intent`."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, RootModel


class NoRunbookProposal(BaseModel):
    """No runbook applies and the ticket says enough to work on."""

    proposed_intent: Literal["no_runbook"]
    rationale: str


class RunbookProposal(BaseModel):
    proposed_intent: Literal["runbook"]
    runbook_id: str
    draft_payload: dict[str, Any]  # never executed directly (ADR-0006)


class InsufficientContext(BaseModel):
    proposed_intent: Literal["insufficient_context"]
    missing_information: str


LLMProposal = Annotated[
    NoRunbookProposal | RunbookProposal | InsufficientContext,
    Field(discriminator="proposed_intent"),
]


PROPOSED_INTENTS = ("no_runbook", "runbook", "insufficient_context")
"""The `proposed_intent` values a proposal may carry today."""


class LLMProposalEnvelope(RootModel[LLMProposal]):
    """The LLM's output is the union itself; `.root` is the narrowed variant."""

    root: LLMProposal
