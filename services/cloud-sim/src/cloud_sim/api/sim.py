"""The simulator's own routes: inject and clear faults, play scenarios, reset the cloud, check health."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from cloud_sim.api.errors import ApiError
from cloud_sim.api.identity import cloud_of
from cloud_sim.api.audit import event_view
from cloud_sim.cloud import Invalid, NotFound, new_request_id
from cloud_sim.faults import Fault, FaultKind
from cloud_sim.scenarios import Director, UnknownScenario

router = APIRouter(prefix="/sim")


class FaultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: FaultKind
    target_id: str | None = None
    params: dict[str, Any] = {}


class ChangeIn(BaseModel):
    """A change made outside the API core-api calls, and the fault it brings, if any."""

    model_config = ConfigDict(extra="forbid")

    target_id: str
    action: str
    detail: str
    user: str | None = None
    fault: FaultIn | None = None
    # 400 or more records a refused request; repeat records it that many times.
    status: int = Field(default=202, ge=200, le=599)
    source_ip: str = ""
    repeat: int = Field(default=1, ge=1, le=100)


@router.post("/changes", status_code=201)
def record_change(request: Request, body: ChangeIn) -> dict[str, Any]:
    """Records a change in the audit log, then adds the fault it brings."""
    cloud = cloud_of(request)
    director = director_of(request)
    director.abandon()
    try:
        for _ in range(body.repeat):
            event = cloud.record_change(
                body.target_id,
                body.action,
                body.detail,
                body.user,
                new_request_id(),
                status=body.status,
                source_ip=body.source_ip,
            )
        fault = (
            cloud.add_fault(body.fault.kind, body.fault.target_id, body.fault.params)
            if body.fault
            else None
        )
    except NotFound as e:
        raise ApiError(404, {"message": str(e)}) from None
    except Invalid as e:
        raise ApiError(400, {"message": str(e)}) from None
    return {"event": event_view(event), "fault": fault_view(fault, director) if fault else None}


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/faults")
def list_faults(request: Request) -> dict[str, Any]:
    cloud = cloud_of(request)
    with cloud.reading():
        faults = list(cloud.faults.values())
    director = director_of(request)
    return {"faults": [fault_view(f, director) for f in faults]}


@router.post("/faults", status_code=201)
def add_fault(request: Request, body: FaultIn) -> dict[str, Any]:
    director = director_of(request)
    director.abandon()
    try:
        fault = cloud_of(request).add_fault(body.kind, body.target_id, body.params)
    except NotFound as e:
        raise ApiError(404, {"message": str(e)}) from None
    except Invalid as e:
        raise ApiError(400, {"message": str(e)}) from None
    return {"fault": fault_view(fault, director)}


@router.delete("/faults/{fault_id}", status_code=204)
def remove_fault(request: Request, fault_id: str) -> Response:
    director_of(request).abandon()
    try:
        cloud_of(request).remove_fault(fault_id)
    except NotFound as e:
        raise ApiError(404, {"message": str(e)}) from None
    return Response(status_code=204)


@router.post("/reset", status_code=204)
def reset(request: Request) -> Response:
    director_of(request).abandon()
    cloud_of(request).reset()
    return Response(status_code=204)


@router.get("/scenarios")
def list_scenarios(request: Request) -> dict[str, Any]:
    return {"scenarios": [s.model_dump(mode="json") for s in director_of(request).scenarios()]}


@router.get("/scenarios/active")
def active_scenario(request: Request) -> dict[str, Any]:
    return {"scenario": director_of(request).active()}


@router.delete("/scenarios/active", status_code=204)
def stop_scenario(request: Request) -> Response:
    director_of(request).stop()
    return Response(status_code=204)


@router.post("/scenarios/{name}")
def start_scenario(request: Request, name: str) -> dict[str, Any]:
    try:
        return {"scenario": director_of(request).start(name)}
    except UnknownScenario:
        raise ApiError(404, {"message": f"Scenario {name} could not be found"}) from None


def director_of(request: Request) -> Director:
    director: Director = request.app.state.director
    return director


def fault_view(fault: Fault, director: Director) -> dict[str, Any]:
    return {
        "id": fault.id,
        "kind": fault.kind.value,
        "target": fault.target.value,
        "target_id": fault.target_id,
        "started_at": fault.started_at.isoformat(),
        "params": fault.params,
        "scenario": director.scenario_of(fault.id),
    }
