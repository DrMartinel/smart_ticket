"""What a Help Box ticket's report-time cues read about its context (ADR-0066): the cloud's
recent changes, the failed request the filing names, service health, the account and earlier
tickets, and a server's placement, fault and console; and the summary code writes from each, in
numbers and names."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Self

from apps.infra.domain.cues import Clock, Finding
from apps.infra.domain.untrusted import WITHHELD
from apps.infra.domain.vocabulary import CueStatus

# The services each kind of resource runs on, by the binary its health read names.
COMPUTE_BINARY = "nova-compute"
VOLUME_BINARY = "cinder-volume"


@dataclass(frozen=True)
class Change:
    """One change the cloud's audit log recorded."""

    at: datetime
    request_id: str
    project_id: str
    action: str
    outcome: str
    status: int
    target_id: str
    target_name: str
    user_name: str
    detail: str

    @classmethod
    def of(cls, event: dict[str, Any]) -> Change:
        return cls(
            at=datetime.fromisoformat(event["eventTime"]),
            request_id=str(event["request_id"]),
            project_id=str(event["project_id"]),
            action=str(event["action"]),
            outcome=str(event["outcome"]),
            status=int(event["status"]),
            target_id=str(event["target"]["id"]),
            target_name=str(event["target"]["name"]),
            user_name=str(event["initiator"]["name"]),
            detail=str(event.get("detail") or ""),
        )

    def free_text(self) -> list[str]:
        return [self.target_name, self.user_name, self.detail]

    def with_free_text(self, texts: list[str]) -> Self:
        target_name, user_name, detail = texts
        return replace(self, target_name=target_name, user_name=user_name, detail=detail)

    def failed(self) -> bool:
        return self.outcome != "success"

    def row(self) -> dict[str, Any]:
        return {
            "at": self.at.isoformat(),
            "request_id": self.request_id,
            "action": self.action,
            "outcome": self.outcome,
            "status": self.status,
            "target": self.target_name,
            "user": self.user_name,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class Service:
    """One control-plane service and whether it is up."""

    binary: str
    host: str
    zone: str
    up: bool

    def free_text(self) -> list[str]:
        return []

    def with_free_text(self, texts: list[str]) -> Self:
        return self


@dataclass(frozen=True)
class Placement:
    """Where a server runs: its host, its zone and its fault, when it has one."""

    host: str
    zone: str
    fault_message: str
    fault_details: str

    def free_text(self) -> list[str]:
        return [self.fault_message, self.fault_details]

    def with_free_text(self, texts: list[str]) -> Self:
        message, details = texts
        return replace(self, fault_message=message, fault_details=details)


@dataclass(frozen=True)
class Console:
    """The last lines of a server's console, oldest first."""

    lines: list[str]

    def free_text(self) -> list[str]:
        return list(self.lines)

    def with_free_text(self, texts: list[str]) -> Self:
        return replace(self, lines=texts)


@dataclass(frozen=True)
class Account:
    """The reporter's company as core-api knows it, and whether its cloud domain is enabled."""

    customer: str | None
    tier: str | None
    enabled: bool | None

    def free_text(self) -> list[str]:
        return []

    def with_free_text(self, texts: list[str]) -> Self:
        return self


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# ── the context ──


def changes_finding(name: str, changes: list[Change], minutes: int, clock: Clock) -> Finding:
    if not changes:
        return Finding(
            CueStatus.EMPTY, f"No changes to {name} in the last {minutes} min", {"changes": []}
        )
    ordered = sorted(changes, key=lambda c: c.at)
    parts = [
        f"{c.action} by {c.user_name} at {clock.at(c.at)}"
        + (f" (failed, {c.status})" if c.failed() else "")
        for c in ordered
    ]
    return Finding(
        CueStatus.OK,
        f"{plural(len(ordered), 'change')} to {name} in the last {minutes} min: "
        + "; ".join(parts),
        {"changes": [c.row() for c in ordered]},
    )


def failed_request_finding(request_id: str | None, found: Change | None, clock: Clock) -> Finding:
    if request_id is None:
        return Finding(CueStatus.EMPTY, "The filing named no failed request", {})
    if found is None:
        return Finding(
            CueStatus.EMPTY,
            f"The audit log has no request {request_id} in the reporter's projects",
            {"request_id": request_id},
        )
    verb = "failed" if found.failed() else "succeeded"
    return Finding(
        CueStatus.OK,
        f"Request {request_id}: {found.action} of {found.target_name} {verb} "
        f"with {found.status} at {clock.at(found.at)}",
        {"change": found.row()},
    )


def health_finding(
    services: list[Service], zone: str | None, incidents: list[tuple[str, str]]
) -> Finding:
    """Service health in `zone` (every zone when None), and the open incidents."""
    shown = [s for s in services if zone is None or s.zone == zone]
    down = [s for s in shown if not s.up]
    where = f"in {zone}" if zone else "in every zone"
    parts = [
        f"{len(down)} of {len(shown)} services down {where}"
        + (": " + ", ".join(f"{s.binary} on {s.host}" for s in down) if down else "")
    ]
    if incidents:
        parts.append(
            plural(len(incidents), "open incident")
            + ": "
            + "; ".join(f"{pid} {title}" for pid, title in incidents)
        )
    else:
        parts.append("no open incidents")
    return Finding(
        CueStatus.OK,
        ", ".join(parts),
        {
            "zone": zone,
            "down": [{"binary": s.binary, "host": s.host, "zone": s.zone} for s in down],
            "services": len(shown),
            "incidents": [{"public_id": pid, "title": title} for pid, title in incidents],
        },
    )


def account_finding(account: Account) -> Finding:
    who = (
        f"{account.customer}, tier {account.tier}"
        if account.customer
        else "No customer company on record"
    )
    if account.enabled is None:
        state = "no cloud account found"
    else:
        state = "cloud account active" if account.enabled else "cloud account suspended"
    return Finding(
        CueStatus.OK,
        f"{who}; {state}",
        {"customer": account.customer, "tier": account.tier, "enabled": account.enabled},
    )


def history_finding(name: str, tickets: list[str], days: int) -> Finding:
    if not tickets:
        return Finding(
            CueStatus.EMPTY,
            f"No other tickets about {name} or its project in the last {days} days",
            {"tickets": []},
        )
    return Finding(
        CueStatus.OK,
        f"{plural(len(tickets), 'other ticket')} about {name} or its project in the last "
        f"{days} days: " + ", ".join(tickets),
        {"tickets": tickets},
    )


# ── a server ──


def placement_finding(name: str, placement: Placement, host_up: bool | None) -> Finding:
    state = {True: "up", False: "down", None: "state unknown"}[host_up]
    return Finding(
        CueStatus.OK,
        f"{name} runs on {placement.host} ({state}) in {placement.zone}",
        {"host": placement.host, "zone": placement.zone, "host_up": host_up},
    )


def fault_finding(name: str, placement: Placement) -> Finding:
    if not placement.fault_message:
        return Finding(CueStatus.EMPTY, f"The cloud shows no fault on {name}", {})
    return Finding(
        CueStatus.OK,
        f"Fault on {name}: {placement.fault_message}",
        {"message": placement.fault_message, "details": placement.fault_details},
    )


def console_finding(name: str, console: Console) -> Finding:
    if not console.lines:
        return Finding(CueStatus.EMPTY, f"{name}'s console is empty", {"lines": []})
    withheld = sum(1 for line in console.lines if line == WITHHELD)
    note = f", {withheld} withheld" if withheld else ""
    return Finding(
        CueStatus.OK,
        f"Last {plural(len(console.lines), 'console line')} of {name}{note}",
        {"lines": console.lines, "withheld": withheld},
    )


# ── a volume ──


def volume_state_finding(
    name: str, status: str, zone: str | None, services: list[Service]
) -> Finding:
    storage = [
        s for s in services if s.binary == VOLUME_BINARY and (zone is None or s.zone == zone)
    ]
    down = [s for s in storage if not s.up]
    where = f" in {zone}" if zone else ""
    backend = (
        f"{len(down)} of {len(storage)} storage services down{where}"
        if storage
        else f"no storage service listed{where}"
    )
    return Finding(
        CueStatus.OK,
        f"{name} is {status}; {backend}",
        {"status": status, "zone": zone, "down": [s.host for s in down]},
    )
