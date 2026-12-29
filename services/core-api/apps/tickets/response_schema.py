"""
Response shapes for the ticket endpoints.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from ninja import Schema
from pydantic import Field

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.agent.response_schema import AgentTraceOut
from infrastructure.dtos import TagScoreOut
from apps.infra.models import CustomerLookup, CustomerTier
from apps.lifecycle.domain.vocabulary import Stage
from apps.review.models import ReviewItem
from apps.sla.response_schema import SlaBadgeOut
from apps.sla.services.clocks import Badge, sla_clocks
from apps.teams.services.assignment import assignment
from apps.tickets.models import (
    BoardColumn,
    PiiAccessLog,
    RoutingDecision,
    Ticket,
    TicketComment,
    TicketReplyDraft,
)
from apps.tickets.domain.insights import FindingCode, FindingTone
from apps.tickets.services.catch_up import BriefCardState, BriefView
from apps.tickets.services.solved_before import SolvedBeforeBand, SolvedBeforeState
from apps.tickets.domain.patterns import PIILevel, placeholder_level


class TicketOut(Schema):
    public_id: str
    subject_masked: str
    body_masked: str
    pii_level: str
    status: str
    category: str | None
    tags: list[str] = Field(default_factory=list)
    primary_tag: str | None = None
    created_at: datetime

    @staticmethod
    def resolve_tags(ticket: Ticket) -> list[str]:
        return ticket.tag_slugs

    @staticmethod
    def resolve_primary_tag(ticket: Ticket) -> str | None:
        return ticket.primary_tag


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
    # Whether the reader may decide it.
    may_decide: bool = False

    @staticmethod
    def resolve_may_decide(item: ReviewItem, context: dict[str, Any]) -> bool:
        return item.may_be_decided_by(context["request"].auth.user)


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


class StaffTicketRow(Schema):
    public_id: str
    subject_masked: str
    status: StatusOut
    category: str | None
    tags: list[str] = Field(default_factory=list)
    primary_tag: str | None = None
    assigned_team: str | None
    assignee: str | None
    reporter: str
    source: str
    pii_level: str
    created_at: datetime
    sla_due_at: datetime | None
    # When its owner accepted it; None while it waits for them.
    accepted_at: datetime | None = None
    priority: str | None = None
    sla: SlaBadgeOut | None = None
    review: OpenReviewOut | None
    # What a person does with the ticket now.
    stage: Stage
    version: int
    # The agent's summary of what an `agent_needs_staff` ticket asks for (F15 BR-F15-25).
    proposed_handoff_summary: str | None = None
    reopened_count: int

    @staticmethod
    def resolve_sla(ticket: Ticket) -> Badge | None:
        return sla_clocks.badge(ticket)

    @staticmethod
    def resolve_status(ticket: Ticket) -> StatusOut:
        return status_of(ticket)

    @staticmethod
    def resolve_stage(ticket: Ticket) -> Stage:
        return ticket.stage()

    @staticmethod
    def resolve_assignee(ticket: Ticket) -> str | None:
        return ticket.assigned_to.username if ticket.assigned_to else None

    @staticmethod
    def resolve_reporter(ticket: Ticket) -> str:
        return ticket.reporter.username

    @staticmethod
    def resolve_review(ticket: Ticket) -> ReviewItem | None:
        return ticket.open_review()

    @staticmethod
    def resolve_tags(ticket: Ticket) -> list[str]:
        return ticket.tag_slugs

    @staticmethod
    def resolve_primary_tag(ticket: Ticket) -> str | None:
        return ticket.primary_tag


class StaffTicketPage(Schema):
    items: list[StaffTicketRow]
    total: int
    counts: dict[str, int]


class BoardCard(StaffTicketRow):
    column: BoardColumn


class ScopeTabOut(Schema):
    key: str
    label: str
    count: int


class StaffTicketBoard(Schema):
    items: list[BoardCard]
    counts: dict[str, int]


class ShareOut(Schema):
    key: str
    name: str
    count: int
    late: int
    due_soon: int


class FlowDayOut(Schema):
    day: date
    opened: int
    finished: int
    open_at_end: int


class AgeRowOut(Schema):
    step: str
    counts: list[int]


class FindingOut(Schema):
    code: FindingCode
    tone: FindingTone
    count: int
    of: int
    key: str
    name: str
    filters: dict[str, str]


class TicketSummaryOut(Schema):
    total: int
    due_soon: int
    late: int
    at_risk_unowned: int
    by_step: dict[str, int]
    by_status: list[ShareOut]
    by_priority: list[ShareOut]
    by_team: list[ShareOut]
    by_owner: list[ShareOut]
    by_category: list[ShareOut]
    age_bounds: list[int]
    ages: list[AgeRowOut]
    flow: list[FlowDayOut]
    findings: list[FindingOut]


class RoutingOut(Schema):
    branch: str
    reason_code: str
    reason_detail: str
    held_back: bool
    decided_at: datetime

    @staticmethod
    def resolve_held_back(decision: RoutingDecision) -> bool:
        return decision.was_held_back()


class ProposedRunbookOut(Schema):
    """The catalog runbook the AI suggests for the resolver, and the values it would fill in."""

    proposed_runbook_id: str
    proposed_payload: dict[str, Any]


class AiSummaryOut(Schema):
    """What the triage pipeline concluded, read off its latest run."""

    proposed_intent: str | None
    proposed_runbook: ProposedRunbookOut | None = None
    category: str | None
    category_confidence: float | None
    tags: list[TagScoreOut] = Field(default_factory=list)
    degraded_reason: str | None
    injection_detected: bool


class PlaceholderOut(Schema):
    placeholder: str
    level: str


class TicketCustomerOut(Schema):
    name: str
    tier: CustomerTier


class TicketIncidentOut(Schema):
    public_id: str
    title: str
    status: str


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
    routing: list[RoutingOut]
    ai: AiSummaryOut | None
    reviews: list[OpenReviewOut]
    # Whether the reader may take the ticket now, and who holds its open review.
    may_take: bool = False
    # Whether the reader only held the ticket before, so may read it and change nothing.
    read_only: bool = False
    review_holder: str | None = None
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
    # The mass incident the ticket is linked to (F7).
    incident: TicketIncidentOut | None = None

    @staticmethod
    def resolve_may_take(ticket: Ticket, context: dict[str, Any]) -> bool:
        return assignment.may_take(ticket, context["request"].auth.user)

    @staticmethod
    def resolve_read_only(ticket: Ticket, context: dict[str, Any]) -> bool:
        reader = context["request"].auth.user
        return not Access.of(reader).covers_ticket(Permission.TICKETS_READ, ticket)

    @staticmethod
    def resolve_review_holder(ticket: Ticket) -> str | None:
        item = ticket.open_review()
        holder = assignment.review_holder(ticket, item) if item is not None else None
        return holder.username if holder is not None else None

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
    def resolve_reviews(ticket: Ticket) -> list[ReviewItem]:
        return list(ticket.review_items.all())

    @staticmethod
    def resolve_ai(ticket: Ticket) -> AiSummaryOut | None:
        run = next(iter(ticket.ai_runs.all()), None)
        if run is None:
            return None
        proposal = run.proposed_draft or {}
        signals = run.trust_signals or {}
        classification = signals.get("classification") or {}
        runbook = (
            ProposedRunbookOut(
                proposed_runbook_id=str(proposal.get("runbook_id")),
                proposed_payload=dict(proposal.get("draft_payload") or {}),
            )
            if proposal.get("proposed_intent") == "runbook" and proposal.get("runbook_id")
            else None
        )
        raw_tags = classification.get("tags") or []
        ai_tags = [
            TagScoreOut(slug=str(t["slug"]), score=float(t["score"]))
            for t in raw_tags
            if isinstance(t, dict) and t.get("slug") is not None
        ]
        if not ai_tags and classification.get("category_choice"):
            ai_tags = [
                TagScoreOut(
                    slug=str(classification["category_choice"]),
                    score=float(classification.get("category_confidence") or 0.0),
                )
            ]
        return AiSummaryOut(
            proposed_intent=proposal.get("proposed_intent"),
            proposed_runbook=runbook,
            category=classification.get("category_choice"),
            category_confidence=classification.get("category_confidence")
            if classification
            else None,
            tags=ai_tags,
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


class SolvedResolutionOut(Schema):
    reply: str
    note: str
    fields: dict[str, str]
    runbooks: list[str]
    cloud_changes: list[str]
    incident: str | None


class SolvedOutcomeOut(Schema):
    reopened: bool
    rating: int | None
    rated_low: bool


class SolvedTicketOut(Schema):
    public_id: str
    subject_masked: str
    pii_level: PIILevel
    category: str | None
    team: str | None
    resolved_at: datetime
    similarity: float
    band: SolvedBeforeBand
    resolution: SolvedResolutionOut
    outcome: SolvedOutcomeOut
    helped_by_me: bool


class SolvedBeforeOut(Schema):
    state: SolvedBeforeState
    items: list[SolvedTicketOut]


class HelpedOut(Schema):
    source: str
    helped: bool


class BriefRefOut(Schema):
    kind: str
    id: str


class BriefLineOut(Schema):
    text: str
    refs: list[BriefRefOut]


class BriefOut(Schema):
    id: uuid.UUID
    created_at: datetime
    requested_by: str
    truncated: bool
    withheld_count: int
    happened: list[BriefLineOut]
    tried: list[BriefLineOut]
    waiting: list[BriefLineOut]


class BriefCardOut(Schema):
    """The catch-up card: its state, the current brief, and what the viewer and the record add."""

    state: BriefCardState
    brief: BriefOut | None
    failure_code: str
    stale: bool
    highlighted: bool
    items_available: int
    my_feedback: bool | None

    @classmethod
    def of(cls, view: BriefView) -> BriefCardOut:
        b = view.brief
        return cls(
            state=view.state,
            brief=None
            if b is None
            else BriefOut(
                id=b.id,
                created_at=b.created_at,
                requested_by=b.requested_by.username,
                truncated=b.truncated,
                withheld_count=b.withheld_count,
                happened=b.proposed_happened,
                tried=b.proposed_tried,
                waiting=b.proposed_waiting,
            ),
            failure_code=view.failure_code,
            stale=view.stale,
            highlighted=view.highlighted,
            items_available=view.items_available,
            my_feedback=view.my_feedback,
        )


class ReplyDraftSourceOut(Schema):
    source: str
    read: int
    code: str


class ReplyDraftOut(Schema):
    """A reply draft: the text that fills the box, its lines with their refs, and what it read."""

    id: uuid.UUID
    created_at: datetime
    target: str
    state: str
    failure_code: str
    text: str
    statements: list[BriefLineOut]
    questions: list[BriefLineOut]
    sources: list[ReplyDraftSourceOut]
    truncated: bool
    withheld_count: int
    dropped_count: int

    @classmethod
    def of(cls, d: TicketReplyDraft) -> ReplyDraftOut:
        return cls(
            id=d.id,
            created_at=d.created_at,
            target=d.target,
            state=d.state,
            failure_code=d.failure_code,
            text=d.offered_text,
            statements=d.proposed_statements,
            questions=d.proposed_questions,
            sources=d.sources,
            truncated=d.truncated,
            withheld_count=d.withheld_count,
            dropped_count=d.dropped_count,
        )
