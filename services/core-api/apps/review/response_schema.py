"""
Response shapes for the HITL review endpoints.
"""

from __future__ import annotations

import uuid

from datetime import datetime
from typing import Any

from ninja import Field, Schema


from apps.review.models import ReviewItem
from apps.tickets.models import RoutingDecision


class DecisionOut(Schema):
    id: uuid.UUID
    action_taken: str


class RoutingDecisionOut(Schema):
    branch: str
    reason_code: str
    reason_detail: str
    gate_failed: str | None
    held_back: bool

    @staticmethod
    def resolve_held_back(decision: RoutingDecision) -> bool:
        return decision.was_held_back()


class ReviewCommentOut(Schema):
    """A comment whose masking failed, as the regex tier left it (F3 UC-F3-03 3y)."""

    id: uuid.UUID
    author_kind: str
    visibility: str
    body_masked: str
    created_at: datetime


class ReviewItemOut(Schema):
    id: uuid.UUID
    ticket_public_id: str = Field(alias="ticket.public_id")
    subject_masked: str = Field(alias="ticket.subject_masked")
    body_masked: str = Field(alias="ticket.body_masked")
    pii_level: str = Field(alias="ticket.pii_level")
    queue: str
    priority: int
    state: str
    claimed_by: uuid.UUID | None = Field(alias="claimed_by_id")
    created_at: datetime
    ai_run_id: uuid.UUID | None
    trust_signals: dict[str, Any] | None
    proposed_draft: dict[str, Any] | None
    routing_decisions: list[RoutingDecisionOut]
    comment: ReviewCommentOut | None = None

    @staticmethod
    def resolve_trust_signals(item: ReviewItem) -> dict[str, Any] | None:
        return item.ai_run.trust_signals if item.ai_run is not None else None

    @staticmethod
    def resolve_proposed_draft(item: ReviewItem) -> dict[str, Any] | None:
        return item.ai_run.proposed_draft if item.ai_run is not None else None

    @staticmethod
    def resolve_routing_decisions(item: ReviewItem) -> list[RoutingDecision]:
        """Only the latest decision, in a one-item list."""
        return list(item.ticket.routing_decisions.order_by("-decided_at")[:1])
