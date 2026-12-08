"""
CheckNode: the guard between a step's proposed action and its effect (ADR-0054). It refuses a
reply, or a hand-off for an unresolved problem, that rests on no read of what it is about
(R1), and a change whose target no result this turn issued and no last card offered (R2). A
refusal goes back to the step as a result; past the cap, the turn hands off.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from string import Formatter
from typing import Any, Literal

from ai_engine.agent.tools import TOOLS
from ai_engine.graph.agent_state import (
    AgentChoice,
    AgentState,
    AgentStopReason,
    Exchange,
    GuardRefusal,
)
from ai_engine.graph.build.node import BaseNode

_REFUSED = 409


class CheckOutcome(StrEnum):
    CALL = "Call"
    FINISH = "Finish"
    REFUSED = "Refused"
    UNMET = "Unmet"


class CheckNode(BaseNode[AgentState]):
    """Passes a step's action through, or refuses it with what is missing."""

    Outcome = CheckOutcome
    limits = frozenset({CheckOutcome.UNMET})

    def __call__(self, state: AgentState) -> dict[str, Any]:
        if state.awaiting_confirmation and state.pending_call is None:
            return {}
        call = state.pending_call
        if call is not None:
            tool = TOOLS[call.tool]
            missing = (
                self.untraced_target(state, call.tool, call.arguments)
                if tool.writes and not state.result_flagged
                else None
            )
        elif state.stop_reason is None and not state.choices:
            missing = self.unread_item(state)
        elif state.stop_reason is AgentStopReason.UNRESOLVED:
            missing = self.unread_item(state)
        else:
            missing = None
        return {} if missing is None else self.refuse(state, missing)

    def decide(self, state: AgentState) -> CheckOutcome:
        if state.stop_reason is AgentStopReason.GUARD_UNMET:
            return CheckOutcome.UNMET
        if state.pending_call is not None:
            return CheckOutcome.CALL
        if state.reply or state.stop_reason is not None or state.awaiting_confirmation:
            return CheckOutcome.FINISH
        return CheckOutcome.REFUSED

    def unread_item(self, state: AgentState) -> _Missing | None:
        """R1: what a reply is about that no successful read this turn aimed at."""
        refs = {(item.kind, item.id): ref for ref, item in state.refs.items()}
        for item in self.items_about(state):
            ref = refs.get((item.kind, item.id))
            if not any(self.reads(exchange, item, ref) for exchange in state.exchanges):
                message = f"Nothing this turn has read {item.label}. Read it before answering."
                return _Missing("R1", item.label, message)
        return None

    def untraced_target(
        self, state: AgentState, tool: str, arguments: dict[str, Any]
    ) -> _Missing | None:
        """R2: a target id of a change that no result this turn issued and no last card offered."""
        seen = {item.id for item in state.refs.values()} | {item.id for item in _last_card(state)}
        names = [name for _, name, _, _ in Formatter().parse(TOOLS[tool].path) if name]
        for name in names:
            value = str(arguments.get(name, ""))
            if value not in seen:
                message = (
                    f"{name} {value} was not returned by a read this turn or offered on the last "
                    "card. Read the person's items, or ask which one they mean."
                )
                return _Missing("R2", value, message)
        return None

    def items_about(self, state: AgentState) -> list[AgentChoice]:
        """The items the reply is about: those it declares, those the message names, and the
        last card's item the person pressed."""
        text = state.message_masked.lower()
        declared = [state.refs[ref] for ref in state.about if ref in state.refs]
        named = [item for item in state.refs.values() if _mentions(text, item)]
        pressed = [c for c in _last_card(state) if c.label.strip() == state.message_masked.strip()]
        found: dict[tuple[str, str], AgentChoice] = {}
        for item in (*declared, *named, *pressed):
            found.setdefault((item.kind, item.id), item)
        return list(found.values())

    def reads(self, exchange: Exchange, item: AgentChoice, ref: str | None) -> bool:
        """Whether `exchange` is a successful read whose arguments hold the item's id or name, or
        whose result holds the item's own row (its `ref`); a label naming it is not a read."""
        tool = TOOLS.get(exchange.tool)
        if tool is None or tool.writes or not 200 <= exchange.status < 300:
            return False
        values = set(_leaves(exchange.arguments))
        if item.id in values or bool(_name(item)) and _name(item) in values:
            return True
        return ref is not None and ref in _row_refs(exchange.result)

    def refuse(self, state: AgentState, missing: _Missing) -> dict[str, Any]:
        """The refusal, recorded, as a result for the next step, or the hand-off past the cap."""
        refusal = GuardRefusal(step=state.model_calls, rule=missing.rule, subject=missing.subject)
        cleared: dict[str, Any] = {
            "pending_call": None,
            "reply": "",
            "choices": [],
            "proposed_handoff_summary": None,
            "proposed_ticket_subject": None,
            "proposed_ticket_body": None,
            "refusals": [*state.refusals, refusal],
        }
        if state.guard_refusals >= state.limits.max_guard_refusals:
            return {**cleared, "stop_reason": AgentStopReason.GUARD_UNMET}
        result = {"code": "not_done", "message": missing.message}
        exchange = Exchange(tool="check", arguments={}, status=_REFUSED, result=result)
        return {
            **cleared,
            "stop_reason": None,
            "exchanges": [*state.exchanges, exchange],
            "guard_refusals": state.guard_refusals + 1,
        }


@dataclass(frozen=True)
class _Missing:
    """What the guard found missing: the rule, its subject and the sentence the step reads."""

    rule: Literal["R1", "R2"]
    subject: str
    message: str


def _last_card(state: AgentState) -> list[AgentChoice]:
    """The items the previous turn's card offered."""
    return list(state.earlier_turns[-1].choices) if state.earlier_turns else []


def _name(item: AgentChoice) -> str:
    """An item's name: its label without the id it ends with, or none when the label is the id."""
    return "" if item.label == item.id else item.label.rsplit(" (", 1)[0]


def _mentions(text: str, item: AgentChoice) -> bool:
    """Whether lower-cased `text` holds the item's id or name as a whole word."""
    for value in (item.id, _name(item)):
        if value and re.search(rf"(?<![\w-]){re.escape(value.lower())}(?![\w-])", text):
            return True
    return False


def _row_refs(value: Any) -> Iterator[str]:
    """The `ref` of every row in a result, however deep; the `refs` a label set issues are not
    rows."""
    if isinstance(value, dict):
        if isinstance(ref := value.get("ref"), str):
            yield ref
        for inner in value.values():
            yield from _row_refs(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _row_refs(inner)


def _leaves(value: Any) -> Iterator[str]:
    """Every string in `value`, however deep."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for inner in value.values():
            yield from _leaves(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _leaves(inner)


check = CheckNode()
