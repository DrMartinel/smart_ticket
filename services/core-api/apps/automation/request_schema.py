"""What the automation principal routes accept."""

from __future__ import annotations

import uuid

from ninja import Schema
from pydantic import Field


class AutomationPrincipalIn(Schema):
    name: str = Field(max_length=49)
    description: str = Field(default="", max_length=500)
    permissions: list[str] = Field(default_factory=list, max_length=20)
    reason: str = Field(max_length=500)


class AutomationPermissionsIn(Schema):
    permissions: list[str] = Field(max_length=20)
    reason: str = Field(max_length=500)


class AutomationReasonIn(Schema):
    reason: str = Field(max_length=500)


class AutomationIdleTimerIn(Schema):
    workflow_id: uuid.UUID
    status_key: str = Field(max_length=20)
    business_minutes: int = Field(ge=1, le=525_600)
    reason: str = Field(max_length=500)


class AutomationIdleTimerPatch(Schema):
    is_active: bool
    reason: str = Field(max_length=500)
