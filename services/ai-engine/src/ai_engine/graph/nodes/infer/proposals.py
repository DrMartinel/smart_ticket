"""What InferNode's LLM may propose: one of three shapes, told apart by `proposed_intent`."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, RootModel


class RouteProposal(BaseModel):
    proposed_intent: Literal["route_to_team"]
    rationale: str
    self_confidence: float = Field(ge=0, le=100)


class RunbookProposal(BaseModel):
    proposed_intent: Literal["runbook"]
    runbook_id: str
    draft_payload: dict[str, Any]  # never executed directly (ADR-0006)
    self_confidence: float = Field(ge=0, le=100)


class InsufficientContext(BaseModel):
    proposed_intent: Literal["insufficient_context"]
    missing_information: str


LLMProposal = Annotated[
    RouteProposal | RunbookProposal | InsufficientContext,
    Field(discriminator="proposed_intent"),
]


class LLMProposalEnvelope(RootModel[LLMProposal]):
    """The LLM's output is the union itself; `.root` is the narrowed variant."""

    root: LLMProposal
