"""What a plan's correct starts covered: for each belief, the kinds of value staff started a server
under often enough. A plan acts only inside it (F23 BR-F23-14). Pure: no I/O."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from apps.plans.domain.beliefs import BELIEFS, UNKNOWN, ResourceBeliefs

UNREAD = "unread"

# Belief name → the kinds of value covered.
Coverage = Mapping[str, tuple[str, ...]]


def kind_of(value: Any, bounds: Mapping[str, float]) -> str:
    """The value itself, or the range between two bounds a number falls in."""
    if value is None or value == UNKNOWN:
        return UNREAD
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
        seen = Counter(kind_of(r.get(belief), bounds) for r in fixed)
        out[belief] = sorted(kind for kind, n in seen.items() if n >= floor)
    return out


def is_covered(beliefs: ResourceBeliefs, covered: Coverage, bounds: Mapping[str, float]) -> bool:
    """Whether every belief about the resource has a covered kind of value."""
    return all(kind_of(beliefs.get(b), bounds) in covered.get(b, ()) for b in BELIEFS)
