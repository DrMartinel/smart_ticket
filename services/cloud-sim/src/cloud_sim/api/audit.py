"""The cloud's audit log: the helper every change route records itself through, and the route
that reads the log back, a stand-in for an OpenStack deployment's CADF audit pipeline."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

from cloud_sim.api.errors import ApiError, keystone_error
from cloud_sim.api.identity import Admin, Token, cloud_of
from cloud_sim.cloud import Event, Outcome, new_request_id

router = APIRouter(prefix="/audit/v1")

# The most events one read of the log may ask for.
MAX_EVENTS = 100


def request_id_of(request: Request) -> str:
    """The request's `x-openstack-request-id`, set by the app's middleware."""
    request_id: str = getattr(request.state, "request_id", "") or new_request_id()
    return request_id


@contextmanager
def audited(
    request: Request,
    token: Token,
    *,
    project_id: str,
    target_type: str,
    target_id: str,
    target_name: str,
    action: str,
    detail: str = "",
    related_ids: tuple[str, ...] = (),
) -> Iterator[None]:
    """Records the change the block makes: a success, or a failure with the status it raised."""
    cloud = cloud_of(request)

    def record(outcome: Outcome, status: int) -> None:
        cloud.record(
            Event(
                id=str(uuid.uuid4()),
                at=cloud.now(),
                request_id=request_id_of(request),
                project_id=project_id,
                target_type=target_type,
                target_id=target_id,
                target_name=target_name,
                action=action,
                outcome=outcome,
                user_id=token.user.id,
                user_name=token.user.name,
                detail=detail,
                related_ids=related_ids,
                status=status,
            )
        )

    try:
        yield
    except ApiError as e:
        record(Outcome.FAILURE, e.status)
        raise
    record(Outcome.SUCCESS, 202)


@router.get("/events")
def list_events(
    request: Request,
    _: Admin,
    limit: Annotated[int, Query(ge=1, le=MAX_EVENTS)],
    project_id: str | None = None,
    target_id: Annotated[list[str] | None, Query()] = None,
    since: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """The newest events matching every filter given, newest first; a target matches an event
    about it or one that names it among its related resources."""
    try:
        after = datetime.fromisoformat(since) if since else None
    except ValueError:
        raise keystone_error(400, f"since is not an ISO time: {since}") from None
    events = cloud_of(request).find_events(
        project_id=project_id,
        target_ids=set(target_id) if target_id else None,
        since=after,
        request_id=request_id,
        limit=limit,
    )
    return {"events": [event_view(e) for e in events]}


def event_view(event: Event) -> dict[str, Any]:
    return {
        "id": event.id,
        "eventTime": event.at.isoformat(),
        "request_id": event.request_id,
        "project_id": event.project_id,
        "action": event.action,
        "outcome": event.outcome.value,
        "status": event.status,
        "target": {
            "typeURI": event.target_type,
            "id": event.target_id,
            "name": event.target_name,
        },
        "initiator": {
            "id": event.user_id,
            "name": event.user_name,
            "host": {"address": event.source_ip or None},
        },
        "detail": event.detail,
        "related_ids": list(event.related_ids),
    }
