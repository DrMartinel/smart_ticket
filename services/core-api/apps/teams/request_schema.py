"""Request bodies of the team, assignment and availability endpoints (F2)."""

from __future__ import annotations

import datetime
from ninja import Schema
from pydantic import Field

from apps.accounts.models import TeamStrategy
from apps.teams.domain.vocabulary import ReassignReason
from apps.categories.request_schema import CategorySlug


class TeamPatch(Schema):
    categories: list[CategorySlug] | None = None
    strategy: TeamStrategy | None = None
    max_open_per_member: int | None = Field(None, ge=1)
    is_fallback: bool | None = None
    move_categories: bool = False
    reason: str = Field("", max_length=500)


class TakeIn(Schema):
    expected_version: int


class ReassignIn(Schema):
    to_user: str | None = Field(None, max_length=150)
    to_team: str | None = Field(None, max_length=50)
    to_category: CategorySlug | None = None
    to_tags: list[CategorySlug] | None = None
    reason_code: ReassignReason
    note: str = Field("", max_length=1000)
    expected_version: int


class AvailabilityIn(Schema):
    is_available: bool


class LeaveIn(Schema):
    starts_on: datetime.date
    ends_on: datetime.date
    note: str = Field("", max_length=500)
    user: str | None = Field(None, max_length=150)
