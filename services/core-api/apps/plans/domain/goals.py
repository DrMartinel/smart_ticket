"""Each goal: the verified beliefs that confirm it is wanted, and the change a re-check must show
for it to be reached (F23 BR-F23-02)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from apps.infra.domain.changes import InfraChange
from apps.infra.domain.vocabulary import CueChange, ResourceKind
from apps.plans.domain.beliefs import ResourceBeliefs
from apps.plans.domain.vocabulary import Goal


@dataclass(frozen=True)
class GoalSpec:
    kind: ResourceKind
    confirmed: Callable[[ResourceBeliefs], bool]
    # Whether the resource is safe to act on, whatever a plan's context says.
    safe: Callable[[ResourceBeliefs], bool]
    # The cue a re-check reads again, and the only change that counts as reached.
    success_template: str
    success_change: CueChange
    # The infra change a plan for this goal may send.
    change: InfraChange
    # The changes that bring the goal about, whoever sends them.
    fixed_by: frozenset[InfraChange]
    # The change in a ticket's note: "sent a reboot", "could not be rebooted", "reboot it yourself".
    noun: str
    done: str
    verb: str
    # How the resource reads while the goal is not reached.
    unmet: str


def _server_stopped(b: ResourceBeliefs) -> bool:
    return (
        b.kind == ResourceKind.SERVER.value
        and b.get("server.state.concern") == "danger"
        and b.get("server.status") == "SHUTOFF"
    )


def _server_startable(b: ResourceBeliefs) -> bool:
    return (
        b.get("server.fault.present") is False
        and b.get("server.host_up") is True
        and b.stopped_by_someone is False
    )


def _server_crashed(b: ResourceBeliefs) -> bool:
    return (
        b.kind == ResourceKind.SERVER.value
        and b.get("server.state.concern") == "danger"
        and b.get("server.status") == "ERROR"
    )


def _server_rebootable(b: ResourceBeliefs) -> bool:
    return b.get("server.host_up") is True and b.stopped_by_someone is False


GOALS: dict[Goal, GoalSpec] = {
    Goal.SERVER_RUNNING: GoalSpec(
        kind=ResourceKind.SERVER,
        confirmed=_server_stopped,
        safe=_server_startable,
        success_template="server.state",
        success_change=CueChange.CLEARED,
        change=InfraChange.START,
        fixed_by=frozenset({InfraChange.START}),
        noun="a start",
        done="started",
        verb="start",
        unmet="it is still stopped",
    ),
    Goal.SERVER_RECOVERED: GoalSpec(
        kind=ResourceKind.SERVER,
        confirmed=_server_crashed,
        safe=_server_rebootable,
        success_template="server.state",
        success_change=CueChange.CLEARED,
        change=InfraChange.HARD_REBOOT,
        fixed_by=frozenset({InfraChange.HARD_REBOOT, InfraChange.START}),
        noun="a reboot",
        done="rebooted",
        verb="reboot",
        unmet="it is still not running",
    ),
}


def goal_of(change: str) -> Goal | None:
    """The goal whose plan sends `change`, or None."""
    return next((g for g, spec in GOALS.items() if spec.change == change), None)
