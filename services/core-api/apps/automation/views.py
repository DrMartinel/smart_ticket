"""The automation principal routes: list, create, grant, issue a token, suspend, resume, revoke,
the writes log and the grantable permissions (F18 §h.2)."""

from __future__ import annotations

import uuid

from django.db.models import QuerySet
from ninja import Router, Status

from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import AgentTier, AuthedRequest, SessionAuth, require
from apps.automation.domain.vocabulary import GRANTABLE
from apps.automation.models import AutomationIdleTimer, AutomationWrite
from apps.automation.services.idle import idle_timers
from apps.automation.request_schema import (
    AutomationIdleTimerIn,
    AutomationIdleTimerPatch,
    AutomationPermissionsIn,
    AutomationPrincipalIn,
    AutomationReasonIn,
)
from apps.automation.response_schema import (
    AutomationIdleTimerOut,
    AutomationGrantableOut,
    AutomationPrincipalOut,
    AutomationTokenOut,
    AutomationWriteOut,
)
from apps.automation.services.principals import PrincipalView, automation_principals

router = Router(tags=["automation"])

MANAGE = Permission.AUTOMATION_MANAGE
WRITES_SHOWN = 500


@router.get("/principals", auth=SessionAuth(), response=list[AutomationPrincipalOut])
@require(MANAGE, agent=AgentTier.NONE)
def principals(request: AuthedRequest) -> list[PrincipalView]:
    return automation_principals.views()


@router.post("/principals", auth=SessionAuth(), response={201: AutomationPrincipalOut})
@require(MANAGE, agent=AgentTier.NONE)
def create_principal(request: AuthedRequest, payload: AutomationPrincipalIn) -> Status:
    principal = automation_principals.create(
        request.auth.user,
        name=payload.name,
        description=payload.description,
        permissions=payload.permissions,
        reason=payload.reason,
    )
    return Status(201, automation_principals.view(principal.id))


@router.put(
    "/principals/{principal_id}/permissions", auth=SessionAuth(), response=AutomationPrincipalOut
)
@require(MANAGE, agent=AgentTier.NONE)
def set_permissions(
    request: AuthedRequest, principal_id: uuid.UUID, payload: AutomationPermissionsIn
) -> PrincipalView:
    automation_principals.set_permissions(
        request.auth.user, principal_id, payload.permissions, payload.reason
    )
    return automation_principals.view(principal_id)


@router.post(
    "/principals/{principal_id}/tokens", auth=SessionAuth(), response={201: AutomationTokenOut}
)
@require(MANAGE, agent=AgentTier.NONE)
def issue_token(
    request: AuthedRequest, principal_id: uuid.UUID, payload: AutomationReasonIn
) -> Status:
    issued = automation_principals.issue_token(request.auth.user, principal_id, payload.reason)
    return Status(
        201,
        AutomationTokenOut(
            principal=principal_id,
            prefix=issued.token.prefix,
            secret=issued.secret,
            issued_at=issued.token.issued_at,
        ),
    )


@router.post(
    "/principals/{principal_id}/suspend", auth=SessionAuth(), response=AutomationPrincipalOut
)
@require(MANAGE, agent=AgentTier.NONE)
def suspend(
    request: AuthedRequest, principal_id: uuid.UUID, payload: AutomationReasonIn
) -> PrincipalView:
    automation_principals.suspend(request.auth.user, principal_id, payload.reason)
    return automation_principals.view(principal_id)


@router.post(
    "/principals/{principal_id}/resume", auth=SessionAuth(), response=AutomationPrincipalOut
)
@require(MANAGE, agent=AgentTier.NONE)
def resume(
    request: AuthedRequest, principal_id: uuid.UUID, payload: AutomationReasonIn
) -> PrincipalView:
    automation_principals.resume(request.auth.user, principal_id, payload.reason)
    return automation_principals.view(principal_id)


@router.post(
    "/principals/{principal_id}/revoke", auth=SessionAuth(), response=AutomationPrincipalOut
)
@require(MANAGE, agent=AgentTier.NONE)
def revoke(
    request: AuthedRequest, principal_id: uuid.UUID, payload: AutomationReasonIn
) -> PrincipalView:
    automation_principals.revoke(request.auth.user, principal_id, payload.reason)
    return automation_principals.view(principal_id)


@router.get("/writes", auth=SessionAuth(), response=list[AutomationWriteOut])
@require(MANAGE, agent=AgentTier.NONE)
def writes(request: AuthedRequest) -> QuerySet[AutomationWrite]:
    return AutomationWrite.objects.select_related("principal")[:WRITES_SHOWN]


@router.get("/grantable", auth=SessionAuth(), response=list[AutomationGrantableOut])
@require(MANAGE, agent=AgentTier.NONE)
def grantable(request: AuthedRequest) -> list[AutomationGrantableOut]:
    return [AutomationGrantableOut(permission=p.value, label=p.label) for p in sorted(GRANTABLE)]


@router.get("/idle-timers", auth=SessionAuth(), response=list[AutomationIdleTimerOut])
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def timers(request: AuthedRequest) -> QuerySet[AutomationIdleTimer]:
    return AutomationIdleTimer.objects.select_related("workflow")


@router.post("/idle-timers", auth=SessionAuth(), response={201: AutomationIdleTimerOut})
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def create_timer(request: AuthedRequest, payload: AutomationIdleTimerIn) -> Status:
    return Status(
        201,
        idle_timers.create(
            request.auth.user,
            workflow_id=payload.workflow_id,
            status_key=payload.status_key,
            business_minutes=payload.business_minutes,
            reason=payload.reason,
        ),
    )


@router.patch("/idle-timers/{timer_id}", auth=SessionAuth(), response=AutomationIdleTimerOut)
@require(Permission.WORKFLOWS_MANAGE, agent=AgentTier.NONE)
def change_timer(
    request: AuthedRequest, timer_id: uuid.UUID, payload: AutomationIdleTimerPatch
) -> AutomationIdleTimer:
    return idle_timers.set_active(
        request.auth.user, timer_id, active=payload.is_active, reason=payload.reason
    )
