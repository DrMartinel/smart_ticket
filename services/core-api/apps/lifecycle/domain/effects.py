"""What a move's actions do that the person making it should know first. Pure."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from apps.lifecycle.models import WorkflowAction
from apps.lifecycle.domain.vocabulary import ActionCode
from apps.lifecycle.utils.templates import render
from apps.tickets.models import CommentVisibility


class EffectKind(StrEnum):
    OWNER = "owner"
    CUSTOMER = "customer"
    EMAIL = "email"


@dataclass(frozen=True)
class MoveEffect:
    """One thing a move does besides changing the status, in words."""

    kind: EffectKind
    text: str


def move_effects(
    actions: Sequence[WorkflowAction], variables: Mapping[str, str], *, owned: bool
) -> tuple[MoveEffect, ...]:
    """The owner changes, customer messages and emails `actions` make, in order. A custom field
    reads as its name, since the move may still set it."""
    shown = {
        path: f"[{path.removeprefix('field.')}]" if path.startswith("field.") else value
        for path, value in variables.items()
    }
    found = (effect(action, shown, owned=owned) for action in actions)
    return tuple(e for e in found if e is not None)


def effect(
    action: WorkflowAction, variables: Mapping[str, str], *, owned: bool
) -> MoveEffect | None:
    params = render(action.params, variables, [])
    match ActionCode(action.action):
        case ActionCode.ASSIGN_USER:
            return MoveEffect(EffectKind.OWNER, f"Gives the ticket to {params.get('username')}")
        case ActionCode.ASSIGN_TEAM if not owned or params.get("replace_owner"):
            team = f"Moves the ticket to team {params.get('team')}"
            who = ", and picks a person there" if params.get("pick_member") else ""
            return MoveEffect(EffectKind.OWNER, team + who)
        case ActionCode.ADD_COMMENT if params.get("visibility") == CommentVisibility.PUBLIC.value:
            return MoveEffect(EffectKind.CUSTOMER, str(params.get("body", "")))
        case ActionCode.SEND_EMAIL:
            to = str(params.get("to", "")).strip()
            if to and to == variables.get("ticket.reporterEmail"):
                return MoveEffect(EffectKind.CUSTOMER, str(params.get("body", "")))
            return MoveEffect(EffectKind.EMAIL, f"Emails {to}") if to else None
    return None
