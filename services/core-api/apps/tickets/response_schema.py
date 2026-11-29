"""
Response shapes for the ticket endpoints.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from ninja import Field, Schema

from apps.agent.response_schema import AgentTraceOut
from apps.infra.models import CustomerLookup, CustomerTier
from apps.sla.response_schema import SlaBadgeOut
from apps.sla.services.clocks import Badge, sla_clocks
from apps.tickets.models import PiiAccessLog, RoutingDecision, Ticket, TicketComment
from apps.tickets.domain.patterns import PIILevel, placeholder_level


class TicketSubmitOut(Schema):
    ticket_public_id: str = Field(alias="public_id")
    status: str
    pii_level: str


class TicketOut(Schema):
    public_id: str
    subject_masked: str
    body_masked: str
    pii_level: str
    status: str
    category: str | None
    created_at: datetime


class PersonOut(Schema):
    username: str
    email: str


class StatusOut(Schema):
    key: str
    name: str
    color: str
    kind: str
    is_completed: bool


class OpenReviewOut(Schema):
    id: uuid.UUID
    queue: str
    priority: int
    state: str


def status_of(ticket: Ticket) -> StatusOut:
    """The ticket's lifecycle status, or its bare key for a ticket that predates workflows."""
    status = ticket.workflow_status
    if status is None:
        return StatusOut(
            key=ticket.status,
            name=ticket.status.replace("_", " "),
            color="",
            kind="",
            is_completed=False,
        )
    return StatusOut(
        key=status.key,
        name=status.name,
        color=status.color,
        kind=status.kind,
        is_completed=status.is_completed,
    )


def open_review_of(ticket: Ticket) -> OpenReviewOut | None:
    """The ticket's review item still waiting for a person, most urgent first; a held comment's
    is decided from the comment."""
    waiting = [r for r in ticket.review_items.all() if r.is_open and r.comment_id is None]
    if not waiting:
        return None
    first = min(waiting, key=lambda r: (r.priority, r.created_at))
    return OpenReviewOut(id=first.id, queue=first.queue, priority=first.priority, state=first.state)


class StaffTicketRow(Schema):
    public_id: str
    subject_masked: str
    status: StatusOut
    category: str | None
    assigned_team: str | None
    assignee: str | None
    reporter: str
    source: str
    pii_level: str
    created_at: datetime
    sla_due_at: datetime | None
    priority: str | None = None
    sla: SlaBadgeOut | None = None
    review: OpenReviewOut | None
    version: int
    # The agent's summary of what an `agent_needs_staff` ticket asks for (F15 BR-F15-25).
    proposed_handoff_summary: str | None = None

    @staticmethod
    def resolve_sla(ticket: Ticket) -> Badge | None:
        return sla_clocks.badge(ticket)

    @staticmethod
    def resolve_status(ticket: Ticket) -> StatusOut:
        return status_of(ticket)

    @staticmethod
    def resolve_assignee(ticket: Ticket) -> str | None:
        return ticket.assigned_to.username if ticket.assigned_to else None

    @staticmethod
    def resolve_reporter(ticket: Ticket) -> str:
        return ticket.reporter.username

    @staticmethod
    def resolve_review(ticket: Ticket) -> OpenReviewOut | None:
        return open_review_of(ticket)


class StaffTicketPage(Schema):
    items: list[StaffTicketRow]
    total: int
    counts: dict[str, int]


class StaffTicketBoard(Schema):
    items: list[StaffTicketRow]
    counts: dict[str, int]


class RoutingOut(Schema):
    branch: str
    reason_code: str
    reason_detail: str
    held_back: bool
    decided_at: datetime

    @staticmethod
    def resolve_held_back(decision: RoutingDecision) -> bool:
        return decision.was_held_back()


class AiSummaryOut(Schema):
    """What the triage pipeline concluded, read off its latest run."""

    proposed_intent: str | None
    category: str | None
    category_confidence: float | None
    kb_slug: str | None
    kb_title: str | None
    answer_draft: str | None
    verbatim_quote: str | None
    trust_score: float | None
    degraded_reason: str | None
    injection_detected: bool


class ClarificationOut(Schema):
    question: str
    options: list[str]
    answer_masked: str | None
    asked_at: datetime
    answered_at: datetime | None


class PlaceholderOut(Schema):
    placeholder: str
    level: str


class TicketCustomerOut(Schema):
    name: str
    tier: CustomerTier


class AgentConversationTurnOut(Schema):
    """One turn of the chat conversation that led to the ticket, as staff read it (ADR-0059)."""

    seq: int
    # The person's masked message; none when it could not be masked or held critical data.
    message_masked: str | None
    reply: str
    state: str
    stop_reason: str | None
    queued_at: datetime


class AgentStepOut(Schema):
    """One call the agent made, as the person, in the turn that handed the ticket off."""

    tool: str
    method: str
    path: str
    outcome: str


class StaffTicketDetail(StaffTicketRow):
    body_masked: str
    pii_placeholders: list[PlaceholderOut] = []
    reporter_person: PersonOut
    resolved_at: datetime | None
    reopened_count: int
    routing: list[RoutingOut]
    ai: AiSummaryOut | None
    reviews: list[OpenReviewOut]
    clarifications: list[ClarificationOut]
    # The agent's reason when an agent turn handed this ticket to a person (F15).
    agent_handoff_reason: str | None = None
    # What that turn called before it handed off, oldest first (F15 OQ-F15-13).
    agent_steps: list[AgentStepOut] = []
    # The chat conversation that led to an agent turn's ticket, up to that turn (ADR-0059).
    agent_conversation: list[AgentConversationTurnOut] = []
    # Full staff trace of the hand-off turn (steps, args, queries, refusals, usage, rejection).
    agent_trace: AgentTraceOut | None = None
    # The reporter's customer company and how its lookup went (F17 BR-F17-21).
    customer: TicketCustomerOut | None = None
    customer_lookup: CustomerLookup | None = None

    @staticmethod
    def resolve_reporter_person(ticket: Ticket) -> PersonOut:
        return PersonOut(username=ticket.reporter.username, email=ticket.reporter.email)

    @staticmethod
    def resolve_agent_steps(ticket: Ticket) -> list[AgentStepOut]:
        if ticket.agent_turn is None or ticket.agent_handoff_reason is None:
            return []
        return [
            AgentStepOut(tool=s.tool, method=s.method, path=s.path, outcome=s.outcome)
            for s in sorted(ticket.agent_turn.steps.all(), key=lambda s: s.seq)
        ]

    @staticmethod
    def resolve_agent_conversation(ticket: Ticket) -> list[AgentConversationTurnOut]:
        if ticket.agent_turn is None:
            return []
        from apps.agent.models import AgentTurn

        withheld = {PIILevel.MASK_FAILED.value, PIILevel.CRITICAL.value}
        return [
            AgentConversationTurnOut(
                seq=t.seq,
                message_masked=None if t.pii_level in withheld else t.message_masked,
                reply=t.reply_text,
                state=t.state,
                stop_reason=t.stop_reason,
                queued_at=t.queued_at,
            )
            for t in AgentTurn.objects.leading_to(ticket.agent_turn)
        ]

    @staticmethod
    def resolve_agent_trace(ticket: Ticket) -> AgentTraceOut | None:
        if ticket.agent_turn is None or ticket.agent_handoff_reason is None:
            return None
        return AgentTraceOut.of(ticket.agent_turn, staff=True)

    @staticmethod
    def resolve_routing(ticket: Ticket) -> list[RoutingDecision]:
        return list(ticket.routing_decisions.all())

    @staticmethod
    def resolve_pii_placeholders(ticket: Ticket) -> list[PlaceholderOut]:
        return [
            PlaceholderOut(placeholder=ph, level=placeholder_level(ph).value)
            for ph in sorted(ticket.pii_map)
        ]

    @staticmethod
    def resolve_reviews(ticket: Ticket) -> list[OpenReviewOut]:
        return [
            OpenReviewOut(id=r.id, queue=r.queue, priority=r.priority, state=r.state)
            for r in ticket.review_items.all()
        ]

    @staticmethod
    def resolve_clarifications(ticket: Ticket) -> list[ClarificationOut]:
        return [
            ClarificationOut(
                question=c.question,
                options=[o.get("title", o.get("slug", "")) for o in c.options],
                answer_masked=c.answer_masked,
                asked_at=c.asked_at,
                answered_at=c.answered_at,
            )
            for c in ticket.clarifications.all()
        ]

    @staticmethod
    def resolve_ai(ticket: Ticket) -> AiSummaryOut | None:
        run = next(iter(ticket.ai_runs.all()), None)
        if run is None:
            return None
        proposal = run.proposed_draft or {}
        signals = run.trust_signals or {}
        classification = signals.get("classification") or {}
        slug = proposal.get("kb_slug")
        return AiSummaryOut(
            proposed_intent=proposal.get("proposed_intent"),
            category=classification.get("category_choice"),
            category_confidence=classification.get("category_confidence")
            if classification
            else None,
            kb_slug=slug,
            kb_title=run.cited_kb_title(),
            answer_draft=proposal.get("answer_draft"),
            verbatim_quote=proposal.get("verbatim_quote"),
            trust_score=float(run.trust_score) if run.trust_score is not None else None,
            degraded_reason=run.degraded_reason,
            injection_detected=bool((signals.get("policy") or {}).get("injection_detected")),
        )


class RevealOut(Schema):
    placeholder: str
    value: str
    shown_until: datetime


class AccessLogRowOut(Schema):
    id: uuid.UUID
    accessed_at: datetime
    actor: str
    ticket: str
    placeholder: str
    level: str
    reason_code: str
    reason: str
    review_item: uuid.UUID | None
    outcome: str

    @staticmethod
    def resolve_actor(row: PiiAccessLog) -> str:
        return row.actor.username

    @staticmethod
    def resolve_ticket(row: PiiAccessLog) -> str:
        return row.ticket.public_id

    @staticmethod
    def resolve_level(row: PiiAccessLog) -> str:
        return placeholder_level(row.placeholder).value

    @staticmethod
    def resolve_review_item(row: PiiAccessLog) -> uuid.UUID | None:
        return row.review_item_id


class CommentOut(Schema):
    """A comment as staff see it: one held for a masking review shows no text (UC-F3-03 3y)."""

    id: uuid.UUID
    author: str | None
    author_kind: str
    visibility: str
    body_masked: str
    pii_level: str
    hidden_for_review: bool
    discarded: bool
    created_at: datetime
    # The open review item deciding a held comment.
    review_item: uuid.UUID | None

    @classmethod
    def of(cls, comment: TicketComment) -> CommentOut:
        held = comment.hidden_for_review or comment.discarded_at is not None
        return cls(
            id=comment.id,
            author=comment.author.username if comment.author else None,
            author_kind=comment.author_kind,
            visibility=comment.visibility,
            body_masked="" if held else comment.body_masked,
            pii_level=comment.pii_level,
            hidden_for_review=comment.hidden_for_review,
            discarded=comment.discarded_at is not None,
            created_at=comment.created_at,
            review_item=next((r.id for r in comment.review_items.all() if r.is_open), None),
        )
