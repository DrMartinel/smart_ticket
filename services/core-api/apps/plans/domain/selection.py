"""Plan selection: the fixed safety guards, then the one plan whose goal and whole context hold on
one resource's verified beliefs (F23 BR-F23-04, BR-F23-05). Pure: no I/O."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from apps.plans.domain.beliefs import ResourceBeliefs
from apps.plans.domain.goals import GOALS
from apps.plans.domain.predicates import Predicate
from apps.plans.domain.vocabulary import Goal, PlanState, Skip


@dataclass(frozen=True)
class PlanSpec:
    """One plan version as selection reads it."""

    code: str
    version: int
    goal: Goal
    state: PlanState
    context: tuple[Predicate, ...]
    runbook_runnable: bool

    def applies_to(self, beliefs: ResourceBeliefs, bounds: Mapping[str, float]) -> bool:
        """Whether the goal is confirmed and every predicate holds on `beliefs`."""
        goal = GOALS[self.goal]
        return (
            beliefs.kind == goal.kind.value
            and goal.confirmed(beliefs)
            and all(p.holds(beliefs, bounds) for p in self.context)
        )


@dataclass(frozen=True)
class Guards:
    """The facts the fixed safety guards read, gathered before selection."""

    flag_live: bool
    ticket_open: bool
    held_by_security: bool
    in_incident: bool
    cues_done: bool
    # Resources with a plan intention within `plans.recent_run_minutes`.
    recently_run: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Pick:
    plan: PlanSpec
    resource: ResourceBeliefs


@dataclass(frozen=True)
class Selection:
    """The live pick, or why there is none, and every shadow pick."""

    live: Pick | None
    skip: Skip | None
    shadow: tuple[Pick, ...] = ()


def guard(guards: Guards) -> Skip | None:
    """The first fixed safety guard that fails, or None; the flag is not one of them."""
    if not guards.ticket_open:
        return Skip.TICKET_NOT_OPEN
    if guards.held_by_security:
        return Skip.SECURITY_HOLD
    if guards.in_incident:
        return Skip.MASS_INCIDENT
    if not guards.cues_done:
        return Skip.CUES_NOT_DONE
    return None


def picks(
    plans: Sequence[PlanSpec],
    candidates: Sequence[ResourceBeliefs],
    bounds: Mapping[str, float],
    state: PlanState,
    recently_run: frozenset[str] = frozenset(),
) -> list[Pick]:
    """Every (plan, resource) pair of plans in `state` that applies."""
    return [
        Pick(plan, resource)
        for plan in plans
        if plan.state is state and plan.runbook_runnable
        for resource in candidates
        if resource.resource_id not in recently_run and plan.applies_to(resource, bounds)
    ]


def select(
    plans: Sequence[PlanSpec],
    candidates: Sequence[ResourceBeliefs],
    guards: Guards,
    bounds: Mapping[str, float],
) -> Selection:
    """The one live plan and resource to act on, or the reason there is none; two or more live
    picks are none. Shadow picks are listed whatever the live outcome or the flag, once the
    guards pass."""
    failed = guard(guards)
    if failed is not None:
        return Selection(None, failed)
    shadow = tuple(picks(plans, candidates, bounds, PlanState.SHADOW, guards.recently_run))
    if not guards.flag_live:
        return Selection(None, Skip.FLAG_OFF, shadow)
    live = picks(plans, candidates, bounds, PlanState.LIVE, guards.recently_run)
    if not live:
        return Selection(None, Skip.NO_PLAN_APPLIES, shadow)
    if len(live) > 1:
        return Selection(None, Skip.PLAN_AMBIGUOUS, shadow)
    return Selection(live[0], None, shadow)
