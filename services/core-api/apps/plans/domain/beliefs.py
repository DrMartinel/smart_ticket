"""What a ticket's handoff cues verified about each resource it is about: the only facts a plan's
context may read (F23 BR-F23-01)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from apps.infra.domain.verdicts import concern, unread
from apps.infra.domain.vocabulary import ResourceKind, ResourceSource


class BeliefKind(StrEnum):
    ENUM = "enum"
    BOOL = "bool"
    NUMBER = "number"


UNKNOWN = "unknown"

NOVA_STATUSES = (
    "ACTIVE",
    "BUILD",
    "DELETED",
    "ERROR",
    "HARD_REBOOT",
    "MIGRATING",
    "PAUSED",
    "REBOOT",
    "RESCUE",
    "RESIZE",
    "SHELVED",
    "SHELVED_OFFLOADED",
    "SHUTOFF",
    "SOFT_DELETED",
    "SUSPENDED",
    "VERIFY_RESIZE",
    UNKNOWN,
)
CONCERNS = ("none", "warn", "danger", UNKNOWN)


@dataclass(frozen=True)
class BeliefSpec:
    kind: BeliefKind
    values: tuple[str, ...] = ()
    meaning: str = ""


BELIEFS: dict[str, BeliefSpec] = {
    "server.status": BeliefSpec(
        BeliefKind.ENUM, NOVA_STATUSES, "the server's Nova status as the server.state cue read it"
    ),
    "server.state.concern": BeliefSpec(BeliefKind.ENUM, CONCERNS, "the server.state cue's verdict"),
    "server.fault.present": BeliefSpec(
        BeliefKind.BOOL, meaning="Nova reports a fault on the server"
    ),
    "server.host_up": BeliefSpec(
        BeliefKind.BOOL, meaning="the compute service on the server's host is up"
    ),
    "server.error_logs.total": BeliefSpec(
        BeliefKind.NUMBER, meaning="error log lines the server wrote in the cue window"
    ),
    "context.health.concern": BeliefSpec(
        BeliefKind.ENUM, CONCERNS, "the cloud's own services' health verdict"
    ),
    "context.changes.concern": BeliefSpec(
        BeliefKind.ENUM, CONCERNS, "failed changes on the reporter's projects in the window"
    ),
    "resource.source": BeliefSpec(
        BeliefKind.ENUM,
        tuple(s.value for s in ResourceSource),
        "how the cue run came to link the resource",
    ),
    "run.servers_linked": BeliefSpec(
        BeliefKind.NUMBER, meaning="servers the cue run linked for the ticket"
    ),
}


# (template, status, evidence) as a `ticket_cues` row stores it.
CueRow = tuple[str, str, dict[str, Any]]


@dataclass(frozen=True)
class ResourceBeliefs:
    """The verified facts about one resource a ticket's handoff cue run linked."""

    resource_id: str
    project_id: str
    kind: str
    values: dict[str, Any] = field(default_factory=dict)
    # The resource's own server.state cue, the one a re-check compares against.
    state_cue: CueRow | None = None
    # Whether the reporter let support start it when they sent the ticket.
    start_requested: bool = False
    # Whether the audit log's last power change on it is a stop someone made; None when unread.
    stopped_by_someone: bool | None = None

    def get(self, name: str) -> Any:
        return self.values.get(name)


def _verdict(row: CueRow | None) -> str:
    if row is None:
        return UNKNOWN
    if unread(row[1]):
        return UNKNOWN
    found = concern(*row)
    return found.value if found is not None else "none"


def _status(row: CueRow | None) -> str:
    if row is None or unread(row[1]):
        return UNKNOWN
    status = row[2].get("status")
    return status if isinstance(status, str) and status in NOVA_STATUSES else UNKNOWN


def _fault(rows: list[CueRow]) -> bool | None:
    found = [r for r in rows if r[0] == "server.fault"]
    if not found or any(unread(r[1]) for r in found):
        return None
    return any(r[1] == "ok" for r in found)


def _host_up(row: CueRow | None) -> bool | None:
    if row is None or unread(row[1]):
        return None
    value = row[2].get("host_up")
    return value if isinstance(value, bool) else None


def _total(row: CueRow | None) -> float | None:
    if row is None or unread(row[1]):
        return None
    value = row[2].get("total")
    return float(value) if isinstance(value, (int, float)) else None


# The audit log's actions that turn a server on or off.
_POWER = frozenset({"start", "stop", "reboot", "hard_reboot"})


def _stopped_by_someone(row: CueRow | None) -> bool | None:
    if row is None or unread(row[1]):
        return None
    power = [
        c["action"]
        for c in sorted(row[2].get("changes", ()), key=lambda c: datetime.fromisoformat(c["at"]))
        if c["outcome"] == "success" and c["action"] in _POWER
    ]
    return bool(power) and power[-1] == "stop"


def _first(rows: list[CueRow], template: str) -> CueRow | None:
    return next((r for r in rows if r[0] == template), None)


def resource_beliefs(
    resource_id: str,
    project_id: str,
    kind: str,
    source: str,
    own: list[CueRow],
    ticket_wide: list[CueRow],
    servers_linked: int,
    start_requested: bool = False,
) -> ResourceBeliefs:
    """The beliefs about one linked resource from its own cues and the run's ticket-wide ones."""
    state = _first(own, "server.state") if kind == ResourceKind.SERVER.value else None
    values: dict[str, Any] = {
        "server.status": _status(state),
        "server.state.concern": _verdict(state),
        "server.fault.present": _fault(own),
        "server.host_up": _host_up(_first(own, "server.placement")),
        "server.error_logs.total": _total(_first(own, "server.error_logs")),
        "context.health.concern": _verdict(_first(ticket_wide, "context.health")),
        "context.changes.concern": _verdict(
            _first(own, "context.changes") or _first(ticket_wide, "context.changes")
        ),
        "resource.source": source,
        "run.servers_linked": float(servers_linked),
    }
    return ResourceBeliefs(
        resource_id,
        project_id,
        kind,
        values,
        state,
        start_requested,
        _stopped_by_someone(_first(own, "context.changes")),
    )
