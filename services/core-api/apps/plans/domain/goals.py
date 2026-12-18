"""Each goal: the verified beliefs that confirm it is wanted, and the change a re-check must show
for it to be reached (F23 BR-F23-02)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from apps.infra.domain.vocabulary import CueChange, ResourceKind
from apps.plans.domain.beliefs import ResourceBeliefs
from apps.plans.domain.vocabulary import Goal


@dataclass(frozen=True)
class GoalSpec:
    kind: ResourceKind
    confirmed: Callable[[ResourceBeliefs], bool]
    # The cue a re-check reads again, and the only change that counts as reached.
    success_template: str
    success_change: CueChange
    # The infra change a plan for this goal may send.
    change: str


def _server_stopped(b: ResourceBeliefs) -> bool:
    return (
        b.kind == ResourceKind.SERVER.value
        and b.get("server.state.concern") == "danger"
        and b.get("server.status") == "SHUTOFF"
    )


GOALS: dict[Goal, GoalSpec] = {
    Goal.SERVER_RUNNING: GoalSpec(
        kind=ResourceKind.SERVER,
        confirmed=_server_stopped,
        success_template="server.state",
        success_change=CueChange.CLEARED,
        change="start",
    ),
}
