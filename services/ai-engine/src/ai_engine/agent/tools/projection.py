"""
What a tool result may show the model (BR-F15-09, BR-F15-10, BR-F15-21): people
as `you` / `someone else` / `none`, text others wrote wrapped as untrusted,
`[withheld]` for text whose masking failed or that a reviewer holds back, and a
ref (`item_N`) on every item the person could pick.
"""

from __future__ import annotations

import re
from typing import Any

from ai_engine.agent.tools.tool import Context
from ai_engine.graph.agent_state import AgentChoice
from ai_engine.graph.nodes.injection_patterns import matches

WITHHELD = "[withheld]"
UNTRUSTED = "untrusted_text"
MASKED_LEVELS = frozenset({"routine", "sensitive", "critical"})
_SEPARATORS = re.compile(r"[._-]+")
_CASE_BREAK = re.compile(r"(?<=[a-z])(?=[A-Z])")


def screened(text: str) -> bool:
    """Whether the injection screen finds anything in `text`, or in `text` with its dots,
    hyphens, underscores and lower-to-upper case breaks read as spaces."""
    spaced = _CASE_BREAK.sub(" ", _SEPARATORS.sub(" ", text))
    return bool(matches(text) or matches(spaced))


def untrusted(text: str | None) -> dict[str, str] | None:
    """Wraps text someone other than the user wrote."""
    return None if text is None else {UNTRUSTED: text}


def ref(context: Context, kind: str, item_id: str, label: str) -> str:
    """The turn's ref for an item the person could pick; the same item keeps its first ref and
    label for the rest of the turn."""
    for name, item in context.refs.items():
        if (item.kind, item.id) == (kind, item_id):
            return name
    name = f"item_{len(context.refs) + 1}"
    context.refs[name] = AgentChoice(kind=kind, id=item_id, label=label)
    return name


def person(who: object | None, me: object | None) -> str:
    """A person as the model sees them."""
    if who is None:
        return "none"
    return "you" if me is not None and str(who) == str(me) else "someone else"


def handle(who: object | None, context: Context) -> str:
    """A turn-stable handle (`you`, `none`, or `person_N`) so the model distinguishes people
    without ever seeing a name or username (BR-F16-04)."""
    if who is None:
        return "none"
    who_str = str(who)
    if (context.actor_username and who_str == context.actor_username) or (
        context.actor_id is not None and who_str == str(context.actor_id)
    ):
        return "you"
    for name, username in context.handles.items():
        if username == who_str:
            return name
    name = f"person_{len(context.handles) + 1}"
    context.handles[name] = who_str
    return name


def flagged(result: Any) -> bool:
    """Whether any untrusted text in `result` is `screened`."""
    if isinstance(result, dict):
        if isinstance(text := result.get(UNTRUSTED), str) and screened(text):
            return True
        return any(flagged(value) for value in result.values())
    if isinstance(result, list):
        return any(flagged(value) for value in result)
    return False


def refusal(body: Any) -> dict[str, Any]:
    """A coded error body (BR-X-08) as the model sees it."""
    if isinstance(body, dict) and "code" in body:
        return {"code": body["code"], "message": body.get("message", "")}
    return {"code": "refused", "message": ""}
