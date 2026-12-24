"""Replaying a plan on resolved tickets' stored beliefs: what it would have fired on, how often
that matched what staff did, how much each predicate changes, and the time split the loop uses
(F23 BR-F23-06, BR-F23-12). Pure: no I/O."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from typing import Any

from apps.plans.domain.beliefs import ResourceBeliefs
from apps.plans.domain.coverage import coverage_of
from apps.plans.domain.goals import GOALS
from apps.plans.domain.selection import PlanSpec, may_act_on
from apps.plans.domain.vocabulary import Split


@dataclass(frozen=True)
class Case:
    """One resolved ticket: what its handoff cues verified and what staff did."""

    ticket: str
    created_at: datetime
    requester: str
    incident: str | None
    simulated: bool
    held_by_security: bool
    resources: tuple[ResourceBeliefs, ...]
    # Resources a person started on the ticket.
    started: frozenset[str] = frozenset()
    # Resolved and never reopened.
    solved: bool = False

    def as_json(self) -> dict[str, Any]:
        """The case as a loop round stores it and the drafter reads it."""
        return {
            "ticket": self.ticket,
            "created_at": self.created_at.isoformat(),
            "requester": self.requester,
            "incident": self.incident,
            "simulated": self.simulated,
            "held_by_security": self.held_by_security,
            "resources": [
                {k: v for k, v in asdict(r).items() if k != "state_cue"} for r in self.resources
            ],
            "started": sorted(self.started),
            "solved": self.solved,
        }

    @classmethod
    def of_json(cls, raw: dict[str, Any]) -> Case:
        return cls(
            ticket=raw["ticket"],
            created_at=datetime.fromisoformat(raw["created_at"]),
            requester=raw["requester"],
            incident=raw.get("incident"),
            simulated=bool(raw.get("simulated")),
            held_by_security=bool(raw.get("held_by_security")),
            resources=tuple(
                ResourceBeliefs(
                    r["resource_id"],
                    r["project_id"],
                    r["kind"],
                    r["values"],
                    start_requested=bool(r.get("start_requested")),
                    stopped_by_someone=r.get("stopped_by_someone"),
                )
                for r in raw["resources"]
            ),
            started=frozenset(raw.get("started", ())),
            solved=bool(raw.get("solved")),
        )

    def is_fixed_by(self, resource_id: str) -> bool:
        """Whether staff fixed the ticket by starting the resource."""
        return self.solved and resource_id in self.started

    def is_positive(self, plan: PlanSpec) -> bool:
        """Whether staff fixed it by doing what the plan's goal does to a resource the goal is
        confirmed on."""
        goal = GOALS[plan.goal]
        return self.solved and any(
            r.resource_id in self.started and r.kind == goal.kind.value and goal.confirmed(r)
            for r in self.resources
        )

    def is_reachable(self, plan: PlanSpec) -> bool:
        """Whether staff did what the plan's goal does to a resource the fixed guards let a plan
        act on."""
        return self.solved and any(
            r.resource_id in self.started and may_act_on(plan.goal, r) for r in self.resources
        )


def fire(plan: PlanSpec, case: Case, bounds: Mapping[str, float]) -> str | None:
    """The one resource the plan would have acted on, or None; a held or incident ticket, or
    two applicable resources, is none."""
    if case.held_by_security or case.incident is not None:
        return None
    hits = [r.resource_id for r in case.resources if plan.applies_to(r, bounds)]
    return hits[0] if len(hits) == 1 else None


@dataclass(frozen=True)
class Score:
    cases: int = 0
    positives: int = 0
    fires: int = 0
    true_fires: int = 0
    false_fires: int = 0
    misses: int = 0
    false_fire_tickets: tuple[str, ...] = ()
    miss_tickets: tuple[str, ...] = ()
    # Cases a plan with no context would have got wrong.
    counterexamples: int = 0
    # Cases a plan with no context would have got right: the only ones a context can fire rightly on.
    provable: int = 0

    @property
    def precision(self) -> float | None:
        return self.true_fires / self.fires if self.fires else None

    @property
    def recall(self) -> float | None:
        return self.true_fires / self.positives if self.positives else None

    def key(self) -> tuple[bool, int, int]:
        """Order for keeping a revision: one that fires rightly at all, then fewer false fires,
        then more true fires."""
        return (self.true_fires > 0, -self.false_fires, self.true_fires)

    def as_json(self) -> dict[str, Any]:
        out = asdict(self)
        out["precision"], out["recall"] = self.precision, self.recall
        out["false_fire_tickets"] = list(self.false_fire_tickets)
        out["miss_tickets"] = list(self.miss_tickets)
        return out


def score(plan: PlanSpec, cases: Sequence[Case], bounds: Mapping[str, float]) -> Score:
    """How the plan's fires on `cases` compare with what staff did."""
    bare = replace(plan, context=())
    true_fires = false_fires = misses = positives = counterexamples = provable = 0
    false_tickets: list[str] = []
    miss_tickets: list[str] = []
    for case in cases:
        hit = fire(plan, case, bounds)
        positive = case.is_positive(plan)
        positives += positive
        unguarded = fire(bare, case, bounds)
        if unguarded is not None:
            right = case.is_fixed_by(unguarded)
            provable += right
            counterexamples += not right
        if hit is not None and case.is_fixed_by(hit):
            true_fires += 1
        elif hit is not None:
            false_fires += 1
            false_tickets.append(case.ticket)
        elif positive:
            misses += 1
            miss_tickets.append(case.ticket)
    return Score(
        len(cases),
        positives,
        true_fires + false_fires,
        true_fires,
        false_fires,
        misses,
        tuple(false_tickets),
        tuple(miss_tickets),
        counterexamples,
        provable,
    )


def impacts(plan: PlanSpec, cases: Sequence[Case], bounds: Mapping[str, float]) -> list[int]:
    """For each predicate, how many cases fire differently without it."""
    full = [fire(plan, c, bounds) for c in cases]
    out = []
    for i in range(len(plan.context)):
        without = replace(plan, context=plan.context[:i] + plan.context[i + 1 :])
        out.append(sum(fire(without, c, bounds) != f for c, f in zip(cases, full, strict=True)))
    return out


def covered_by(
    plan: PlanSpec, cases: Sequence[Case], bounds: Mapping[str, float], floor: int
) -> dict[str, list[str]]:
    """What the plan's correct fires on `cases` cover, each kind of value seen `floor` times."""
    fixed = []
    for case in cases:
        hit = fire(plan, case, bounds)
        if hit is not None and case.is_fixed_by(hit):
            fixed += [r for r in case.resources if r.resource_id == hit]
    return coverage_of(fixed, bounds, floor)


@dataclass
class _Groups:
    parent: dict[int, int] = field(default_factory=dict)

    def root(self, i: int) -> int:
        while self.parent.setdefault(i, i) != i:
            i = self.parent[i]
        return i

    def join(self, a: int, b: int) -> None:
        self.parent[self.root(a)] = self.root(b)


def split(
    cases: Sequence[Case], holdout_fraction: float, validation_fraction: float
) -> dict[Split, list[Case]]:
    """Cases by split: groups of one incident or one requester stay whole; the newest groups
    with no simulated case form the holdout, the next newest the validation set, the rest train."""
    groups = _Groups()
    first_by: dict[str, int] = {}
    for i, case in enumerate(cases):
        groups.root(i)
        for key in (f"r:{case.requester}", f"i:{case.incident}" if case.incident else None):
            if key is None:
                continue
            if key in first_by:
                groups.join(i, first_by[key])
            else:
                first_by[key] = i
    members: dict[int, list[Case]] = {}
    for i, case in enumerate(cases):
        members.setdefault(groups.root(i), []).append(case)
    ordered = sorted(members.values(), key=lambda g: max(c.created_at for c in g), reverse=True)
    real = sum(not c.simulated for c in cases)
    out: dict[Split, list[Case]] = {s: [] for s in Split}
    holdout_target = holdout_fraction * real
    validation_target = validation_fraction * len(cases)
    for group in ordered:
        if not any(c.simulated for c in group) and len(out[Split.HOLDOUT]) < holdout_target:
            out[Split.HOLDOUT] += group
        elif len(out[Split.VALIDATION]) < validation_target:
            out[Split.VALIDATION] += group
        else:
            out[Split.TRAIN] += group
    return out
