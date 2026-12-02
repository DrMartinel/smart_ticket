"""
The ticket as it enters the graph: masked text only, and its PII level.
`CategoryOption` is here too: a category Jev may choose (ADR-0017), as
core-api's `ticket_categories` row describes it (ADR-0049). Both are part of
`AIRunRequest`'s body (schemas.py).
"""

from __future__ import annotations

from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field


class PIILevel(StrEnum):
    ROUTINE = "routine"  # proceeds
    SENSITIVE = "sensitive"  # proceeds, flagged
    CRITICAL = "critical"  # BLOCK
    MASK_FAILED = "mask_failed"  # HITL


class CategoryOption(BaseModel):
    """A category Jev may choose: its slug and what it means."""

    model_config = ConfigDict(frozen=True)

    slug: str = Field(min_length=1, max_length=20)
    description: str = Field(min_length=1)


class RunbookOption(BaseModel):
    """An active, approved catalog runbook the triage LLM may propose (F12)."""

    model_config = ConfigDict(frozen=True)

    code: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    required_fields: list[str] = Field(default_factory=list)
    target_rule: str = "any"
    risk: str = "low"
    allowed_groups: list[str] = Field(default_factory=list)


class PriorTurn(BaseModel):
    """An earlier turn of the same chat conversation, masked as stored (ADR-0034)."""

    model_config = ConfigDict(frozen=True)

    question_masked: str


class TicketMasked(BaseModel):
    """The only ticket data that enters ai-engine. Frozen: masked content is
    never edited downstream. `placeholder_keys` are keys only, never values."""

    model_config = ConfigDict(frozen=True)

    ticket_public_id: str
    subject_masked: str
    body_masked: str
    pii_level: PIILevel
    placeholder_keys: list[str] = Field(default_factory=list)
    # Context for the draft and the proposal only: never a signal, never scored (ADR-0034).
    prior_turns: list[PriorTurn] = Field(default_factory=list)

    def earlier_turns(self) -> str:
        """The prior turns as the prompts show them, oldest first; empty without any."""
        return "\n".join(
            f"Turn {number} (handed to support): {turn.question_masked}"
            for number, turn in enumerate(self.prior_turns, start=1)
        )
