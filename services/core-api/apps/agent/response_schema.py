"""Response bodies for the agent's routes (F15 §h.2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from ninja import Schema

from apps.accounts.models import Language
from apps.agent.domain.trace import fallback_finding, tool_label, trace_summary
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
from apps.infra.models import InfraQuery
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


class AgentTicketDraftOut(Schema):
    """The subject and body a turn's ticket is offered with, for its person to check and send
    (ADR-0059)."""

    subject: str
    body: str
    # Whether the assistant wrote them, rather than the turn's message being used as is.
    drafted: bool
    # Whether the chat may still ask for a draft (`POST /turns/{id}/ticket-draft`, ADR-0073).
    draftable: bool = False
    # The servers the person may let support start with this ticket, by id (F23 BR-F23-15).
    startable: list[str] = []

    @classmethod
    def of(cls, turn: AgentTurn) -> AgentTicketDraftOut:
        subject, body = turn.ticket_draft()
        return cls(
            subject=subject,
            body=body,
            drafted=turn.has_ticket_draft(),
            draftable=turn.ticket_draftable(),
            startable=turn.prepared_starts(),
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

    @classmethod
    def of(
        cls,
        step: AgentStep,
        *,
        language: Language,
        staff: bool,
        infra: InfraQuery | None = None,
    ) -> AgentTraceStepOut:
        flagged = bool(step.injection_flagged)
        linked = step.infra_query if step.infra_query is not None else infra
        resource = None if flagged else (step.resource or None)
        finding = fallback_finding(step, linked)
        if not staff:
            return cls(
                seq=step.seq,
                label=tool_label(step.tool, language),
                resource=resource,
                finding=finding,
                outcome=AgentStepOutcome(step.outcome),
            )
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
            rows=step.rows if step.rows is not None else (linked.rows if linked else None),
            duration_ms=(
                step.duration_ms
                if step.duration_ms is not None
                else (linked.duration_ms if linked else None)
            ),
            query_sent=(linked.compiled or None) if linked is not None else None,
            query_link=(linked.link or None) if linked is not None else None,
            injection_flagged=flagged,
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
        has_staff_notes = staff and bool(turn.rejection or turn.guard_refusals or turn.decisions)
        if not steps and not has_staff_notes:
            return None
        language = turn.language()
        decisions_raw = [d for d in (turn.decisions or []) if isinstance(d, dict)]
        summary = trace_summary(not turn.is_finished(), steps, language)
        legacy_infra: dict[int, InfraQuery] = {}
        unlinked = [
            s
            for s in steps
            if s.infra_query_id is None
            and not s.finding
            and s.path.startswith(("/api/infra/", "/api/requester/infra/"))
        ]
        if unlinked:
            queries = list(turn.infra_queries.all())
            if len(unlinked) == len(queries):
                legacy_infra = {s.seq: q for s, q in zip(unlinked, queries, strict=True)}
        step_items = [
            AgentTraceStepOut.of(s, language=language, staff=staff, infra=legacy_infra.get(s.seq))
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
    # The ticket on offer, while the turn offers one.
    ticket_draft: AgentTicketDraftOut | None = None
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
    pending_actions: int = 0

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
            ticket_draft=AgentTicketDraftOut.of(turn) if turn.offers_ticket() else None,
            choices=[AgentChoiceOut(**c) for c in turn.choices or []],
            needs_staff=AgentNeedsStaffOut.of(turn) if turn.needs_staff() else None,
            queued_at=turn.queued_at,
            finished_at=turn.finished_at,
            queries=[InfraQueryReceiptOut.of(q, staff=staff) for q in queries],
            warnings=missing_sources(queries, language),
            trace=AgentTraceOut.of(turn, staff=staff),
            language=language,
            pending_actions=turn.pending_actions,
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


class AgentConversationsDeleteOut(Schema):
    """How many conversations were deleted."""

    deleted: int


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
    group_seq: int = 1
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
            group_seq=action.group_seq,
            created_at=action.created_at,
            expires_at=action.expires_at,
        )
