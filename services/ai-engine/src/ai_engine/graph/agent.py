"""
The F15 agent graph (spec F15 §h.6): its route list and `agent_graph`,
compiled once at import. `tests/test_agent_graph.py` pins its edges.

1. The person's message is screened before any model call; a hit hands off.
2. The loops are choose_action → check → call_tool → choose_action and
   choose_action → check → choose_action. choose_action stops at its caps
   (steps, tool calls, tokens) without calling the model, and check at its
   refusal cap, and their limit outcomes leave the loop, so the graph is
   `Cycles.BOUNDED`.
6. check is the guard (ADR-0054): a reply, or an unresolved hand-off, needs a
   read aimed at each item it is about (R1); a change's target must come from
   this turn's results or the last card (R2).
3. A confirm route's 202 ends the turn: choose_action writes one closing note
   for the card, or none when nothing is left for it, and the person confirms
   the card. A change acts on one item a call (ADR-0052 decision 11).
4. A failure, an unknown write outcome, a refused token, or a write or a
   `hand_off` after an injection hit in a result hands off. No tool call is
   retried; an invalid model reply is asked again once, inside choose_action.
5. On the chat, the model may end the turn with `hand_off` (`needs_staff` for a
   change none of the tools makes, `unresolved` for a problem they did not resolve):
   it finishes with the model's text, which a failure's hand-off drops.
"""

from __future__ import annotations

from ai_engine.graph.agent_state import AgentState
from ai_engine.graph.build.builder import GraphBuilder
from ai_engine.graph.build.graph import Cycles
from ai_engine.graph.build.node import SingleExit
from ai_engine.graph.nodes.agent.call_tool import CallOutcome, call_tool
from ai_engine.graph.nodes.agent.check import CheckOutcome, check
from ai_engine.graph.nodes.agent.choose import ChooseOutcome, choose_action
from ai_engine.graph.nodes.agent.end import finish, hand_off
from ai_engine.graph.nodes.agent.screen import ScreenOutcome, screen_message

_agent = GraphBuilder(entry=screen_message, cycles=Cycles.BOUNDED)

# An injected message reaches no model.
_agent.route(screen_message, ScreenOutcome.INJECTION_DETECTED, hand_off)
_agent.route(screen_message, ScreenOutcome.CLEAR, choose_action)

# Every call, reply and hand-off on purpose passes the guard first (ADR-0054).
_agent.route(choose_action, ChooseOutcome.CALL_TOOL, check)
_agent.route(choose_action, ChooseOutcome.REPLY, check)
_agent.route(choose_action, ChooseOutcome.HAND_OFF, check)
_agent.route(check, CheckOutcome.CALL, call_tool)
# A reply, or a hand-off on purpose, ends the turn with the model's own text.
_agent.route(check, CheckOutcome.FINISH, finish)
# What is missing goes back to the next step as a result.
_agent.route(check, CheckOutcome.REFUSED, choose_action)
# Refused once more than the cap allows: a person, with nothing the model wrote.
_agent.route(check, CheckOutcome.UNMET, hand_off)
# A hand-off chosen after a result tripped the screen: its text and summary are dropped.
_agent.route(choose_action, ChooseOutcome.RESULT_FLAGGED, hand_off)
# Steps, tool calls or tokens used up: no made-up answer.
_agent.route(choose_action, ChooseOutcome.LIMIT_REACHED, hand_off)
# Jev chose the step below the floor: a person, before anything is done (ADR-0052).
_agent.route(choose_action, ChooseOutcome.LOW_CONFIDENCE, hand_off)
_agent.route(choose_action, ChooseOutcome.MODEL_FAILED, hand_off)
_agent.route(choose_action, ChooseOutcome.SCHEMA_INVALID, hand_off)

_agent.route(call_tool, CallOutcome.RESULT, choose_action)
_agent.route(call_tool, CallOutcome.DRAFTED, choose_action)
# A prepared change: its closing note, then the card.
_agent.route(call_tool, CallOutcome.AWAITING_CONFIRMATION, choose_action)
_agent.route(call_tool, CallOutcome.FAILED, hand_off)
# A write whose answer was lost is never sent again.
_agent.route(call_tool, CallOutcome.OUTCOME_UNKNOWN, hand_off)

_agent.route(finish, SingleExit.DONE, _agent.end)
_agent.route(hand_off, SingleExit.DONE, _agent.end)
agent_graph = _agent.compile(AgentState)


# Backstop when max_steps is None; the turn is still bounded by max_model_tokens.
_UNBOUNDED_RECURSION_LIMIT = 10_000


def recursion_limit(max_steps: int | None) -> int:
    """LangGraph's step cap for a turn: a backstop above the graph's own limits."""
    if max_steps is None:
        return _UNBOUNDED_RECURSION_LIMIT
    return 3 * max_steps + 8
