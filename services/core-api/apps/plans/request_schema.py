"""Request bodies for the runbook plan endpoints (F23)."""

from __future__ import annotations

from typing import Any

from ninja import Schema
from pydantic import Field

from apps.plans.domain.vocabulary import Goal


class PlanIn(Schema):
    code: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    goal: Goal
    runbook: str = Field(min_length=1, max_length=64)
    context: list[dict[str, Any]]
    reason: str = Field(max_length=2000)


class PlanVersionIn(Schema):
    context: list[dict[str, Any]]
    runbook: str | None = Field(default=None, max_length=64)
    reason: str = Field(max_length=2000)


class PlanPreviewIn(Schema):
    goal: Goal
    runbook: str = Field(min_length=1, max_length=64)
    context: list[dict[str, Any]]


class PlanReasonIn(Schema):
    reason: str = Field(max_length=2000)


class PlanLoopIn(Schema):
    code: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    goal: Goal
    runbook: str = Field(min_length=1, max_length=64)
    base_context: list[dict[str, Any]] = Field(default_factory=list)
    # The version to start from; its conditions and runbook replace the ones above.
    version: int | None = None


class PlanFirstDraftIn(Schema):
    runbook: str = Field(min_length=1, max_length=64)


class PlanLoopChoiceIn(Schema):
    use_suggested: bool
