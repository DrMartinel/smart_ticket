"""Chooses the workflow a ticket enters at handoff, and finds the tickets two workflows' triggers
would tie on (ADR-0058). Pure."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from apps.lifecycle.domain.vocabulary import Fallback

if TYPE_CHECKING:
    from apps.lifecycle.models import WorkflowTrigger


@dataclass(frozen=True)
class Selection:
    """The workflow chosen, none to stay in the current one, the trigger or fallback that chose it,
    and the workflows whose triggers tie with it, if any."""

    workflow_id: uuid.UUID | None
    # The trigger's id, or `default` or `current`.
    selected_by: str
    trigger: WorkflowTrigger | None = None
    tied: tuple[uuid.UUID, ...] = ()


@dataclass(frozen=True)
class Tie:
    """A ticket's keys, none for a value no trigger names, and the workflows whose most specific
    triggers both match it."""

    category: str | None
    branch: str | None
    priority: str | None
    workflow_ids: tuple[uuid.UUID, ...]


def most_specific(
    triggers: Iterable[WorkflowTrigger],
    category: str | None,
    branch: str | None,
    priority: str | None,
) -> list[WorkflowTrigger]:
    """The matching triggers that set the most keys."""
    matching = [t for t in triggers if t.matches(category, branch, priority)]
    if not matching:
        return []
    best = max(t.specificity() for t in matching)
    return [t for t in matching if t.specificity() == best]


def select_workflow(
    triggers: Iterable[WorkflowTrigger],
    category: str | None,
    branch: str | None,
    priority: str | None,
    *,
    default_workflow: uuid.UUID,
    include_inactive: bool = False,
) -> Selection:
    """The workflow of the most specific active trigger that matches (any trigger, with
    `include_inactive`, noting a tie between workflows); else the default one for a ticket with a
    category, and its current one for a ticket without."""
    considered = [t for t in triggers if t.is_active or include_inactive]
    top = most_specific(considered, category, branch, priority)
    if top:
        chosen = min(top, key=lambda t: (str(t.workflow_id), str(t.id)))
        workflows = sorted({t.workflow_id for t in top}, key=str)
        return Selection(
            chosen.workflow_id,
            str(chosen.id),
            chosen,
            tuple(workflows) if len(workflows) > 1 else (),
        )
    if category is None:
        return Selection(None, Fallback.CURRENT.value)
    return Selection(default_workflow, Fallback.DEFAULT.value)


def ties(triggers: Sequence[WorkflowTrigger]) -> list[Tie]:
    """Every ticket the active triggers would send to more than one workflow, with a key no
    trigger names standing for every value no trigger names."""
    active = [t for t in triggers if t.is_active]
    if not active:
        return []
    named = [
        sorted({k for k in values if k is not None}) for values in zip(*(t.keys() for t in active))
    ]
    found: list[Tie] = []
    for keys in itertools.product(*([None, *values] for values in named)):
        category, branch, priority = keys
        workflows = {t.workflow_id for t in most_specific(active, category, branch, priority)}
        if len(workflows) > 1:
            found.append(Tie(category, branch, priority, tuple(sorted(workflows, key=str))))
    return found
