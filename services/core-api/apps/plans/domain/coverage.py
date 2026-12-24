"""What a plan's correct starts covered: for each belief, the kinds of value staff started a server
under often enough. A plan acts only inside it (F23 BR-F23-14). Pure: no I/O."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from apps.plans.domain.beliefs import BELIEFS, UNKNOWN, BeliefKind, ResourceBeliefs

UNREAD = "unread"
READ = "read"

# Belief name → the kinds of value covered.
Coverage = Mapping[str, Sequence[str]]


def kind_of(belief: str, value: Any, bounds: Mapping[str, float]) -> str:
    """The value itself, or the range between two bounds a number falls in; a number only a
    person sets a limit for is just read, and an on-demand verdict nobody asked for is no problem."""
    spec = BELIEFS[belief]
    if value is None and spec.on_demand:
        return "none"
    if value is None or value == UNKNOWN:
        return UNREAD
    if spec.by_hand and spec.kind is BeliefKind.NUMBER:
        return READ
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        for bound in sorted(bounds.values()):
            if value <= bound:
                return f"up to {bound:g}"
        return "above every bound"
    return str(value)


def coverage_of(
    fixed: list[ResourceBeliefs], bounds: Mapping[str, float], floor: int
) -> dict[str, list[str]]:
    """For each belief, the kinds of value at least `floor` of the resources in `fixed` had."""
    out = {}
    for belief in BELIEFS:
        seen = Counter(kind_of(belief, r.get(belief), bounds) for r in fixed)
        out[belief] = sorted(kind for kind, n in seen.items() if n >= floor)
    return out


def is_covered(beliefs: ResourceBeliefs, covered: Coverage, bounds: Mapping[str, float]) -> bool:
    """Whether every belief `covered` records has a covered kind of value on the resource; one
    added after the approval is not checked, and an empty record covers nothing."""
    return bool(covered) and all(
        kind_of(b, beliefs.get(b), bounds) in covered[b] for b in BELIEFS if b in covered
    )
