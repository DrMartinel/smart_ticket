"""A plan's context: predicates in a closed grammar over verified beliefs, the lint that refuses
anything else, and whether a predicate holds (F23 BR-F23-03)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from apps.plans.domain.beliefs import (
    BELIEFS,
    UNKNOWN,
    BeliefKind,
    BeliefSpec,
    ResourceBeliefs,
    Unit,
)


class Op(StrEnum):
    EQ = "eq"
    NE = "ne"
    IN = "in"
    NOT_IN = "not_in"
    IS_TRUE = "is_true"
    IS_FALSE = "is_false"
    LTE = "lte"
    GTE = "gte"


# The largest whole number a float holds exactly.
MAX_LIMIT = 2**53

OPS: dict[BeliefKind, frozenset[Op]] = {
    BeliefKind.ENUM: frozenset({Op.EQ, Op.NE, Op.IN, Op.NOT_IN}),
    BeliefKind.BOOL: frozenset({Op.IS_TRUE, Op.IS_FALSE}),
    BeliefKind.NUMBER: frozenset({Op.LTE, Op.GTE}),
}


def ops_of(spec: BeliefSpec) -> frozenset[Op]:
    """The ops a condition on the belief may use; only a count can equal its limit."""
    return OPS[spec.kind] | {Op.EQ} if spec.unit is Unit.COUNT else OPS[spec.kind]


@dataclass(frozen=True)
class Predicate:
    belief: str
    op: Op
    # An enum member, a tuple of them, a `plans.bounds` key or a typed limit, or None for a bool test.
    value: str | tuple[str, ...] | float | None = None

    def as_json(self) -> dict[str, Any]:
        """The predicate as a plan row stores it."""
        out: dict[str, Any] = {"belief": self.belief, "op": self.op.value}
        if isinstance(self.value, tuple):
            out["value"] = list(self.value)
        elif isinstance(self.value, int | float):
            out["value"] = {"number": self.value}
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
        if BELIEFS[self.belief].kind is BeliefKind.NUMBER:
            limit = self.value if isinstance(self.value, int | float) else bounds[str(self.value)]
            if self.op is Op.EQ:
                return bool(actual == limit)
            return bool(actual <= limit if self.op is Op.LTE else actual >= limit)
        match self.op:
            case Op.EQ:
                return bool(actual == self.value)
            case Op.NE:
                return bool(actual != self.value)
            case Op.IN:
                return isinstance(self.value, tuple) and actual in self.value
            case Op.NOT_IN:
                return isinstance(self.value, tuple) and actual not in self.value
            case Op.IS_TRUE:
                return actual is True
            case Op.IS_FALSE:
                return actual is False
        return False


def _problem(index: int, text: str) -> str:
    return f"predicate {index}: {text}"


def _limit(value: Any, unit: Unit | None, bounds: Mapping[str, float]) -> tuple[Any, str | None]:
    """The `plans.bounds` key or typed number a number's value names, or why it names none."""
    if isinstance(value, dict) and set(value) == {"threshold"}:
        key = value["threshold"]
        if isinstance(key, str) and key in bounds:
            return key, None
        return None, f"{key!r} is not a plans.bounds key"
    if not (isinstance(value, dict) and set(value) == {"number"}):
        return None, "a number is compared with a limit"
    typed = value["number"]
    if isinstance(typed, bool) or not isinstance(typed, int | float):
        return None, "the limit is not a number"
    if unit is Unit.RATIO:
        return (typed, None) if 0 <= typed <= 1 else (None, "the limit must be from 0% to 100%")
    if not 0 <= typed <= MAX_LIMIT or typed != int(typed):
        return None, "the limit must be a whole number, 0 or more"
    return typed, None


def is_by_hand(raw: dict[str, Any]) -> bool:
    """Whether only a person may write or change the predicate: it holds a typed limit, a
    belief the drafter is not shown, or an op it may not use."""
    value = raw.get("value")
    spec = BELIEFS[raw["belief"]]
    typed = isinstance(value, dict) and "number" in value
    return typed or spec.by_hand or raw["op"] in ops_of(spec) - OPS[spec.kind]


def meaning_of(raw: dict[str, Any], bounds: Mapping[str, float]) -> str:
    """What the predicate says, equal for two that always hold together: a preset and its number
    typed, one list in another order, a count that is 0 and one that is at most 0."""
    op, value = raw["op"], raw.get("value")
    if isinstance(value, list):
        value = sorted(set(value))
    elif isinstance(value, dict):
        limit = value["number"] if "number" in value else bounds.get(value["threshold"])
        value = value if limit is None else float(limit)
        if value == 0 and op == Op.LTE and BELIEFS[raw["belief"]].unit is Unit.COUNT:
            op = Op.EQ.value
    return json.dumps({"belief": raw["belief"], "op": op, "value": value}, sort_keys=True)


def _one(
    index: int, raw: Any, bounds: Mapping[str, float], *, drafted: bool = False
) -> tuple[Predicate | None, list[str]]:
    if not isinstance(raw, dict):
        return None, [_problem(index, "is not an object")]
    extra = set(raw) - {"belief", "op", "value"}
    if extra:
        return None, [_problem(index, f"has unknown keys {sorted(extra)}")]
    belief = str(raw.get("belief"))
    spec = BELIEFS.get(belief)
    if spec is None:
        return None, [_problem(index, f"belief {belief!r} is not a verified belief")]
    try:
        op = Op(str(raw.get("op")))
    except ValueError:
        return None, [_problem(index, f"op {raw.get('op')!r} is not an op")]
    if drafted and is_by_hand(raw):
        return None, [_problem(index, "only a person may write this condition")]
    if op not in (OPS[spec.kind] if drafted else ops_of(spec)):
        return None, [_problem(index, f"op {op.value} does not apply to {belief}")]
    value = raw.get("value")
    match spec.kind:
        case BeliefKind.BOOL:
            if "value" in raw:
                return None, [_problem(index, "a bool test takes no value")]
            return Predicate(belief, op), []
        case BeliefKind.NUMBER:
            limit, why = _limit(value, spec.unit, bounds)
            if why is not None:
                return None, [_problem(index, why)]
            return Predicate(belief, op, limit), []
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


def lint(
    raw: Any, bounds: Mapping[str, float], max_predicates: int, *, drafted: bool = False
) -> list[str]:
    """Every reason `raw` is not a valid context; empty when it is. One the model `drafted` may
    hold only what the drafter is allowed to write."""
    if not isinstance(raw, list):
        return ["a context is a list of predicates"]
    if len(raw) > max_predicates:
        return [f"a context has at most {max_predicates} predicates"]
    problems: list[str] = []
    seen: set[Predicate] = set()
    for index, item in enumerate(raw):
        predicate, found = _one(index, item, bounds, drafted=drafted)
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
