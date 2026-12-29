import uuid

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from ninja import Header, Router, Status

from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import AgentTier, AuthedRequest, SessionAuth, require
from apps.agent.models import AgentTargetKind
from apps.itsm_mock.models import ExecutionState, Runbook, RunbookExecution
from apps.tickets.models import Ticket
from apps.itsm_mock.request_schema import (
    CallbackIn,
    ExecuteIn,
    ExecutionResolveIn,
    RunbookChangeIn,
    RunbookIn,
)
from apps.itsm_mock.response_schema import (
    RunbookExecutionOut,
    RunbookOut,
    RunbookPanelOut,
    TicketRunbooksOut,
)
from apps.itsm_mock.services.runbooks import RunbookPanel, TicketRunbooks, runbooks

router = Router(tags=["itsm"])

# ── the catalog ──


@router.get("/runbooks", auth=SessionAuth(), response=list[RunbookOut])
@require(Permission.RUNBOOKS_CATALOG_READ, agent=AgentTier.NONE)
def list_runbooks(request: AuthedRequest) -> QuerySet[Runbook]:
    return Runbook.objects.select_related("approved_by", "drafted_by")


@router.post("/runbooks", auth=SessionAuth(), response={201: RunbookOut})
@require(Permission.RUNBOOKS_CATALOG_MANAGE, agent=AgentTier.NONE)
def create_runbook(request: AuthedRequest, payload: RunbookIn) -> Status[Runbook]:
    return Status(201, runbooks.create(payload.code, payload.fields(), request.auth.user))


@router.patch("/runbooks/{code}", auth=SessionAuth(), response=RunbookOut)
@require(Permission.RUNBOOKS_CATALOG_MANAGE, agent=AgentTier.NONE)
def change_runbook(request: AuthedRequest, code: str, payload: RunbookChangeIn) -> Runbook:
    return runbooks.change(code, payload.changes(), request.auth.user)


@router.post("/runbooks/{code}/activate", auth=SessionAuth(), response=RunbookOut)
@require(Permission.RUNBOOKS_CATALOG_ACTIVATE, agent=AgentTier.NONE)
def activate_runbook(request: AuthedRequest, code: str) -> Runbook:
    return runbooks.activate(code, request.auth.user)


# ── executions ──


@router.get("/tickets/{public_id}/runbooks", auth=SessionAuth(), response=TicketRunbooksOut)
@require(Permission.RUNBOOKS_EXECUTE, agent=AgentTier.READ)
def ticket_runbooks(request: AuthedRequest, public_id: str) -> TicketRunbooks:
    ticket = get_object_or_404(Ticket, public_id=public_id)
    request.auth.require_covering(Permission.TICKETS_READ, ticket)
    return runbooks.ticket_panel(public_id, request.auth.user)


@router.post(
    "/tickets/{public_id}/runbooks/{code}/execute",
    auth=SessionAuth(),
    response=RunbookExecutionOut,
)
@require(Permission.RUNBOOKS_EXECUTE, agent=AgentTier.NONE)
def execute_on_ticket(
    request: AuthedRequest, public_id: str, code: str, payload: ExecuteIn
) -> RunbookExecution:
    ticket = get_object_or_404(Ticket, public_id=public_id)
    request.auth.require_covering(Permission.TICKETS_READ, ticket)
    return runbooks.execute_on_ticket(public_id, code, request.auth.user, payload.payload)


@router.get("/review-items/{item_id}/runbook", auth=SessionAuth(), response=RunbookPanelOut)
@require(Permission.RUNBOOKS_EXECUTE, agent=AgentTier.NONE)
def runbook_panel(request: AuthedRequest, item_id: uuid.UUID) -> RunbookPanel:
    return runbooks.panel(item_id)


@router.post("/review-items/{item_id}/execute", auth=SessionAuth(), response=RunbookExecutionOut)
@require(
    Permission.RUNBOOKS_EXECUTE,
    agent=AgentTier.HUMAN_ONLY,
    target=AgentTargetKind.REVIEW_ITEM,
)
def execute(request: AuthedRequest, item_id: uuid.UUID, payload: ExecuteIn) -> RunbookExecution:
    return runbooks.execute(item_id, request.auth.user, payload.payload)


@router.post("/executions/{execution_id}/resolve", auth=SessionAuth(), response=RunbookExecutionOut)
@require(
    Permission.RUNBOOKS_EXECUTE,
    agent=AgentTier.HUMAN_ONLY,
    target=AgentTargetKind.RUNBOOK_EXECUTION,
)
def resolve(
    request: AuthedRequest, execution_id: uuid.UUID, payload: ExecutionResolveIn
) -> RunbookExecution:
    return runbooks.resolve(
        execution_id, request.auth.user, ExecutionState(payload.state), payload.note
    )


@router.post(
    "/executions/{execution_id}/callback",
    auth=None,
    response={204: None},
    url_name="itsm_execution_callback",
)
def callback(
    request: AuthedRequest,
    execution_id: uuid.UUID,
    payload: CallbackIn,
    x_itsm_token: str = Header(...),
) -> Status[None]:
    runbooks.complete_callback(
        execution_id,
        token=x_itsm_token,
        state=ExecutionState(payload.state),
        external_ref=payload.external_ref,
        error=payload.error,
    )
    return Status(204, None)
