"""Argument guards for KB draft routes called by an agent (ADR-0047)."""

from __future__ import annotations

from typing import Any

from apps.accounts.permissions import AuthedRequest, GuardDecision
from apps.kb.models import DraftKind


def guard_kb_draft_create(request: AuthedRequest, kwargs: dict[str, Any]) -> GuardDecision:
    """Allows only `create` drafts without `proposed_risk_tier` or `gap_cluster_id`."""
    payload = kwargs.get("payload")
    if payload is None:
        return GuardDecision.keep()
    if getattr(payload, "kind", None) != DraftKind.CREATE:
        return GuardDecision.refuse(
            guard="kb.drafts.kind",
            reason="agents may only create new KB drafts",
        )
    if getattr(payload, "proposed_risk_tier", None) is not None:
        return GuardDecision.refuse(
            guard="kb.drafts.risk_tier",
            reason="agents may not set a proposed risk tier",
        )
    if getattr(payload, "gap_cluster_id", None) is not None:
        return GuardDecision.refuse(
            guard="kb.drafts.gap_cluster",
            reason="agents may not link a gap cluster",
        )
    return GuardDecision.keep()
