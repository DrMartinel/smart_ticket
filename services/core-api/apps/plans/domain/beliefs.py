"""What a ticket's handoff cues verified about each resource it is about: the only facts a plan's
context may read (F23 BR-F23-01)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from apps.infra.domain.verdicts import concern, unread
from apps.infra.domain.vocabulary import CueStatus, ResourceKind, ResourceSource


class BeliefKind(StrEnum):
    ENUM = "enum"
    BOOL = "bool"
    NUMBER = "number"


class Unit(StrEnum):
    """What a number belief counts in."""

    COUNT = "count"
    # 0 to 1, shown as a percentage.
    RATIO = "ratio"
    MINUTES = "minutes"


class Lookback(StrEnum):
    """The period before the ticket a belief covers."""

    READINGS = "readings"
    CHANGES = "changes"
    HISTORY = "history"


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
    unit: Unit | None = None
    # Only a person writes a condition on it; the drafter is neither shown it nor allowed to name it.
    by_hand: bool = False
    # Its cue is read only on tickets that call for it.
    on_demand: bool = False
    # None for one read at a single moment.
    lookback: Lookback | None = None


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
        BeliefKind.NUMBER,
        meaning="error log lines the server wrote in the cue window",
        unit=Unit.COUNT,
        lookback=Lookback.READINGS,
    ),
    "context.health.concern": BeliefSpec(
        BeliefKind.ENUM, CONCERNS, "the cloud's own services' health verdict"
    ),
    "context.changes.concern": BeliefSpec(
        BeliefKind.ENUM,
        CONCERNS,
        "failed changes on the reporter's projects in the window",
        lookback=Lookback.CHANGES,
    ),
    "resource.source": BeliefSpec(
        BeliefKind.ENUM,
        tuple(s.value for s in ResourceSource),
        "how the cue run came to link the resource",
    ),
    "run.servers_linked": BeliefSpec(
        BeliefKind.NUMBER,
        meaning="servers the cue run linked for the ticket",
        unit=Unit.COUNT,
    ),
    "server.cpu.peak": BeliefSpec(
        BeliefKind.NUMBER,
        meaning="the server's highest CPU use in the cue window",
        unit=Unit.RATIO,
        by_hand=True,
        lookback=Lookback.READINGS,
    ),
    "server.cpu.latest": BeliefSpec(
        BeliefKind.NUMBER,
        meaning="the server's CPU use when the cue was read",
        unit=Unit.RATIO,
        by_hand=True,
    ),
    "server.memory.peak": BeliefSpec(
        BeliefKind.NUMBER,
        meaning="the server's highest memory use in the cue window",
        unit=Unit.RATIO,
        by_hand=True,
        lookback=Lookback.READINGS,
    ),
    "server.memory.latest": BeliefSpec(
        BeliefKind.NUMBER,
        meaning="the server's memory use when the cue was read",
        unit=Unit.RATIO,
        by_hand=True,
    ),
    "server.minutes_since_change": BeliefSpec(
        BeliefKind.NUMBER,
        meaning="minutes from the server's last change of state to the end of the cue run",
        unit=Unit.MINUTES,
        by_hand=True,
    ),
    "server.alerts.count": BeliefSpec(
        BeliefKind.NUMBER,
        meaning="alerts firing on the server",
        unit=Unit.COUNT,
        by_hand=True,
    ),
    "context.history.tickets": BeliefSpec(
        BeliefKind.NUMBER,
        meaning="other recent tickets about the resource or its project",
        unit=Unit.COUNT,
        by_hand=True,
        lookback=Lookback.HISTORY,
    ),
    "server.alerts.concern": BeliefSpec(
        BeliefKind.ENUM, CONCERNS, "the server's alerts verdict", by_hand=True
    ),
    "context.account.concern": BeliefSpec(
        BeliefKind.ENUM, CONCERNS, "the reporter's cloud account verdict", by_hand=True
    ),
    "context.quota.concern": BeliefSpec(
        BeliefKind.ENUM, CONCERNS, "the project's quota verdict", by_hand=True, on_demand=True
    ),
    "context.access.concern": BeliefSpec(
        BeliefKind.ENUM,
        CONCERNS,
        "the reporter's access verdict",
        by_hand=True,
        on_demand=True,
        lookback=Lookback.CHANGES,
    ),
    "context.security.concern": BeliefSpec(
        BeliefKind.ENUM,
        CONCERNS,
        "the refused requests verdict",
        by_hand=True,
        on_demand=True,
        lookback=Lookback.CHANGES,
    ),
    "context.request.concern": BeliefSpec(
        BeliefKind.ENUM,
        CONCERNS,
        "the verdict on the cloud request the ticket names",
        by_hand=True,
        on_demand=True,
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


def _on_demand(row: CueRow | None) -> str | None:
    """The verdict of a cue only some tickets call for; None when this one did not."""
    return None if row is None else _verdict(row)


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


def _number(row: CueRow | None, key: str) -> float | None:
    if row is None or unread(row[1]):
        return None
    value = row[2].get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _count(row: CueRow | None, key: str) -> float | None:
    if row is None or unread(row[1]):
        return None
    if row[1] == CueStatus.EMPTY.value:
        return 0.0
    rows = row[2].get(key)
    return float(len(rows)) if isinstance(rows, list) else None


def _minutes_since_change(state: CueRow | None, read_at: datetime | None) -> float | None:
    """Whole minutes from the server's last change to `read_at`; None for one after it."""
    if state is None or unread(state[1]) or read_at is None:
        return None
    try:
        changed = datetime.fromisoformat(str(state[2].get("updated")))
    except ValueError:
        return None
    if changed.tzinfo is None:
        changed = changed.replace(tzinfo=UTC)
    return float((read_at - changed) // timedelta(minutes=1)) if changed <= read_at else None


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
    read_at: datetime | None = None,
) -> ResourceBeliefs:
    """The beliefs about one linked resource from its own cues and the run's ticket-wide ones,
    in a run that finished at `read_at`."""
    state = _first(own, "server.state") if kind == ResourceKind.SERVER.value else None
    cpu, memory = _first(own, "server.cpu"), _first(own, "server.memory")
    alerts = _first(own, "server.alerts")
    values: dict[str, Any] = {
        "server.status": _status(state),
        "server.state.concern": _verdict(state),
        "server.fault.present": _fault(own),
        "server.host_up": _host_up(_first(own, "server.placement")),
        "server.error_logs.total": _number(_first(own, "server.error_logs"), "total"),
        "context.health.concern": _verdict(_first(ticket_wide, "context.health")),
        "context.changes.concern": _verdict(
            _first(own, "context.changes") or _first(ticket_wide, "context.changes")
        ),
        "resource.source": source,
        "run.servers_linked": float(servers_linked),
        "server.cpu.peak": _number(cpu, "peak"),
        "server.cpu.latest": _number(cpu, "latest"),
        "server.memory.peak": _number(memory, "peak"),
        "server.memory.latest": _number(memory, "latest"),
        "server.minutes_since_change": _minutes_since_change(state, read_at),
        "server.alerts.count": _count(alerts, "alerts"),
        "context.history.tickets": _count(_first(own, "context.history"), "tickets"),
        "server.alerts.concern": _verdict(alerts),
        "context.account.concern": _verdict(_first(ticket_wide, "context.account")),
        "context.quota.concern": _on_demand(_first(own, "context.quota")),
        "context.access.concern": _on_demand(_first(ticket_wide, "context.access")),
        "context.security.concern": _on_demand(_first(ticket_wide, "context.security")),
        "context.request.concern": _on_demand(_first(ticket_wide, "context.request")),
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
