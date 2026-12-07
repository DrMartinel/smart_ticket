"""The numbers a branch's gate reads (BR-F9-04), and shadow agreement, which F10 reports from the same
query (BR-F10-10)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db.models import F, Q
from django.utils import timezone

from apps.rollout.models import RolloutGate
from apps.rollout.domain.vocabulary import BRANCH_FLAG, FlagBranch

# The routing branch whose shadow decisions each flag's agreement reads.
AGREEMENT_BRANCH = {flag: branch for branch, flag in BRANCH_FLAG.items()}


@dataclass(frozen=True)
class Agreement:
    """Shadow decisions of a branch a reviewer decided, and how many they agreed with."""

    decided: int
    agreed: int
    rerouted: int

    @property
    def rate(self) -> float | None:
        return self.agreed / self.decided if self.decided else None

    @property
    def reroute_rate(self) -> float | None:
        return self.rerouted / self.decided if self.decided else None


@dataclass(frozen=True)
class GateValue:
    """One gate with its current value, as the Rollout page and an approval record it."""

    metric: str
    comparator: str
    threshold: float
    window_days: int | None
    phase: str
    value: float | None
    met: bool

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


class RolloutMetrics:
    """Reads the operational tables for gate values."""

    def shadow_agreement(self, branch: str, days: int) -> Agreement:
        """Shadow decisions of `branch` in the window whose ticket a reviewer decided: agreed =
        approved, and for `auto_route` with the category not corrected (BR-F10-10)."""
        from apps.review.models import ReviewDecision
        from apps.tickets.models import RoutingDecision

        since = timezone.now() - timedelta(days=days)
        decisions = ReviewDecision.objects.filter(
            decided_at__gte=since,
            review_item__ai_run__routing_decisions__in=RoutingDecision.objects.filter(
                branch=branch
            ).held_back(),
        ).distinct()
        approved = Q(action_taken="approve")
        if branch == "auto_route":
            approved &= (
                Q(corrected_tags__isnull=True, corrected_category__isnull=True)
                | Q(corrected_category=F("review_item__ticket__category"))
            )
        return Agreement(
            decided=decisions.count(),
            agreed=decisions.filter(approved).count(),
            rerouted=decisions.filter(action_taken="reroute").count(),
        )

    def value(self, gate: RolloutGate) -> float | None:
        """A gate's value now: the reroute rate of held-back auto-routes over its window."""
        days = gate.window_days or settings.THRESHOLDS.reports.rollout_days
        return self.shadow_agreement("auto_route", days).reroute_rate

    def snapshot(self, branch: FlagBranch) -> list[GateValue]:
        """Every active gate of `branch` with its value now."""
        values = []
        for gate in RolloutGate.objects.filter(branch=branch.value, is_active=True).order_by(
            "metric"
        ):
            value = self.value(gate)
            values.append(
                GateValue(
                    metric=gate.metric,
                    comparator=gate.comparator,
                    threshold=gate.threshold,
                    window_days=gate.window_days,
                    phase=gate.phase,
                    value=value,
                    met=gate.met_by(value),
                )
            )
        return values


# --- the rollout metrics ---

rollout_metrics = RolloutMetrics()
