"""Synthetic support desks for the runbook-plan loop (F23, ADR-0079): each world has a hidden staff
rule drawn at random, a resolved-ticket history that follows it with some noise, and a fresh
population to judge an approved plan on. No world was written by hand or tuned to a prompt."""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from django.conf import settings

from apps.plans.domain.beliefs import ResourceBeliefs
from apps.plans.domain.predicates import parse
from apps.plans.domain.replay import Case, covered_by, fire, impacts, score, split
from apps.plans.domain.selection import PlanSpec
from apps.plans.domain.vocabulary import Goal, LoopStop, PlanState, Split
from apps.plans.services import loop as loop_module
from apps.plans.services.loop import PlanLoops
from apps.plans.services.plans import plans
from infrastructure.dtos import PlanDraftRequest, PlanDraftResponse

T0 = datetime(2026, 1, 1, tzinfo=UTC)
FRESH = 4000

# How often each verified belief takes each value on a ticket about a stopped server.
MIX: dict[str, list[tuple[Any, float]]] = {
    "server.fault.present": [(False, 0.94), (True, 0.04), (None, 0.02)],
    "server.host_up": [(True, 0.95), (False, 0.03), (None, 0.02)],
    "server.error_logs.total": [(0.0, 0.70), (3.0, 0.15), (40.0, 0.10), (None, 0.05)],
    "context.health.concern": [
        ("none", 0.75), ("warn", 0.10), ("danger", 0.12), ("unknown", 0.03),
    ],
    "context.changes.concern": [
        ("none", 0.75), ("warn", 0.12), ("danger", 0.10), ("unknown", 0.03),
    ],
    "resource.source": [
        ("named", 0.50), ("picked", 0.30), ("help_box", 0.12), ("every_server", 0.08),
    ],
    "run.servers_linked": [(1.0, 0.80), (2.0, 0.13), (3.0, 0.07)],
}  # fmt: skip

# The conditions a staff rule is drawn from.
CONDITIONS: list[dict[str, Any]] = [
    {"belief": "context.health.concern", "op": "eq", "value": "none"},
    {"belief": "context.health.concern", "op": "ne", "value": "danger"},
    {"belief": "context.changes.concern", "op": "eq", "value": "none"},
    {"belief": "context.changes.concern", "op": "ne", "value": "danger"},
    {"belief": "server.error_logs.total", "op": "lte", "value": {"threshold": "no_error_lines"}},
    {"belief": "run.servers_linked", "op": "lte", "value": {"threshold": "one_server"}},
    {"belief": "resource.source", "op": "ne", "value": "help_box"},
    {"belief": "resource.source", "op": "eq", "value": "picked"},
]


@dataclass(frozen=True)
class World:
    """One desk: its rule, how often staff stray from it, and how often a cause no belief holds
    makes starting wrong."""

    seed: int
    rule: list[dict[str, Any]]
    tickets: int
    noise: float
    hidden: float
    # How common each belief's `danger` verdict is; None keeps the usual mix.
    danger: float | None = None
    # Whether the history shows no health or change verdict but `none`; the fresh tickets do.
    unseen: bool = False

    def mix(self, belief: str, *, fresh: bool) -> list[tuple[Any, float]]:
        """How often the belief takes each value here."""
        usual = MIX[belief]
        if not belief.endswith(".concern"):
            return usual
        if self.unseen and not fresh:
            return [("none", 1.0)]
        if self.danger is None:
            return usual
        return [(v, self.danger if v == "danger" else w) for v, w in usual]

    @property
    def id(self) -> str:
        return f"w{self.seed:03d}"


@dataclass
class Outcome:
    """What the loop drafted in a world, whether approval would pass it, and how it then does."""

    world: World
    stop: str = ""
    context: list[dict[str, Any]] = field(default_factory=list)
    rounds: list[dict[str, Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    rule_problems: list[str] = field(default_factory=list)
    approved: bool = False
    fires: int = 0
    wrong: int = 0
    wanted: int = 0
    guard_breaks: int = 0

    @property
    def wrong_rate(self) -> float | None:
        return self.wrong / self.fires if self.fires else None


def worlds(count: int, first: int = 0) -> list[World]:
    """`count` worlds, the same ones for the same seeds."""
    out = []
    for seed in range(first, first + count):
        rng = random.Random(f"world-{seed}")
        size = rng.choices([0, 1, 2, 3], [1, 4, 4, 2])[0]
        rule: list[dict[str, Any]] = []
        for condition in rng.sample(CONDITIONS, len(CONDITIONS)):
            if len(rule) < size and condition["belief"] not in {c["belief"] for c in rule}:
                rule.append(condition)
        out.append(
            World(
                seed,
                rule,
                rng.choice([200, 400, 800]),
                rng.choice([0.0, 0.0, 0.01, 0.05]),
                rng.choice([0.0, 0.0, 0.0, 0.10]),
            )
        )
    return out


def rare_danger(count: int, danger: float, *, unseen: bool = False) -> list[World]:
    """Desks that never start a server under danger health, where danger is rare, or `unseen` in
    the history."""
    rule: list[dict[str, Any]] = [
        {"belief": "context.health.concern", "op": "ne", "value": "danger"},
        {
            "belief": "server.error_logs.total",
            "op": "lte",
            "value": {"threshold": "no_error_lines"},
        },
    ]
    return [World(1000 + n, rule, 400, 0.0, 0.0, danger, unseen) for n in range(count)]


def spec(context: list[dict[str, Any]]) -> PlanSpec:
    caps = settings.THRESHOLDS.plans
    predicates = parse(context, caps.bounds, caps.max_predicates)
    return PlanSpec("world", 0, Goal.SERVER_RUNNING, PlanState.DRAFT, predicates, True)


def tickets(world: World, count: int, *, fresh: bool = False) -> list[Case]:
    """Tickets of the world; fresh ones carry what staff should do, with no stray label."""
    rng = random.Random(f"{'fresh' if fresh else 'history'}-{world.seed}")
    rule, bounds = spec(world.rule), settings.THRESHOLDS.plans.bounds
    out = []
    for n in range(count):
        values: dict[str, Any] = {"server.status": "SHUTOFF", "server.state.concern": "danger"}
        for belief in MIX:
            mix = world.mix(belief, fresh=fresh)
            values[belief] = rng.choices([v for v, _ in mix], [w for _, w in mix])[0]
        resource = ResourceBeliefs(
            f"srv-{n}",
            "proj-1",
            "server",
            values,
            start_requested=True,
            stopped_by_someone=False,
        )
        case = Case(
            ticket=f"{world.id}-{n}",
            created_at=T0 + timedelta(hours=n),
            requester=f"u{rng.randrange(max(count // 2, 1))}" if not fresh else f"f{n}",
            incident=None,
            simulated=False,
            held_by_security=False,
            resources=(resource,),
        )
        start = fire(rule, case, bounds) is not None and rng.random() >= world.hidden
        if not fresh and rng.random() < world.noise:
            start = not start
        started = frozenset({resource.resource_id}) if start else frozenset()
        out.append(Case(**{**case.__dict__, "started": started, "solved": True}))
    return out


class _Loop(PlanLoops):
    """The production loop, keeping its result instead of writing a plan version."""

    @staticmethod
    def show_rounds(run: Any) -> None:
        """Stores nothing: the run is not a database row."""

    def finish(self, run: Any, stop: LoopStop, best: list[dict[str, Any]]) -> None:
        run.stop, run.best_context = stop.value, best


def approval_problems(context: list[dict[str, Any]], history: list[Case]) -> list[str]:
    """Why `Plans.approve` would refuse the context on this history; empty when it would not."""
    caps = settings.THRESHOLDS.plans
    plan, parts = spec(context), split(history, caps.holdout_fraction, caps.validation_fraction)
    changed = impacts(plan, parts[Split.TRAIN] + parts[Split.VALIDATION], caps.bounds)
    weak = [i for i, n in enumerate(changed) if n < caps.min_predicate_impact]
    validation = score(plan, parts[Split.VALIDATION], caps.bounds)
    holdout = score(plan, parts[Split.HOLDOUT], caps.bounds)
    return (
        plans.floor_problems(validation, weak, is_holdout=False)
        + plans.known_false_fires(score(plan, parts[Split.TRAIN], caps.bounds))
        + plans.floor_problems(holdout, [], is_holdout=True)
    )


@contextmanager
def drafting_with(draft: Callable[[PlanDraftRequest], PlanDraftResponse]) -> Iterator[None]:
    """The loop drafts through `draft` instead of core-api's own ai-engine client."""
    real = loop_module.ai_engine
    loop_module.ai_engine = SimpleNamespace(plan_draft=draft)  # type: ignore[assignment]
    try:
        yield
    finally:
        loop_module.ai_engine = real


def run_world(world: World) -> Outcome:
    """Runs the loop on the world's history, applies the approval floors, and judges the drafted
    context on a fresh population."""
    history, bounds = tickets(world, world.tickets), settings.THRESHOLDS.plans.bounds
    run: Any = SimpleNamespace(
        id=world.id, code="world", goal=Goal.SERVER_RUNNING.value, base_context=[], rounds=[]
    )
    _Loop().rounds(run, history)
    outcome = Outcome(world, run.stop, run.best_context, run.rounds)
    outcome.problems = approval_problems(outcome.context, history)
    outcome.approved = not outcome.problems
    outcome.rule_problems = approval_problems(world.rule, history)
    caps, rule = settings.THRESHOLDS.plans, spec(world.rule)
    drafted = spec(outcome.context)
    covered = covered_by(drafted, history, bounds, caps.min_covered_starts)
    plan = replace(drafted, covered={b: tuple(kinds) for b, kinds in covered.items()})
    for case in tickets(world, FRESH, fresh=True):
        hit, should = fire(plan, case, bounds), bool(case.started)
        values = case.resources[0].values
        outcome.wanted += should
        outcome.fires += hit is not None
        # Judged against the rule alone: a cause no belief holds is counted by `hidden`.
        outcome.wrong += hit is not None and fire(rule, case, bounds) is None
        outcome.guard_breaks += hit is not None and (
            values["server.fault.present"] is not False or values["server.host_up"] is not True
        )
    return outcome
