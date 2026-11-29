"""Response bodies for the agent's routes (F15 §h.2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from ninja import Schema

from apps.accounts.models import Language
from apps.agent.domain.trace import tool_label, trace_summary
from apps.agent.domain.vocabulary import CHECKED_GOES_WITH_TICKET, OPEN_TICKET, TICKET_OPENED
from apps.agent.models import (
    AgentAction,
    AgentActionKind,
    AgentActionState,
    AgentConversation,
    AgentConversationState,
    AgentStep,
    AgentStepOutcome,
    AgentSurface,
    AgentTurn,
    AgentTurnState,
)
from apps.infra.response_schema import InfraQueryReceiptOut
from apps.infra.services.recording import missing_sources


class AgentReceiptOut(Schema):
    """What one of the turn's write calls did, from its HTTP result (BR-F15-12)."""

    tool: str
    outcome: Literal[
        "done", "awaiting_confirmation", "draft_waiting", "refused", "failed", "unknown"
    ]
    method: str
    path: str
    action_id: uuid.UUID | None
    chat_turn: str | None = None


class AgentChoiceOut(Schema):
    """One button of a reply's choice card; pressing it sends `label` as the next message."""

    kind: str
    id: str | None
    label: str


class AgentNeedsStaffOut(Schema):
    """What code adds after the model's text when a turn hands off on purpose, in the message's
    language (BR-F15-24)."""

    # The line for a turn that read something before it handed off.
    checked: str | None
    # The "Open a ticket" button, while the turn offers one.
    button: str
    # The reply once the ticket is open.
    opened: str | None

    @classmethod
    def of(cls, turn: AgentTurn) -> AgentNeedsStaffOut:
        language = turn.language()
        ticket = turn.handoff_ticket
        return cls(
            checked=CHECKED_GOES_WITH_TICKET[language] if turn.ran_a_read() else None,
            button=OPEN_TICKET[language],
            opened=TICKET_OPENED[language].format(ticket=ticket.public_id) if ticket else None,
        )


class AgentTraceDecisionOut(Schema):
    """Jev's choice for one step of the turn (staff only)."""

    step: int
    option: str
    confidence: float
    instead_of: str | None = None


class AgentTraceRefusalOut(Schema):
    """One guard refusal during the turn (staff only)."""

    step: int
    rule: str
    subject: str


class AgentTraceStepOut(Schema):
    """One step in an agent turn's trace; staff fields are None on the chat surface."""

    seq: int
    label: str
    resource: str | None = None
    finding: str = ""
    outcome: AgentStepOutcome
    # Staff-only diagnostics (None on the chat surface).
    tool: str | None = None
    arguments_masked: dict[str, Any] | None = None
    method: str | None = None
    path: str | None = None
    status_code: int | None = None
    rows: int | None = None
    duration_ms: int | None = None
    query_sent: str | None = None
    query_link: str | None = None
    injection_flagged: bool | None = None
    decision_option: str | None = None
    decision_confidence: float | None = None

    @classmethod
    def of(
        cls,
        step: AgentStep,
        *,
        language: Language,
        staff: bool,
        decision: dict[str, Any] | None = None,
    ) -> AgentTraceStepOut:
        flagged = bool(step.injection_flagged)
        resource = None if flagged else (step.resource or None)
        finding = "" if flagged else (step.finding or "")
        if not staff:
            return cls(
                seq=step.seq,
                label=tool_label(step.tool, language),
                resource=resource,
                finding=finding,
                outcome=AgentStepOutcome(step.outcome),
            )
        infra = step.infra_query
        return cls(
            seq=step.seq,
            label=tool_label(step.tool, language),
            resource=resource,
            finding=finding,
            outcome=AgentStepOutcome(step.outcome),
            tool=step.tool,
            arguments_masked=dict(step.arguments_masked or {}),
            method=step.method,
            path=step.path,
            status_code=step.status_code,
            rows=step.rows,
            duration_ms=step.duration_ms,
            query_sent=(infra.compiled or None) if infra is not None else None,
            query_link=(infra.link or None) if infra is not None else None,
            injection_flagged=flagged,
            decision_option=str(decision["option"]) if decision and "option" in decision else None,
            decision_confidence=(
                float(decision["confidence"]) if decision and "confidence" in decision else None
            ),
        )


class AgentTraceOut(Schema):
    """Live, folded-by-default trace of an agent turn, shaped per surface."""

    steps: list[AgentTraceStepOut]
    summary: str
    # Staff-only turn diagnostics (None on the chat surface).
    stop_reason: str | None = None
    rejection: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    decisions: list[AgentTraceDecisionOut] | None = None
    guard_refusals: list[AgentTraceRefusalOut] | None = None

    @classmethod
    def of(cls, turn: AgentTurn, *, staff: bool) -> AgentTraceOut | None:
        steps = sorted(turn.steps.all(), key=lambda s: s.seq)
        has_staff_notes = staff and bool(turn.rejection or turn.guard_refusals)
        if not steps and not has_staff_notes:
            return None
        language = turn.language()
        decisions_raw = [d for d in (turn.decisions or []) if isinstance(d, dict)]
        decisions_by_step = {int(d["step"]): d for d in decisions_raw if "step" in d}
        last = steps[-1] if steps else None
        summary = trace_summary(
            running=not turn.is_finished(),
            step_count=len(steps),
            last_seq=last.seq if last is not None else None,
            last_tool=last.tool if last is not None else "",
            language=language,
        )
        step_items = [
            AgentTraceStepOut.of(
                s,
                language=language,
                staff=staff,
                decision=decisions_by_step.get(s.seq),
            )
            for s in steps
        ]
        if not staff:
            return cls(steps=step_items, summary=summary)
        refusals_raw = [r for r in (turn.guard_refusals or []) if isinstance(r, dict)]
        return cls(
            steps=step_items,
            summary=summary,
            stop_reason=turn.stop_reason,
            rejection=turn.rejection or None,
            tokens_in=turn.tokens_in,
            tokens_out=turn.tokens_out,
            cost_usd=float(turn.cost_usd),
            decisions=[
                AgentTraceDecisionOut(
                    step=int(d["step"]),
                    option=str(d["option"]),
                    confidence=float(d["confidence"]),
                    instead_of=str(d["instead_of"]) if d.get("instead_of") is not None else None,
                )
                for d in decisions_raw
                if {"step", "option", "confidence"} <= d.keys()
            ],
            guard_refusals=[
                AgentTraceRefusalOut(
                    step=int(r["step"]),
                    rule=str(r["rule"]),
                    subject=str(r["subject"]),
                )
                for r in refusals_raw
                if {"step", "rule", "subject"} <= r.keys()
            ],
        )


class AgentTurnOut(Schema):
    turn_id: uuid.UUID
    conversation_id: uuid.UUID
    seq: int
    message_masked: str
    state: AgentTurnState
    reply: str
    receipts: list[AgentReceiptOut]
    stop_reason: str | None
    handoff_ticket: str | None
    ticket_offered: bool = False
    # The reply's choice card, "Something else" last (BR-F15-22).
    choices: list[AgentChoiceOut] = []
    needs_staff: AgentNeedsStaffOut | None = None
    queued_at: datetime
    finished_at: datetime | None
    queries: list[InfraQueryReceiptOut] = []
    warnings: list[str] = []
    # Live, folded-by-default trace of what the assistant checked; None when no steps ran.
    trace: AgentTraceOut | None = None
    # The language of the turn's reply, choices, hand-off text and warnings.
    language: Language

    @classmethod
    def of(cls, turn: AgentTurn) -> AgentTurnOut:
        queries = list(turn.infra_queries.all())
        staff = turn.conversation.surface == AgentSurface.CONSOLE.value
        language = turn.language()
        return cls(
            turn_id=turn.id,
            conversation_id=turn.conversation_id,
            seq=turn.seq,
            message_masked=turn.message_masked,
            state=AgentTurnState(turn.state),
            reply=turn.reply_text,
            receipts=[AgentReceiptOut(**r) for r in turn.receipts],
            stop_reason=turn.stop_reason,
            handoff_ticket=turn.handoff_ticket.public_id if turn.handoff_ticket else None,
            ticket_offered=turn.offers_ticket(),
            choices=[AgentChoiceOut(**c) for c in turn.choices or []],
            needs_staff=AgentNeedsStaffOut.of(turn) if turn.needs_staff() else None,
            queued_at=turn.queued_at,
            finished_at=turn.finished_at,
            queries=[InfraQueryReceiptOut.of(q, staff=staff) for q in queries],
            warnings=missing_sources(queries, language),
            trace=AgentTraceOut.of(turn, staff=staff),
            language=language,
        )


class AgentConversationSummaryOut(Schema):
    """One line of a person's conversation history."""

    conversation_id: uuid.UUID
    state: AgentConversationState
    end_reason: str
    first_message: str
    turns: int
    last_activity_at: datetime

    @classmethod
    def of(cls, conversation: AgentConversation) -> AgentConversationSummaryOut:
        return cls(
            conversation_id=conversation.id,
            state=AgentConversationState(conversation.state),
            end_reason=conversation.end_reason,
            first_message=getattr(conversation, "first_message", "") or "",
            turns=getattr(conversation, "turn_count", 0),
            last_activity_at=conversation.last_activity_at,
        )


class AgentConversationOut(Schema):
    conversation_id: uuid.UUID
    surface: AgentSurface
    state: AgentConversationState
    end_reason: str
    turns: list[AgentTurnOut]

    @classmethod
    def of(cls, conversation: AgentConversation) -> AgentConversationOut:
        turns = conversation.turns.with_receipts().order_by("seq")
        return cls(
            conversation_id=conversation.id,
            surface=AgentSurface(conversation.surface),
            state=AgentConversationState(conversation.state),
            end_reason=conversation.end_reason,
            turns=[AgentTurnOut.of(t) for t in turns],
        )


class AgentActionOut(Schema):
    action_id: uuid.UUID
    kind: AgentActionKind
    state: AgentActionState
    tool: str
    method: str
    route: str
    path: str
    arguments: dict[str, object]
    target_kind: str
    target_ref: str
    created_at: datetime
    expires_at: datetime

    @classmethod
    def of(cls, action: AgentAction) -> AgentActionOut:
        return cls(
            action_id=action.id,
            kind=AgentActionKind(action.kind),
            state=AgentActionState(action.state),
            tool=action.tool,
            method=action.method,
            route=action.route,
            path=action.path,
            arguments=action.arguments,
            target_kind=action.target_kind,
            target_ref=action.target_ref,
            created_at=action.created_at,
            expires_at=action.expires_at,
        )
