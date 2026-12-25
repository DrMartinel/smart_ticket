"""Runbook plan routes: the library, approval, turning live, intentions and the offline loop
(F23, ADR-0079)."""

from __future__ import annotations

import uuid
from typing import Any

from ninja import Router, Status

from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import AgentTier, AuthedRequest, SessionAuth, require
from apps.plans.domain.vocabulary import Preview, Readiness
from apps.plans.models import Plan, PlanIntention, PlanLoopRun
from apps.plans.request_schema import (
    PlanFirstDraftIn,
    PlanIn,
    PlanLoopChoiceIn,
    PlanLoopIn,
    PlanPreviewIn,
    PlanReasonIn,
    PlanVersionIn,
)
from apps.plans.response_schema import (
    PlanCatalogOut,
    PlanIntentionOut,
    PlanLoopRunOut,
    PlanOut,
    PlanPreviewOut,
    PlanReadinessOut,
)
from apps.plans.services.loop import plan_loops
from apps.plans.services.plans import plans

router = Router(tags=["plans"])

INTENTIONS_SHOWN = 200
PICKS_SHOWN = 5
LOOP_RUNS_SHOWN = 50


@router.get("", auth=SessionAuth(), response=list[PlanOut])
@require(Permission.RUNBOOKS_CATALOG_READ, agent=AgentTier.NONE)
def list_plans(request: AuthedRequest) -> list[Plan]:
    return plans.all(PICKS_SHOWN)


@router.get("/catalog", auth=SessionAuth(), response=PlanCatalogOut)
@require(Permission.RUNBOOKS_CATALOG_READ, agent=AgentTier.NONE)
def plan_catalog(request: AuthedRequest) -> dict[str, Any]:
    return plans.catalog()


@router.get("/readiness", auth=SessionAuth(), response=list[PlanReadinessOut])
@require(Permission.RUNBOOKS_CATALOG_READ, agent=AgentTier.NONE)
def plan_readiness(request: AuthedRequest) -> list[Readiness]:
    return plans.readiness()


@router.post("", auth=SessionAuth(), response={201: PlanOut})
@require(Permission.RUNBOOKS_CATALOG_MANAGE, agent=AgentTier.NONE)
def create_plan(request: AuthedRequest, payload: PlanIn) -> Status[Plan]:
    plan = plans.create(
        payload.code,
        payload.goal,
        payload.runbook,
        payload.context,
        request.auth.user,
        payload.reason,
    )
    return Status(201, plan)


@router.post("/preview", auth=SessionAuth(), response=PlanPreviewOut)
@require(Permission.RUNBOOKS_CATALOG_MANAGE, agent=AgentTier.NONE)
def preview_plan(request: AuthedRequest, payload: PlanPreviewIn) -> Preview:
    return plans.preview(payload.goal, payload.runbook, payload.context)


@router.post("/{code}/versions", auth=SessionAuth(), response={201: PlanOut})
@require(Permission.RUNBOOKS_CATALOG_MANAGE, agent=AgentTier.NONE)
def new_plan_version(request: AuthedRequest, code: str, payload: PlanVersionIn) -> Status[Plan]:
    plan = plans.new_version(
        code, payload.context, request.auth.user, payload.reason, payload.runbook
    )
    return Status(201, plan)


@router.post("/{code}/versions/{version}/approve", auth=SessionAuth(), response=PlanOut)
@require(Permission.RUNBOOKS_EXECUTE, agent=AgentTier.NONE)
def approve_plan(request: AuthedRequest, code: str, version: int, payload: PlanReasonIn) -> Plan:
    return plans.approve(code, version, request.auth.user, payload.reason)


@router.post("/{code}/versions/{version}/live", auth=SessionAuth(), response=PlanOut)
@require(Permission.RUNBOOKS_EXECUTE, agent=AgentTier.NONE)
def make_plan_live(request: AuthedRequest, code: str, version: int, payload: PlanReasonIn) -> Plan:
    return plans.make_live(code, version, request.auth.user, payload.reason)


@router.post("/{code}/versions/{version}/take-over", auth=SessionAuth(), response=PlanOut)
@require(Permission.RUNBOOKS_EXECUTE, agent=AgentTier.NONE)
def take_plan_over(request: AuthedRequest, code: str, version: int, payload: PlanReasonIn) -> Plan:
    return plans.take_over(code, version, request.auth.user, payload.reason)


@router.post("/{code}/versions/{version}/retire", auth=SessionAuth(), response=PlanOut)
@require(Permission.RUNBOOKS_EXECUTE, agent=AgentTier.NONE)
def retire_plan(request: AuthedRequest, code: str, version: int, payload: PlanReasonIn) -> Plan:
    return plans.retire(code, version, request.auth.user, payload.reason)


@router.get("/intentions", auth=SessionAuth(), response=list[PlanIntentionOut])
@require(Permission.RUNBOOKS_CATALOG_READ, agent=AgentTier.NONE)
def list_intentions(request: AuthedRequest) -> list[PlanIntention]:
    return plans.intentions(INTENTIONS_SHOWN)


@router.post("/loops", auth=SessionAuth(), response={201: PlanLoopRunOut})
@require(Permission.RUNBOOKS_CATALOG_MANAGE, agent=AgentTier.NONE)
def start_plan_loop(request: AuthedRequest, payload: PlanLoopIn) -> Status[PlanLoopRun]:
    run = plan_loops.start(
        payload.code,
        payload.goal,
        payload.runbook,
        payload.base_context,
        request.auth.user,
        payload.version,
    )
    return Status(201, run)


@router.post("/loops/draft", auth=SessionAuth(), response={201: PlanLoopRunOut})
@require(Permission.RUNBOOKS_CATALOG_MANAGE, agent=AgentTier.NONE)
def draft_first_plan(request: AuthedRequest, payload: PlanFirstDraftIn) -> Status[PlanLoopRun]:
    return Status(201, plan_loops.draft(payload.runbook, request.auth.user))


@router.post("/loops/{run_id}/choose", auth=SessionAuth(), response=PlanLoopRunOut)
@require(Permission.RUNBOOKS_CATALOG_MANAGE, agent=AgentTier.NONE)
def choose_plan_loop(
    request: AuthedRequest, run_id: uuid.UUID, payload: PlanLoopChoiceIn
) -> PlanLoopRun:
    return plan_loops.choose(run_id, payload.use_suggested, request.auth.user)


@router.get("/loops", auth=SessionAuth(), response=list[PlanLoopRunOut])
@require(Permission.RUNBOOKS_CATALOG_READ, agent=AgentTier.NONE)
def list_plan_loops(request: AuthedRequest) -> list[PlanLoopRun]:
    return plans.loop_runs(LOOP_RUNS_SHOWN)


@router.get("/loops/{run_id}", auth=SessionAuth(), response=PlanLoopRunOut)
@require(Permission.RUNBOOKS_CATALOG_READ, agent=AgentTier.NONE)
def get_plan_loop(request: AuthedRequest, run_id: uuid.UUID) -> PlanLoopRun:
    return plans.loop_run(run_id)
