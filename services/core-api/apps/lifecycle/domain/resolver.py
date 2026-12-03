"""Decides whether a move is allowed, by which transition, and what runs when it is taken. Pure."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from apps.lifecycle.models import Transition, Workflow, WorkflowAction, WorkflowStatus
from apps.lifecycle.domain.effects import MoveEffect
from apps.lifecycle.domain.errors import LifecycleError
from apps.lifecycle.domain.vocabulary import (
    GOVERNED_TRIGGERS,
    Direction,
    FailureCode,
    Phase,
    Position,
    TransitionPolicy,
    Trigger,
)


@dataclass(frozen=True)
class Resolution:
    """How a move is taken: by `transition` in `direction`, or by none."""

    transition: Transition | None
    direction: Direction | None


@dataclass(frozen=True)
class MoveOption:
    """A status a ticket may move to now, and the transition that leads there, if any."""

    status: WorkflowStatus
    transition: Transition | None
    direction: Direction | None
    # The active rules of the transition, and whether the ticket's fields meet each.
    needs: tuple[MoveNeed, ...] = ()
    # Whether this is the move a ticket here usually takes.
    is_usual: bool = False
    # What its actions do besides the status change.
    effects: tuple[MoveEffect, ...] = ()

    @property
    def name(self) -> str | None:
        """What the move is called: a two-way transition's way back is named by where it leads."""
        if self.transition is None:
            return None
        if self.direction is Direction.REVERSE:
            return f"Back to {self.status.name}"
        return self.transition.name

    @property
    def waits(self) -> bool:
        """Whether its actions must succeed before the ticket moves."""
        actions = list(self.transition.actions.all()) if self.transition else []
        return any(p.phase is Phase.BEFORE for p in plan_runs(actions, []))


@dataclass(frozen=True)
class MoveNeed:
    """One rule a ticket's field must meet before a move."""

    field_id: str
    rule: str
    params: dict[str, Any]
    is_met: bool


@dataclass(frozen=True)
class MapStep:
    """A status on a workflow's main line, and the ones that branch off it."""

    status: WorkflowStatus
    side: list[WorkflowStatus] = field(default_factory=list)


@dataclass(frozen=True)
class PlannedRun:
    action: WorkflowAction
    phase: Phase


def find_transition(
    transitions: Sequence[Transition], current: WorkflowStatus, target: WorkflowStatus
) -> Resolution | None:
    """The transition that takes a ticket from `current` to `target`, if one is modelled."""
    for transition in transitions:
        direction = transition.direction_from(current.id)
        if direction is not None and transition.destination_from(current.id) == target.id:
            return Resolution(transition, direction)
    return None


def path_to(
    transitions: Sequence[Transition],
    statuses: Sequence[WorkflowStatus],
    current: WorkflowStatus,
    target: WorkflowStatus,
) -> list[WorkflowStatus] | None:
    """The fewest statuses a ticket at `current` enters to reach `target` by modelled transitions,
    `target` last and no pipeline status on the way; None when no path leads there."""
    by_id = {s.id: s for s in statuses}
    came_from: dict[Any, Any] = {current.id: None}
    frontier = [current.id]
    while frontier and target.id not in came_from:
        reached = []
        for here in frontier:
            for transition in transitions:
                if transition.direction_from(here) is None:
                    continue
                there = transition.destination_from(here)
                status = by_id.get(there)
                if there in came_from or status is None:
                    continue
                if status.is_pipeline and there != target.id:
                    continue
                came_from[there] = here
                reached.append(there)
        frontier = reached
    if target.id not in came_from:
        return None
    path = []
    step = target.id
    while step != current.id:
        path.append(by_id[step])
        step = came_from[step]
    return path[::-1]


def resolve(
    *,
    current: WorkflowStatus | None,
    target: WorkflowStatus,
    workflow: Workflow,
    transitions: Sequence[Transition],
    trigger: Trigger,
) -> Resolution | None:
    """How the move from `current` to `target` is taken, None when the ticket is already there."""
    if target.workflow_id != workflow.id:
        raise LifecycleError(
            422, FailureCode.STATUS_NOT_IN_WORKFLOW, f"{target.name!r} is not in {workflow.name!r}"
        )
    governed = trigger in GOVERNED_TRIGGERS
    if governed and current is not None and current.is_triage:
        raise LifecycleError(
            409, FailureCode.TICKET_IN_TRIAGE, f"the ticket is at {current.key!r}, owned by triage"
        )
    if governed and target.is_pipeline:
        raise LifecycleError(
            422,
            FailureCode.PIPELINE_STATUS_TARGET,
            f"only the triage pipeline moves a ticket into {target.key!r}",
        )
    if current is not None and current.id == target.id:
        return None
    if current is None or not governed:
        return Resolution(None, None)

    found = find_transition(transitions, current, target)
    if found is not None:
        return found
    if trigger is Trigger.FORCE or workflow.transition_policy == TransitionPolicy.OPEN.value:
        return Resolution(None, None)
    raise LifecycleError(
        422,
        FailureCode.TRANSITION_NOT_ALLOWED,
        f"no transition from {current.name!r} to {target.name!r}",
        details={
            "from": str(current.id),
            "to": str(target.id),
            "allowed": [
                str(t.destination_from(current.id))
                for t in transitions
                if t.direction_from(current.id) is not None
            ],
        },
    )


def allowed_moves(
    *,
    current: WorkflowStatus | None,
    workflow: Workflow,
    statuses: Sequence[WorkflowStatus],
    transitions: Sequence[Transition],
) -> list[MoveOption]:
    """The statuses a person may move a ticket at `current` to, in workflow order."""
    if current is not None and current.is_triage:
        return []
    options = []
    for status in statuses:
        if status.is_pipeline or (current is not None and status.id == current.id):
            continue
        found = find_transition(transitions, current, status) if current is not None else None
        if found is not None:
            options.append(MoveOption(status, found.transition, found.direction))
        elif current is None or workflow.transition_policy == TransitionPolicy.OPEN.value:
            options.append(MoveOption(status, None, None))
    return options


def workflow_map(
    *,
    workflow: Workflow,
    statuses: Sequence[WorkflowStatus],
    transitions: Sequence[Transition],
) -> list[MapStep]:
    """The workflow's shortest way from handoff to resolved, each step with the statuses that
    branch off it."""
    working = [s for s in statuses if not s.is_pipeline and not s.is_completed]
    completed = [s for s in statuses if s.is_completed and not s.is_pipeline]
    entry = next((s for s in statuses if s.is_handoff), None)
    paths = [
        path
        for target in completed
        if entry is not None and (path := path_to(transitions, statuses, entry, target))
    ]
    if not paths:
        return [MapStep(s) for s in [*working, *completed[:1]]]
    steps = [MapStep(s) for s in min(paths, key=len)]
    on_line = {step.status.id: step for step in steps}
    for status in working:
        if status.id in on_line:
            continue
        path = path_to(transitions, statuses, entry, status) if entry is not None else None
        if path is None and workflow.transition_policy != TransitionPolicy.OPEN.value:
            continue
        parent = next((on_line[s.id] for s in reversed(path or []) if s.id in on_line), steps[0])
        parent.side.append(status)
    return steps


def usual_move(
    current: WorkflowStatus | None, options: Sequence[MoveOption], steps: Sequence[MapStep]
) -> MoveOption | None:
    """The move nearest ahead on the main line, else to a completed status, else the first."""
    place = {step.status.id: i for i, step in enumerate(steps)}
    here = place.get(current.id, -1) if current is not None else -1
    ahead = [o for o in options if place.get(o.status.id, -1) > here]
    if ahead:
        return min(ahead, key=lambda o: place[o.status.id])
    return next((o for o in options if o.status.is_completed), options[0] if options else None)


def plan_runs(
    transition_actions: Sequence[WorkflowAction], status_actions: Sequence[WorkflowAction]
) -> list[PlannedRun]:
    """The active actions a move runs, in execution order: before, enter, after."""

    def ordered(actions: Sequence[WorkflowAction]) -> list[WorkflowAction]:
        return sorted((a for a in actions if a.is_active), key=lambda a: (a.sort_order, str(a.id)))

    moving = ordered(transition_actions)
    before = [a for a in moving if a.position in (Position.BEFORE.value, Position.BOTH.value)]
    after = [a for a in moving if a.position in (Position.AFTER.value, Position.BOTH.value)]
    return (
        [PlannedRun(a, Phase.BEFORE) for a in before]
        + [PlannedRun(a, Phase.ENTER) for a in ordered(status_actions)]
        + [PlannedRun(a, Phase.AFTER) for a in after]
    )
