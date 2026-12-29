"""Staff ticket endpoints: lists, the board, one ticket's detail, its comments, priority,
assignment and PII reveals."""

import uuid
from typing import Any

from django.conf import settings
from django.db.models import QuerySet
from django.http import HttpResponse
from ninja import Query, Router
from ninja.errors import HttpError
from ninja.pagination import LimitOffsetPagination, paginate

from apps.tickets.domain.insights import TicketSummary
from apps.tickets.models import (
    CommentVisibility,
    ReplyDraftTarget,
    PiiAccessLog,
    ScopeKind,
    ScopeTab,
    StaffFilter,
    StaffScope,
    StaffView,
    Ticket,
    TicketBoard,
    TicketPage,
    WorkStep,
)
from apps.tickets.request_schema import (
    AccessLogFilter,
    BriefFeedbackIn,
    CommentIn,
    ReplyDraftIn,
    RevealIn,
)
from apps.tickets.response_schema import (
    BriefCardOut,
    ReplyDraftOut,
    CommentOut,
    AccessLogRowOut,
    RevealOut,
    StaffTicketDetail,
    StaffTicketPage,
    StaffTicketBoard,
    ScopeTabOut,
    TicketSummaryOut,
    TicketOut,
    SolvedBeforeOut,
    HelpedOut,
)
from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import (
    AgentTier,
    AuthedRequest,
    SessionAuth,
    require,
)
from apps.agent.models import AgentTargetKind
from apps.sla.request_schema import PriorityIn
from apps.sla.response_schema import TicketSlaOut
from apps.sla.services.clocks import sla_clocks
from apps.teams.request_schema import ReassignIn, TakeIn
from apps.teams.response_schema import AssignedTicketOut, ReassignOptionsOut
from apps.teams.services.assignment import ReassignOptions, ReassignRequest, assignment
from apps.tickets.services.catch_up import catch_up
from apps.tickets.services.comments import comments
from apps.tickets.services.reply_drafts import reply_drafts
from apps.tickets.services.pii_reveal import PiiReveal, Revealed
from apps.tickets.services.solved_before import Helped, SolvedBeforeResult, solved_before

router = Router(tags=["tickets"])
pii_router = Router(tags=["pii"])


def _scope(key: str) -> StaffScope | None:
    if not key:
        return None
    scope = StaffScope.parse(key)
    if scope is None:
        raise HttpError(422, f"unknown scope {key!r}")
    return scope


@router.get("/scopes", auth=SessionAuth(), response=list[ScopeTabOut])
@require(Permission.TICKETS_READ, agent=AgentTier.NONE)
def ticket_scopes(request: AuthedRequest) -> list[ScopeTab]:
    return Ticket.objects.scope_tabs(request.auth.user)


@router.get("", auth=SessionAuth(), response=StaffTicketPage)
@require(Permission.TICKETS_READ, agent=AgentTier.READ)
def list_tickets(
    request: AuthedRequest,
    view: StaffView = StaffView.ALL,
    scope: str = "",
    q: str = "",
    team: str = "",
    priority: str = "",
    step: WorkStep | None = None,
    due_soon: bool = False,
    owner: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
) -> TicketPage:
    narrow = StaffFilter(q, team, priority, step, due_soon, owner)
    return Ticket.objects.page(
        view, request.auth.user, narrow=narrow, number=page, size=limit, scope=_scope(scope)
    )


@router.get("/board", auth=SessionAuth(), response=StaffTicketBoard)
@require(Permission.TICKETS_READ, agent=AgentTier.READ)
def ticket_board(
    request: AuthedRequest,
    scope: str = ScopeKind.MINE.value,
    q: str = "",
    team: str = "",
    priority: str = "",
    step: WorkStep | None = None,
    due_soon: bool = False,
    owner: str = "",
    per_column: int = Query(50, ge=1, le=200),
) -> TicketBoard:
    narrow = StaffFilter(q, team, priority, step, due_soon, owner)
    shown = _scope(scope) or StaffScope(ScopeKind.MINE)
    return Ticket.objects.board(
        request.auth.user, scope=shown, narrow=narrow, per_column=per_column
    )


@router.get("/summary", auth=SessionAuth(), response=TicketSummaryOut)
@require(Permission.TICKETS_READ, agent=AgentTier.NONE)
def ticket_summary(
    request: AuthedRequest,
    view: StaffView = StaffView.ALL,
    scope: str = "",
    q: str = "",
    team: str = "",
    priority: str = "",
    step: WorkStep | None = None,
    due_soon: bool = False,
    owner: str = "",
) -> TicketSummary:
    narrow = StaffFilter(q, team, priority, step, due_soon, owner)
    return Ticket.objects.summary(view, request.auth.user, narrow, _scope(scope))


@router.get("/{public_id}/detail", auth=SessionAuth(), response=StaffTicketDetail)
@require(Permission.TICKETS_READ, agent=AgentTier.READ)
def ticket_detail(request: AuthedRequest, public_id: str) -> Ticket:
    try:
        ticket = Ticket.objects.for_detail().get(public_id=public_id)
    except Ticket.DoesNotExist as e:
        raise HttpError(404, "ticket not found") from e
    request.auth.require_reading(Permission.TICKETS_READ, ticket)
    return ticket


@router.get("/{public_id}", auth=SessionAuth(), response=TicketOut)
@require(Permission.REQUESTER_TICKET_STATUS, agent=AgentTier.READ)
def get_ticket(request: AuthedRequest, public_id: str) -> Ticket:
    try:
        return (
            Ticket.objects.visible_to(request.auth.user)
            .prefetch_related("ticket_tags__tag")
            .get(public_id=public_id)
        )
    except Ticket.DoesNotExist as e:
        raise HttpError(404, "ticket not found") from e


@router.post("/{public_id}/take", auth=SessionAuth(), response=AssignedTicketOut)
@require(Permission.TICKETS_TAKE, agent=AgentTier.CONFIRM, target=AgentTargetKind.TICKET)
def take(request: AuthedRequest, public_id: str, payload: TakeIn) -> Ticket:
    _staff_ticket(request, public_id, Permission.TICKETS_TAKE)
    return assignment.take(public_id, request.auth.user, payload.expected_version)


@router.post("/{public_id}/accept", auth=SessionAuth(), response=AssignedTicketOut)
@require(Permission.TICKETS_TAKE, agent=AgentTier.NONE)
def accept(request: AuthedRequest, public_id: str, payload: TakeIn) -> Ticket:
    _staff_ticket(request, public_id, Permission.TICKETS_TAKE)
    return assignment.accept(public_id, request.auth.user, payload.expected_version)


@router.post("/{public_id}/put-back", auth=SessionAuth(), response=AssignedTicketOut)
@require(Permission.TICKETS_TAKE, agent=AgentTier.NONE)
def put_back(request: AuthedRequest, public_id: str, payload: TakeIn) -> Ticket:
    _staff_ticket(request, public_id, Permission.TICKETS_TAKE)
    return assignment.put_back(public_id, request.auth.user, payload.expected_version)


@router.get("/{public_id}/reassign-options", auth=SessionAuth(), response=ReassignOptionsOut)
@require(Permission.TICKETS_REASSIGN, agent=AgentTier.NONE)
def reassign_options(request: AuthedRequest, public_id: str) -> ReassignOptions:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_REASSIGN)
    return assignment.reassign_options(ticket, request.auth.user)


@router.post("/{public_id}/reassign", auth=SessionAuth(), response=AssignedTicketOut)
@require(
    Permission.TICKETS_REASSIGN,
    agent=AgentTier.HUMAN_ONLY,
    target=AgentTargetKind.TICKET,
)
def reassign(request: AuthedRequest, public_id: str, payload: ReassignIn) -> Ticket:
    _staff_ticket(request, public_id, Permission.TICKETS_REASSIGN)
    return assignment.reassign(
        public_id,
        request.auth.user,
        ReassignRequest(
            to_user=payload.to_user,
            to_team=payload.to_team,
            to_category=payload.to_category,
            to_tags=payload.to_tags,
            reason_code=payload.reason_code,
            note=payload.note,
            expected_version=payload.expected_version,
        ),
    )


@router.get("/{public_id}/comments", auth=SessionAuth(), response=list[CommentOut])
@require(Permission.TICKETS_READ, agent=AgentTier.READ)
def ticket_comments(request: AuthedRequest, public_id: str) -> list[CommentOut]:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_READ, reading=True)
    assignment.check_category_scope(request.auth.user, ticket)
    rows = ticket.comments.select_related("author").prefetch_related("review_items")
    rows = rows.order_by("created_at")
    return [CommentOut.of(c) for c in rows]


@router.post("/{public_id}/comments", auth=SessionAuth(), response=CommentOut)
@require(
    Permission.TICKETS_COMMENT,
    agent=AgentTier.CONFIRM,
    target=AgentTargetKind.TICKET,
)
def add_comment(request: AuthedRequest, public_id: str, payload: CommentIn) -> CommentOut:
    comment = comments.by_staff(
        _staff_ticket(request, public_id, Permission.TICKETS_COMMENT),
        request.auth.user,
        payload.body,
        visibility=CommentVisibility(payload.visibility),
        move_to_waiting=payload.move_to_waiting,
        expected_version=payload.expected_version,
        reply_draft_id=payload.reply_draft_id,
    )
    return CommentOut.of(comment)


@router.get("/{public_id}/solved-before", auth=SessionAuth(), response=SolvedBeforeOut)
@require(Permission.TICKETS_READ, agent=AgentTier.READ)
def ticket_solved_before(request: AuthedRequest, public_id: str) -> SolvedBeforeResult:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_READ)
    return solved_before.for_ticket(ticket, request.auth.user)


@router.post("/{public_id}/reply-drafts", auth=SessionAuth(), response=ReplyDraftOut)
@require(Permission.TICKETS_COMMENT, agent=AgentTier.NONE)
def write_reply_draft(
    request: AuthedRequest, public_id: str, payload: ReplyDraftIn
) -> ReplyDraftOut:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_COMMENT)
    draft = reply_drafts.write(
        ticket, request.auth.user, ReplyDraftTarget(payload.target), payload.sources
    )
    return ReplyDraftOut.of(draft)


@router.get("/{public_id}/reply-drafts/{draft_id}", auth=SessionAuth(), response=ReplyDraftOut)
@require(Permission.TICKETS_COMMENT, agent=AgentTier.NONE)
def reply_draft(request: AuthedRequest, public_id: str, draft_id: uuid.UUID) -> ReplyDraftOut:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_COMMENT)
    return ReplyDraftOut.of(reply_drafts.get(ticket, draft_id, request.auth.user))


@router.get("/{public_id}/brief", auth=SessionAuth(), response=BriefCardOut)
@require(Permission.TICKETS_READ, agent=AgentTier.NONE)
def ticket_brief(request: AuthedRequest, public_id: str) -> BriefCardOut:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_READ)
    return BriefCardOut.of(catch_up.latest(ticket, request.auth.user))


@router.post("/{public_id}/brief", auth=SessionAuth(), response=BriefCardOut)
@require(Permission.TICKETS_READ, agent=AgentTier.NONE)
def press_brief(request: AuthedRequest, public_id: str) -> BriefCardOut:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_READ)
    return BriefCardOut.of(catch_up.press(ticket, request.auth.user))


@router.put("/{public_id}/brief/{brief_id}/feedback", auth=SessionAuth(), response=BriefCardOut)
@require(Permission.TICKETS_READ, agent=AgentTier.NONE)
def mark_brief(
    request: AuthedRequest, public_id: str, brief_id: uuid.UUID, payload: BriefFeedbackIn
) -> BriefCardOut:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_READ)
    return BriefCardOut.of(catch_up.feedback(ticket, brief_id, request.auth.user, payload.accurate))


@router.delete("/{public_id}/brief/{brief_id}/feedback", auth=SessionAuth(), response=BriefCardOut)
@require(Permission.TICKETS_READ, agent=AgentTier.NONE)
def unmark_brief(request: AuthedRequest, public_id: str, brief_id: uuid.UUID) -> BriefCardOut:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_READ)
    return BriefCardOut.of(catch_up.feedback(ticket, brief_id, request.auth.user, None))


@router.post(
    "/{public_id}/solved-before/{source_id}/helped", auth=SessionAuth(), response=HelpedOut
)
@require(Permission.TICKETS_READ, agent=AgentTier.NONE)
def mark_helped(request: AuthedRequest, public_id: str, source_id: str) -> Helped:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_READ)
    return solved_before.mark_helped(ticket, source_id, request.auth.user)


@router.delete(
    "/{public_id}/solved-before/{source_id}/helped", auth=SessionAuth(), response=HelpedOut
)
@require(Permission.TICKETS_READ, agent=AgentTier.NONE)
def unmark_helped(request: AuthedRequest, public_id: str, source_id: str) -> Helped:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_READ)
    return solved_before.unmark_helped(ticket, source_id, request.auth.user)


@router.get("/{public_id}/sla", auth=SessionAuth(), response=TicketSlaOut)
@require(Permission.REQUESTER_TICKET_STATUS, agent=AgentTier.READ)
def ticket_sla(request: AuthedRequest, public_id: str) -> dict[str, Any]:
    try:
        ticket = Ticket.objects.visible_to(request.auth.user).get(public_id=public_id)
    except Ticket.DoesNotExist as e:
        raise HttpError(404, "ticket not found") from e
    return sla_clocks.view(ticket, staff=request.auth.user.is_support_staff)


@router.patch("/{public_id}/priority", auth=SessionAuth(), response=TicketSlaOut)
@require(
    Permission.TICKETS_PRIORITY,
    agent=AgentTier.HUMAN_ONLY,
    target=AgentTargetKind.TICKET,
)
def change_priority(request: AuthedRequest, public_id: str, payload: PriorityIn) -> dict[str, Any]:
    ticket = sla_clocks.change_priority(
        _staff_ticket(request, public_id, Permission.TICKETS_PRIORITY),
        request.auth.user,
        payload.priority,
        payload.reason,
        payload.expected_version,
    )
    return sla_clocks.view(ticket, staff=True)


@router.post("/{public_id}/sla/rebuild", auth=SessionAuth(), response=TicketSlaOut)
@require(Permission.TICKETS_SLA_REBUILD, agent=AgentTier.HUMAN_ONLY, target=AgentTargetKind.TICKET)
def rebuild_sla(request: AuthedRequest, public_id: str) -> dict[str, Any]:
    ticket = _staff_ticket(request, public_id, Permission.TICKETS_SLA_REBUILD)
    sla_clocks.rebuild(ticket, request.auth.user)
    return sla_clocks.view(ticket, staff=True)


def _staff_ticket(
    request: AuthedRequest, public_id: str, permission: Permission, *, reading: bool = False
) -> Ticket:
    try:
        ticket = Ticket.objects.select_related("reporter").get(public_id=public_id)
    except Ticket.DoesNotExist as e:
        raise HttpError(404, "ticket not found") from e
    if reading:
        request.auth.require_reading(permission, ticket)
    else:
        request.auth.require_covering(permission, ticket)
    return ticket


@router.post("/{public_id}/quarantine/reveal", auth=SessionAuth(), response=RevealOut)
@require(Permission.PII_REVEAL, agent=AgentTier.HUMAN_ONLY, target=AgentTargetKind.TICKET)
def reveal(
    request: AuthedRequest, public_id: str, payload: RevealIn, response: HttpResponse
) -> Revealed:
    response["Cache-Control"] = "no-store"
    return PiiReveal(settings.THRESHOLDS.pii_reveal).reveal(
        public_id=public_id,
        actor=request.auth.user,
        placeholder=payload.placeholder,
        reason_code=payload.reason_code,
        reason=payload.reason,
        trace_id=getattr(request, "trace_id", None),
    )


@pii_router.get("/access-log", auth=SessionAuth(), response=list[AccessLogRowOut])
@paginate(LimitOffsetPagination)
@require(Permission.PII_ACCESS_LOG_READ, agent=AgentTier.NONE)
def access_log(request: AuthedRequest, filters: Query[AccessLogFilter]) -> QuerySet[PiiAccessLog]:
    return PiiAccessLog.objects.matching(**filters.dict())


@pii_router.get("/access-log.csv", auth=SessionAuth())
@require(Permission.PII_ACCESS_LOG_READ, agent=AgentTier.NONE)
def access_log_csv(request: AuthedRequest, filters: Query[AccessLogFilter]) -> HttpResponse:
    criteria = filters.dict()
    body = PiiReveal(settings.THRESHOLDS.pii_reveal).export_log(
        PiiAccessLog.objects.matching(**criteria),
        request.auth.user,
        filters.model_dump(mode="json", by_alias=True, exclude_none=True),
    )
    response = HttpResponse(body, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="pii-access-log.csv"'
    response["Cache-Control"] = "no-store"
    return response
