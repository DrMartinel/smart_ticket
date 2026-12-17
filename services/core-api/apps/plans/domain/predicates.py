"""A plan's context: predicates in a closed grammar over verified beliefs, the lint that refuses
anything else, and whether a predicate holds (F23 BR-F23-03)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from apps.plans.domain.beliefs import BELIEFS, UNKNOWN, BeliefKind, ResourceBeliefs


class Op(StrEnum):
    EQ = "eq"
    NE = "ne"
    IN = "in"
    NOT_IN = "not_in"
    IS_TRUE = "is_true"
    IS_FALSE = "is_false"
    LTE = "lte"
    GTE = "gte"


OPS: dict[BeliefKind, frozenset[Op]] = {
    BeliefKind.ENUM: frozenset({Op.EQ, Op.NE, Op.IN, Op.NOT_IN}),
    BeliefKind.BOOL: frozenset({Op.IS_TRUE, Op.IS_FALSE}),
    BeliefKind.NUMBER: frozenset({Op.LTE, Op.GTE}),
}


@dataclass(frozen=True)
class Predicate:
    belief: str
    op: Op
    # An enum member, a tuple of them, a `plans.bounds` key, or None for a bool test.
    value: str | tuple[str, ...] | None = None

    def as_json(self) -> dict[str, Any]:
        """The predicate as a plan row stores it."""
        out: dict[str, Any] = {"belief": self.belief, "op": self.op.value}
        if isinstance(self.value, tuple):
            out["value"] = list(self.value)
        elif self.value is not None and BELIEFS[self.belief].kind is BeliefKind.NUMBER:
            out["value"] = {"threshold": self.value}
        elif self.value is not None:
            out["value"] = self.value
        return out

    def holds(self, beliefs: ResourceBeliefs, bounds: Mapping[str, float]) -> bool:
        """Whether the predicate holds; a belief that is unknown never satisfies one."""
        actual = beliefs.get(self.belief)
        if actual is None or actual == UNKNOWN:
            return False
        match self.op:
            case Op.EQ:
                return bool(actual == self.value)
            case Op.NE:
                return bool(actual != self.value)
            case Op.IN:
                return actual in (self.value or ())
            case Op.NOT_IN:
                return actual not in (self.value or ())
            case Op.IS_TRUE:
                return actual is True
            case Op.IS_FALSE:
                return actual is False
            case Op.LTE:
                return float(actual) <= bounds[str(self.value)]
            case Op.GTE:
                return float(actual) >= bounds[str(self.value)]


def _problem(index: int, text: str) -> str:
    return f"predicate {index}: {text}"


def _one(index: int, raw: Any, bounds: Mapping[str, float]) -> tuple[Predicate | None, list[str]]:
    if not isinstance(raw, dict):
        return None, [_problem(index, "is not an object")]
    extra = set(raw) - {"belief", "op", "value"}
    if extra:
        return None, [_problem(index, f"has unknown keys {sorted(extra)}")]
    spec = BELIEFS.get(raw.get("belief"))  # type: ignore[arg-type]
    if spec is None:
        return None, [_problem(index, f"belief {raw.get('belief')!r} is not a verified belief")]
    belief = str(raw["belief"])
    try:
        op = Op(str(raw.get("op")))
    except ValueError:
        return None, [_problem(index, f"op {raw.get('op')!r} is not an op")]
    if op not in OPS[spec.kind]:
        return None, [_problem(index, f"op {op.value} does not apply to {belief}")]
    value = raw.get("value")
    match spec.kind:
        case BeliefKind.BOOL:
            if "value" in raw:
                return None, [_problem(index, "a bool test takes no value")]
            return Predicate(belief, op), []
        case BeliefKind.NUMBER:
            if not (isinstance(value, dict) and set(value) == {"threshold"}):
                return None, [_problem(index, "a number is compared only with a plans.bounds key")]
            key = value["threshold"]
            if not isinstance(key, str) or key not in bounds:
                return None, [_problem(index, f"{key!r} is not a plans.bounds key")]
            return Predicate(belief, op, key), []
        case BeliefKind.ENUM:
            members = [value] if op in (Op.EQ, Op.NE) else value
            if not isinstance(members, list) or not members:
                return None, [_problem(index, "needs a value of the belief's own members")]
            wrong = [m for m in members if not isinstance(m, str) or m not in spec.values]
            if wrong:
                return None, [_problem(index, f"{wrong!r} are not members of {belief}")]
            if UNKNOWN in members:
                return None, [_problem(index, "may not name unknown")]
            if op in (Op.EQ, Op.NE):
                return Predicate(belief, op, members[0]), []
            return Predicate(belief, op, tuple(sorted(set(members)))), []
    return None, [_problem(index, "is not understood")]  # pragma: no cover


def lint(raw: Any, bounds: Mapping[str, float], max_predicates: int) -> list[str]:
    """Every reason `raw` is not a valid context; empty when it is."""
    if not isinstance(raw, list):
        return ["a context is a list of predicates"]
    if len(raw) > max_predicates:
        return [f"a context has at most {max_predicates} predicates"]
    problems: list[str] = []
    seen: set[Predicate] = set()
    for index, item in enumerate(raw):
        predicate, found = _one(index, item, bounds)
        problems += found
        if predicate is not None and predicate in seen:
            problems.append(_problem(index, "repeats an earlier predicate"))
        if predicate is not None:
            seen.add(predicate)
    return problems


def parse(raw: Any, bounds: Mapping[str, float], max_predicates: int) -> tuple[Predicate, ...]:
    """The predicates of a context that `lint` accepts; raises ValueError naming every problem."""
    problems = lint(raw, bounds, max_predicates)
    if problems:
        raise ValueError("; ".join(problems))
    return tuple(p for p in (_one(i, item, bounds)[0] for i, item in enumerate(raw)) if p)
