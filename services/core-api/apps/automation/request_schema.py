"""What the automation principal routes accept."""

from __future__ import annotations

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
