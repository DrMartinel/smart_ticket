"""Argument guards for lifecycle routes called by an agent (ADR-0047)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.db.models import Q

from apps.accounts.permissions import AgentTier, AuthedRequest, GuardDecision
from apps.lifecycle.domain.rules import RuleCode
from apps.lifecycle.domain.vocabulary import StatusKind
from apps.lifecycle.models import TransitionRule, WorkflowStatus
from apps.tickets.models import Ticket


def _touches_completed_required_field(public_id: str | None, values: Mapping[Any, Any]) -> bool:
    """Whether any field in `values` is marked required on a transition to a completed status."""
    if not public_id or not values:
        return False
    workflow_id = (
        Ticket.objects.filter(public_id=public_id)
        .values_list("workflow_status__workflow_id", flat=True)
        .first()
    )
    if workflow_id is None:
        return False
    return (
        TransitionRule.objects.filter(
            is_active=True,
            rule=RuleCode.REQUIRED.value,
            transition__workflow_id=workflow_id,
            field_id__in=list(values.keys()),
        )
        .filter(
            Q(transition__to_status__kind=StatusKind.COMPLETED.value)
            | Q(
                transition__is_bidirectional=True,
                transition__from_status__kind=StatusKind.COMPLETED.value,
            )
        )
        .exists()
    )


def guard_move_ticket(request: AuthedRequest, kwargs: dict[str, Any]) -> GuardDecision:
    """Refuses `force=True` and escalates moves to `completed` statuses or completion-required
    field writes to `human_only`."""
    payload = kwargs.get("payload")
    public_id = kwargs.get("public_id")
    if getattr(payload, "force", False):
        return GuardDecision.refuse(
            guard="lifecycle.move.force",
            reason="forced moves are not allowed for agents",
        )
    if payload is not None:
        kind = (
            WorkflowStatus.objects.filter(id=payload.status_id)
            .values_list("kind", flat=True)
            .first()
        )
        if kind == StatusKind.COMPLETED.value:
            return GuardDecision.raise_to(
                AgentTier.HUMAN_ONLY,
                guard="lifecycle.move.completed_kind",
                reason="moving to a completed status requires a person",
            )
        values = getattr(payload, "values", None)
        if values and _touches_completed_required_field(public_id, values):
            return GuardDecision.raise_to(
                AgentTier.HUMAN_ONLY,
                guard="lifecycle.fields.completed_required",
                reason="writing fields required for completion requires a person",
            )
    return GuardDecision.keep()


def guard_write_fields(request: AuthedRequest, kwargs: dict[str, Any]) -> GuardDecision:
    """Escalates field writes that touch any field required for a completed transition."""
    payload = kwargs.get("payload")
    public_id = kwargs.get("public_id")
    values = getattr(payload, "values", None) or {}
    if _touches_completed_required_field(public_id, values):
        return GuardDecision.raise_to(
            AgentTier.HUMAN_ONLY,
            guard="lifecycle.fields.completed_required",
            reason="writing fields required for completion requires a person",
        )
    return GuardDecision.keep()
