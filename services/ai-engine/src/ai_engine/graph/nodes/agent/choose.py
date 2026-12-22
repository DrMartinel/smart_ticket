"""
ChooseActionNode: one model call per step, which names one tool call, replies
(with choices the turn's results offered, if any) or, on the chat, hands off
on purpose (FR-F15-014, FR-F15-024), and one more when that reply is invalid.
The reply is a closed union, validated here; the arguments are validated
against the named tool's input, and the choices against the turn's refs.
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, TypeAdapter, ValidationError

from ai_engine.agent.tools import for_surface
from ai_engine.agent.tools.infra import CATALOG_TOOLS
from ai_engine.agent.tools.tool import Tool, ToolInput
from ai_engine.core.config import settings
from ai_engine.core.prompts import AGENT_DECIDE_QUESTION, AGENT_PROMPT, AGENT_WRITE_PROMPTS
from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import AllLLMDownError, BlankReplyError
from ai_engine.graph.agent_state import AgentDecision, AgentState, AgentStopReason, PendingCall
from ai_engine.graph.build.node import BaseNode

logger = logging.getLogger(__name__)

ReplyText = Annotated[str, Field(min_length=1, max_length=4000)]
# A drafted ticket's subject and body, within what a submitted ticket may hold.
TicketSubject = Annotated[str, Field(min_length=3, max_length=200)]
TicketBody = Annotated[str, Field(min_length=10, max_length=4000)]


class CallTool(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    arguments: dict[str, Any] = {}


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply: ReplyText
    proposed_choices: list[str] = []
    # The refs of the items the text talks about (ADR-0054 R1).
    proposed_about: list[str] = []

    @property
    def text(self) -> str:
        """The message to the person."""
        return self.reply


class HandOff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hand_off: ReplyText
    proposed_handoff_summary: str = Field(min_length=1)
    # The ticket the person is offered, drafted for them to check and send.
    proposed_ticket_subject: TicketSubject
    proposed_ticket_body: TicketBody
    # A change none of the tools makes, or a problem the tools and pages did not resolve.
    proposed_reason: Literal["change", "unresolved"] = "change"
    # The refs of the items the text talks about (ADR-0054 R1).
    proposed_about: list[str] = []

    @property
    def text(self) -> str:
        """The message to the person."""
        return self.hand_off


# The key that names each action; a reply carries exactly one of them.
_KEYS = ("tool", "reply", "hand_off")


def _action_key(value: Any) -> str | None:
    """The one action key `value` carries; none when it carries none or several."""
    present = [k for k in _KEYS if (k in value if isinstance(value, dict) else hasattr(value, k))]
    return present[0] if len(present) == 1 else None


_ACTION: TypeAdapter[CallTool | Reply | HandOff] = TypeAdapter(
    Annotated[
        Annotated[CallTool, Tag("tool")]
        | Annotated[Reply, Tag("reply")]
        | Annotated[HandOff, Tag("hand_off")],
        Discriminator(_action_key),
    ]
)
# The shapes each surface may answer with: the console has no hand-off (BR-F15-23).
_SCHEMAS = {
    "chat": _ACTION.json_schema(),
    "console": TypeAdapter(
        Annotated[
            Annotated[CallTool, Tag("tool")] | Annotated[Reply, Tag("reply")],
            Discriminator(_action_key),
        ]
    ).json_schema(),
}
# The options Jev may choose besides a tool (ADR-0052), and the shape the writer answers each with.
_REPLY, _HAND_OFF = "reply", "hand_off"
_WRITTEN = {
    _REPLY: TypeAdapter(Reply).json_schema(),
    _HAND_OFF: TypeAdapter(HandOff).json_schema(),
}


class ChooseOutcome(StrEnum):
    CALL_TOOL = "CallTool"
    REPLY = "Reply"
    HAND_OFF = "HandOff"
    RESULT_FLAGGED = "ResultFlagged"
    LIMIT_REACHED = "LimitReached"
    LOW_CONFIDENCE = "LowConfidence"
    MODEL_FAILED = "ModelFailed"
    SCHEMA_INVALID = "SchemaInvalid"


_LIMIT_REASONS = {AgentStopReason.STEP_LIMIT, AgentStopReason.TOOL_LIMIT, AgentStopReason.BUDGET}


_WRONG_SHAPE = (
    'Reply with one JSON object in one of the shapes: {"tool": "<tool name>", '
    '"arguments": {...}}, {"reply": "...", "proposed_choices": ["item_1", ...]} '
    "(proposed_choices is optional), or, on the chat only, "
    '{"hand_off": "...", "proposed_handoff_summary": "...", "proposed_ticket_subject": "...", '
    '"proposed_ticket_body": "..."}.'
)
_UNKNOWN_TOOL = "The tool you named is not among the tools listed. Use only those."
_NO_HAND_OFF = "hand_off is not available here. Tell the person in a reply instead."
_BLANK_HAND_OFF = (
    "A hand_off needs a message for the person, a proposed_handoff_summary, and a "
    "proposed_ticket_subject and proposed_ticket_body."
)


class TurnOverdueError(Exception):
    """The turn ran past its deadline."""


class ChooseActionNode(BaseNode[AgentState]):
    """Asks the model for its next action, unless the turn has reached a cap."""

    Outcome = ChooseOutcome
    limits = frozenset({ChooseOutcome.LIMIT_REACHED})

    def __call__(self, state: AgentState) -> dict[str, Any]:
        if state.deadline is not None and time.monotonic() >= state.deadline:
            raise TurnOverdueError(f"agent turn {state.turn_id} ran past its deadline")
        caps = state.limits
        pending_count = sum(1 for s in state.steps if s.outcome == "confirmation_required")
        if state.awaiting_confirmation and pending_count >= caps.max_actions:
            return self.closing_note(state)
        if state.model_calls >= caps.max_steps:
            return {"pending_call": None, "stop_reason": AgentStopReason.STEP_LIMIT}
        if state.tokens_in + state.tokens_out >= caps.max_model_tokens:
            return {"pending_call": None, "stop_reason": AgentStopReason.BUDGET}

        tools = for_surface(state.surface)
        offered = {
            n: t
            for n, t in tools.items()
            if not (state.result_flagged and t.writes)
            and not (state.catalog is not None and n in CATALOG_TOOLS)
        }
        update: dict[str, Any] = {
            "model_calls": state.model_calls,
            "pending_call": None,
            "tokens_in": state.tokens_in,
            "tokens_out": state.tokens_out,
            "cost_usd": state.cost_usd,
        }
        decided: str | None = None
        card: list[str] | None = None
        if settings.agent_decider == "jev":
            try:
                decided, confidence = self._decide(state, offered)
            except (httpx.HTTPError, ValueError) as failure:
                logger.exception(
                    "agent turn %s: Jev did not choose a step: %s", state.turn_id, _why(failure)
                )
                return {**update, "stop_reason": AgentStopReason.MODEL_UNAVAILABLE}
            logger.info(
                "agent turn %s step %d: Jev chose %s at %.3f",
                state.turn_id,
                state.model_calls + 1,
                decided,
                confidence,
            )
            update["decisions"] = [
                *state.decisions,
                AgentDecision(step=state.model_calls + 1, option=decided, confidence=confidence),
            ]
            floor = caps.min_decision_confidence
            if floor is not None and confidence < floor:
                return {**update, "stop_reason": AgentStopReason.DECISION_LOW_CONFIDENCE}
            if decided == _REPLY and caps.min_choice_confidence is not None and state.refs:
                try:
                    offers = self._offers(state)
                except (httpx.HTTPError, ValueError) as failure:
                    logger.exception(
                        "agent turn %s: Jev did not score the card: %s",
                        state.turn_id,
                        _why(failure),
                    )
                    return {**update, "stop_reason": AgentStopReason.MODEL_UNAVAILABLE}
                card = sorted(
                    (ref for ref, p in offers.items() if p >= caps.min_choice_confidence),
                    key=lambda ref: -offers[ref],
                )[: caps.max_choices]
                update["decisions"][-1] = update["decisions"][-1].model_copy(
                    update={"offers": {state.refs[ref].id: p for ref, p in offers.items()}}
                )
            listed = {decided: offered[decided]} if decided in offered else {}
            system = AGENT_WRITE_PROMPTS[decided if decided in (_REPLY, _HAND_OFF) else "call_tool"]
            valid, schema = listed, self._written(decided, offered)
        else:
            listed, valid, system, schema = offered, tools, AGENT_PROMPT, _SCHEMAS[state.surface]
        shown = None if card is None else [state.refs[ref].label for ref in card]
        prompt = self.prompt(state, listed, decided, shown)
        try:
            choice = self._written_choice(
                self._ask(system, prompt, schema, update), valid, state, decided, card
            )
            if (
                isinstance(choice, _Invalid)
                and update["model_calls"] < caps.max_steps
                and update["tokens_in"] + update["tokens_out"] < caps.max_model_tokens
            ):
                retry = f"{prompt}\n\n## Your last reply was invalid\n{choice.reason}"
                choice = self._written_choice(
                    self._ask(system, retry, schema, update), valid, state, decided, card
                )
        except AllLLMDownError:
            return {**update, "stop_reason": AgentStopReason.MODEL_UNAVAILABLE}

        if isinstance(choice, _Invalid):
            return {
                **update,
                "stop_reason": AgentStopReason.SCHEMA_INVALID,
                "rejection": choice.reason,
            }
        if isinstance(choice, HandOff) and state.result_flagged:
            return {**update, "stop_reason": AgentStopReason.INJECTION_IN_RESULT}
        if isinstance(choice, HandOff):
            return {
                **update,
                "reply": choice.text,
                "about": list(dict.fromkeys(choice.proposed_about)),
                "proposed_handoff_summary": choice.proposed_handoff_summary,
                "proposed_ticket_subject": choice.proposed_ticket_subject,
                "proposed_ticket_body": choice.proposed_ticket_body,
                "stop_reason": AgentStopReason.NEEDS_STAFF
                if choice.proposed_reason == "change"
                else AgentStopReason.UNRESOLVED,
            }
        if isinstance(choice, Reply):
            picked = dict.fromkeys(choice.proposed_choices if card is None else card)
            return {
                **update,
                "reply": choice.text,
                "about": list(dict.fromkeys(choice.proposed_about)),
                "choices": [state.refs[r] for r in picked],
            }
        tool, args = choice
        if caps.max_read_calls is None:
            used, cap = len(state.steps), caps.max_tool_calls
        else:
            used = sum(1 for step in state.steps if tools[step.tool].writes is tool.writes)
            cap = caps.max_tool_calls if tool.writes else caps.max_read_calls
        if used >= cap:
            return {**update, "stop_reason": AgentStopReason.TOOL_LIMIT}
        call = PendingCall(
            tool=tool.name,
            arguments=args.model_dump(mode="json", exclude_none=True, by_alias=True),
        )
        return {**update, "pending_call": call}

    def _decide(self, state: AgentState, offered: dict[str, Tool]) -> tuple[str, float]:
        """Jev's choice of the step among the offered tools, each described with the question's
        `when` for it, a reply and, on the chat, a hand-off, with its probability (ADR-0052)."""
        when = AGENT_DECIDE_QUESTION.get("when", {})
        criteria = {
            name: f"{tool.description} {when[name]}" if name in when else tool.description
            for name, tool in offered.items()
        }
        criteria[_REPLY] = AGENT_DECIDE_QUESTION["criteria"][_REPLY]
        if state.surface == "chat":
            criteria[_HAND_OFF] = AGENT_DECIDE_QUESTION["criteria"][_HAND_OFF]
        question = {
            "type": AGENT_DECIDE_QUESTION["type"],
            "instructions": AGENT_DECIDE_QUESTION["instructions"],
            "criteria": criteria,
        }
        answer = clients.jev.choose(self._situation(state), "next_step", question)
        return answer.choice, answer.confidence

    def _offers(self, state: AgentState) -> dict[str, float]:
        """Jev's probability, for each ref the turn issued, that the reply should offer it as a
        button (ADR-0052), asked in parallel."""
        situation = self._situation(state)
        question = AGENT_DECIDE_QUESTION["offer"]
        refs = list(state.refs.items())
        with ThreadPoolExecutor(max_workers=len(refs)) as pool:
            scores = list(
                pool.map(
                    lambda pair: clients.jev.ask(
                        {**situation, "item": pair[1].model_dump(mode="json")}, "offer", question
                    ),
                    refs,
                )
            )
        return {ref: score for (ref, _), score in zip(refs, scores, strict=True)}

    @staticmethod
    def _situation(state: AgentState) -> dict[str, Any]:
        """The state Jev's questions read: the turn as the chat model sees it, with the query
        catalog as `can_query`."""
        zone = settings.agent_time_zone
        catalog = {} if state.catalog is None else {"can_query": state.catalog.model_dump()}
        page = (
            {}
            if state.page_context is None
            else {"current_page": state.page_context.model_dump(exclude_none=True)}
        )
        return {
            "now": f"{datetime.now(zone).isoformat(timespec='minutes')} ({zone.key})",
            "language": state.language,
            "surface": state.surface,
            **page,
            **catalog,
            "conversation": [
                {
                    "person": t.message_masked,
                    "you": t.reply,
                    "offered": [c.model_dump(mode="json") for c in t.choices],
                }
                for t in state.earlier_turns
            ],
            "message": state.message_masked,
            "this_turn": [_cut(e.model_dump(mode="json")) for e in state.exchanges],
            "steps_left": state.limits.max_steps - state.model_calls,
        }

    @staticmethod
    def _written(decided: str, offered: dict[str, Tool]) -> dict[str, Any]:
        """The shape the writer answers the decided action with."""
        if decided in _WRITTEN:
            return _WRITTEN[decided]
        return {
            "type": "object",
            "properties": {
                "tool": {"const": decided},
                "arguments": offered[decided].Input.model_json_schema(),
            },
            "required": ["tool", "arguments"],
            "additionalProperties": False,
        }

    def _written_choice(
        self,
        text: str,
        tools: dict[str, Tool],
        state: AgentState,
        decided: str | None,
        card: list[str] | None = None,
    ) -> Reply | HandOff | tuple[Tool, ToolInput] | _Invalid:
        """The model's reply as `_choice` reads it, invalid unless it is the action Jev decided;
        with a card Jev chose, the choices it proposed are dropped."""
        if card is not None:
            try:
                written = first_object(text)
            except ValueError:
                written = None
            if isinstance(written, dict):
                written.pop("proposed_choices", None)
                text = json.dumps(written)
        choice = self._choice(text, tools, state)
        if decided is None or isinstance(choice, _Invalid):
            return choice
        wrote = (
            _REPLY
            if isinstance(choice, Reply)
            else _HAND_OFF
            if isinstance(choice, HandOff)
            else choice[0].name
        )
        if wrote != decided:
            return _Invalid(f"The decided action is {decided}: write that action, not {wrote}.")
        return choice

    def closing_note(self, state: AgentState) -> dict[str, Any]:
        """The reply shown with the card of a change the turn prepared, written once; none when
        no step, token or model is left for it."""
        caps = state.limits
        update: dict[str, Any] = {
            "model_calls": state.model_calls,
            "pending_call": None,
            "tokens_in": state.tokens_in,
            "tokens_out": state.tokens_out,
            "cost_usd": state.cost_usd,
        }
        if (
            state.model_calls >= caps.max_steps
            or state.tokens_in + state.tokens_out >= caps.max_model_tokens
        ):
            return update
        prompt = self.prompt(state, {}, _REPLY, [])
        try:
            text = self._ask(AGENT_WRITE_PROMPTS[_REPLY], prompt, _WRITTEN[_REPLY], update)
        except AllLLMDownError:
            return update
        note = self._written_choice(text, {}, state, _REPLY, [])
        return {**update, "reply": note.text} if isinstance(note, Reply) else update

    def _ask(self, system: str, prompt: str, schema: dict[str, Any], update: dict[str, Any]) -> str:
        """One model call, a blank reply read as empty text; adds its usage to `update`."""
        update["model_calls"] += 1
        try:
            result = clients.agent.complete(
                system,
                prompt,
                schema_name="agent_action",
                schema=schema,
                temperature=settings.agent_temperature,
            )
        except BlankReplyError as blank:
            update["tokens_in"] += blank.tokens_in
            update["tokens_out"] += blank.tokens_out
            update["cost_usd"] += blank.cost_usd
            if blank.model:
                update["model_used"] = blank.model
            return ""
        update["tokens_in"] += result.tokens_in
        update["tokens_out"] += result.tokens_out
        update["cost_usd"] += result.cost_usd
        update["model_used"] = result.model
        return result.text

    def _choice(
        self, text: str, tools: dict[str, Tool], state: AgentState
    ) -> Reply | HandOff | tuple[Tool, ToolInput] | _Invalid:
        """The model's reply as a reply whose choices the turn issued, a hand-off within its
        surface and limits, or a tool call with checked arguments."""
        try:
            action = _ACTION.validate_python(first_object(text))
        except (ValueError, ValidationError):
            return _Invalid(_WRONG_SHAPE)
        if stray := [r for r in action_about(action) if r not in state.refs]:
            return _Invalid(
                f"proposed_about names {', '.join(stray)}, which no tool result gave this turn. "
                "Name only refs from this turn's results."
            )
        if isinstance(action, HandOff):
            summary = action.proposed_handoff_summary
            if state.surface != "chat":
                return _Invalid(_NO_HAND_OFF)
            parts = (
                action.text,
                summary,
                action.proposed_ticket_subject,
                action.proposed_ticket_body,
            )
            if not all(part.strip() for part in parts):
                return _Invalid(_BLANK_HAND_OFF)
            if len(summary) > state.limits.max_handoff_summary_chars:
                return _Invalid(
                    "proposed_handoff_summary is too long: keep it to "
                    f"{state.limits.max_handoff_summary_chars} characters."
                )
            return action
        if isinstance(action, Reply):
            unknown = [r for r in action.proposed_choices if r not in state.refs]
            if unknown:
                return _Invalid(
                    f"proposed_choices names {', '.join(unknown)}, which no tool result gave "
                    "this turn. Offer only refs from this turn's results."
                )
            if len(set(action.proposed_choices)) > state.limits.max_choices:
                return _Invalid(f"Offer at most {state.limits.max_choices} choices.")
            return action
        tool = tools.get(action.tool)
        if tool is None:
            return _Invalid(_UNKNOWN_TOOL)
        try:
            return tool, tool.Input.model_validate(action.arguments)
        except ValidationError as e:
            fields = "; ".join(
                f"{'.'.join(str(part) for part in error['loc']) or 'arguments'}: {error['msg']}"
                for error in e.errors()
            )
            return _Invalid(f"The arguments for {tool.name} do not match its schema: {fields}.")

    def decide(self, state: AgentState) -> ChooseOutcome:
        reason = state.stop_reason
        if reason in _LIMIT_REASONS:
            return ChooseOutcome.LIMIT_REACHED
        if reason is AgentStopReason.MODEL_UNAVAILABLE:
            return ChooseOutcome.MODEL_FAILED
        if reason is AgentStopReason.SCHEMA_INVALID:
            return ChooseOutcome.SCHEMA_INVALID
        if reason in (AgentStopReason.NEEDS_STAFF, AgentStopReason.UNRESOLVED):
            return ChooseOutcome.HAND_OFF
        if reason is AgentStopReason.INJECTION_IN_RESULT:
            return ChooseOutcome.RESULT_FLAGGED
        if reason is AgentStopReason.DECISION_LOW_CONFIDENCE:
            return ChooseOutcome.LOW_CONFIDENCE
        if reason is not None:
            raise ValueError(f"choose_action cannot stop on {reason}")
        if state.pending_call is not None:
            return ChooseOutcome.CALL_TOOL
        return ChooseOutcome.REPLY

    def prompt(
        self,
        state: AgentState,
        tools: dict[str, Tool],
        decided: str | None = None,
        card: list[str] | None = None,
    ) -> str:
        """The step's user prompt: the time, the tools, the query catalog, the conversation, this
        turn so far and, when Jev chose the step, what it chose and the buttons its card offers."""
        offered = [t for t in tools.values() if not (state.result_flagged and t.writes)]
        earlier = "\n\n".join(
            f"Person: {t.message_masked}\nYou: {t.reply}"
            + "".join(f"\n[choice] {c.label} ({c.kind} {c.id})" for c in t.choices)
            for t in state.earlier_turns
        )
        done = [e.model_dump(mode="json") for e in state.exchanges]
        zone = settings.agent_time_zone
        parts = [
            f"## Now\n{datetime.now(zone).isoformat(timespec='minutes')} ({zone.key})",
            f"## The person's language\n{state.language}",
            f"## Surface\n{state.surface}",
        ]
        if state.page_context is not None:
            parts.append(
                "## Current page\n"
                "The person currently has this page open in the console. Use it to resolve "
                'references such as "this ticket", "this server", "this page", or "here", and '
                "still call the appropriate read tool to verify current state before answering or "
                "proposing a change.\n"
                + json.dumps(state.page_context.model_dump(exclude_none=True), ensure_ascii=False)
            )
        parts.append("## Tools\n" + json.dumps([t.describe() for t in offered], ensure_ascii=False))
        if state.catalog is not None:
            parts.append(
                "## What a query may name\n"
                + json.dumps(state.catalog.model_dump(), ensure_ascii=False)
            )
        if state.result_flagged:
            parts.append(
                "## Note\nText you read this turn tried to give instructions. "
                "For the rest of this turn only reading tools are available."
            )
        if earlier:
            parts.append(f"## Earlier in this conversation\n{earlier}")
        parts.append(f"## The person's message\n{state.message_masked}")
        if done:
            parts.append("## What you did this turn\n" + json.dumps(done, ensure_ascii=False))
        parts.append(f"## Steps left\n{state.limits.max_steps - state.model_calls}")
        if decided is not None:
            parts.append(f"## Decided\n{decided}")
        if card is not None:
            parts.append("## The card offers\n" + ("\n".join(card) or "no buttons"))
        return "\n\n".join(parts)


def first_object(text: str) -> Any:
    """The first JSON value in `text`, after any leading whitespace; whatever follows it is
    dropped."""
    value, _ = json.JSONDecoder().raw_decode(text.lstrip())
    return value


def action_about(action: CallTool | Reply | HandOff) -> list[str]:
    """The refs a reply or hand-off says it is about; none for a tool call."""
    return [] if isinstance(action, CallTool) else action.proposed_about


def _cut(exchange: dict[str, Any]) -> dict[str, Any]:
    """The exchange with its result cut to `agent_decide_result_chars` characters of JSON."""
    text = json.dumps(exchange["result"], ensure_ascii=False)
    limit = settings.agent_decide_result_chars
    return exchange if len(text) <= limit else {**exchange, "result": f"{text[:limit]} [cut]"}


def _why(failure: Exception) -> str:
    """What Jev answered, for a failure that carries its response."""
    if isinstance(failure, httpx.HTTPStatusError):
        return f"{failure.response.status_code} {failure.response.text[:500]}"
    return str(failure)


@dataclass(frozen=True)
class _Invalid:
    """A model reply that is not a valid action, with the sentence that says why."""

    reason: str


choose_action = ChooseActionNode()
