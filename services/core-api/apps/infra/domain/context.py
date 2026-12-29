"""What a Help Box ticket's report-time cues read about its context (ADR-0069): the cloud's
recent changes, the cloud request the ticket names, service health, the account, earlier
tickets, access, quotas and refused requests, a server's placement, fault, console and firewall,
and a network's ports; and the summary code writes from each, in numbers and names."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Self

from apps.infra.domain.cues import ACCESS_STATUSES, Clock, Finding
from apps.infra.domain.resources import Port, Rule, SecurityGroup
from apps.infra.domain.untrusted import WITHHELD
from apps.infra.domain.vocabulary import CueStatus

# The services each kind of resource runs on, by the binary its health read names.
COMPUTE_BINARY = "nova-compute"
VOLUME_BINARY = "cinder-volume"

# The audit log's actions that turn a server on or off.
POWER_ACTIONS = frozenset({"start", "stop", "reboot", "hard_reboot"})

# Each quota's name as a summary writes it, and its unit.
QUOTA_NAMES = {
    "instances": ("servers", ""),
    "cores": ("vCPUs", ""),
    "ram": ("RAM", " MB"),
    "volumes": ("volumes", ""),
    "gigabytes": ("volume storage", " GB"),
}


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
    user_id: str = ""
    source_ip: str = ""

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
            user_id=str(event["initiator"].get("id") or ""),
            source_ip=str((event["initiator"].get("host") or {}).get("address") or ""),
        )

    def free_text(self) -> list[str]:
        return [self.target_name, self.user_name, self.detail]

    def with_free_text(self, texts: list[str]) -> Self:
        target_name, user_name, detail = texts
        return replace(self, target_name=target_name, user_name=user_name, detail=detail)

    def failed(self) -> bool:
        return self.outcome != "success"

    def turned(self, server_id: str) -> bool:
        """Whether it turned the server on or off."""
        return self.target_id == server_id and self.action in POWER_ACTIONS and not self.failed()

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
            "source_ip": self.source_ip or None,
        }

    def refused_access(self) -> bool:
        return self.status in ACCESS_STATUSES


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


@dataclass(frozen=True)
class ApiKey:
    """One API key a person made, and when it expires."""

    name: str
    expires_at: datetime | None

    def free_text(self) -> list[str]:
        return [self.name]

    def with_free_text(self, texts: list[str]) -> Self:
        (name,) = texts
        return replace(self, name=name)


@dataclass(frozen=True)
class Access:
    """The reporter's cloud user: its id and name, its role in each project, and its API keys."""

    user_id: str
    user_name: str
    roles: list[tuple[str, str]]
    keys: list[ApiKey]

    def free_text(self) -> list[str]:
        return [k.name for k in self.keys]

    def with_free_text(self, texts: list[str]) -> Self:
        return replace(self, keys=[replace(k, name=n) for k, n in zip(self.keys, texts)])


@dataclass(frozen=True)
class Quota:
    """One of a project's limits and how much of it the project uses; a limit of -1 has none."""

    name: str
    limit: int
    in_use: int

    def free_text(self) -> list[str]:
        return []

    def with_free_text(self, texts: list[str]) -> Self:
        return self


@dataclass(frozen=True)
class Headroom:
    """What one zone's compute hosts have free, counting only the hosts that are up."""

    zone: str
    hosts_up: int
    hosts: int
    vcpus_free: int
    ram_free_mb: int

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


def request_finding(request_id: str, found: Change | None, clock: Clock) -> Finding:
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


def power_finding(name: str, last: Change | None, days: int) -> Finding:
    if last is None:
        return Finding(
            CueStatus.EMPTY, f"Nobody turned {name} on or off in the last {days} days", {}
        )
    return Finding(
        CueStatus.OK,
        f"Last power change to {name}: {last.action} by {last.user_name} on {last.at:%Y-%m-%d}",
        last.row(),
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


# ── access, quotas and security ──


def access_finding(
    access: Access | None, refused: list[Change], now: datetime, minutes: int, clock: Clock
) -> Finding:
    """The reporter's roles and API keys, and the requests of theirs the cloud refused."""
    if access is None:
        return Finding(CueStatus.EMPTY, "The reporter has no cloud user", {})
    roles = ", ".join(f"{role} in {project}" for project, role in access.roles) or "no role"
    expired = [k for k in access.keys if k.expires_at is not None and k.expires_at <= now]
    parts = [f"{access.user_name} holds {roles}"]
    if expired:
        parts.append(
            f"{len(expired)} of {plural(len(access.keys), 'API key')} expired: "
            + ", ".join(f"{k.name} on {k.expires_at:%Y-%m-%d}" for k in expired if k.expires_at)
        )
    else:
        parts.append(f"{plural(len(access.keys), 'API key')}, none expired")
    mine = sorted((c for c in refused if c.user_id == access.user_id), key=lambda c: c.at)
    if mine:
        parts.append(
            f"{plural(len(mine), 'request')} refused in the last {minutes} min: "
            + "; ".join(
                f"{c.action} of {c.target_name} ({c.status}) at {clock.at(c.at)}" for c in mine
            )
        )
    else:
        parts.append(f"no request of theirs refused in the last {minutes} min")
    return Finding(
        CueStatus.OK,
        "; ".join(parts),
        {
            "user": access.user_name,
            "roles": [{"project": p, "role": r} for p, r in access.roles],
            "keys": [
                {
                    "name": k.name,
                    "expires_at": k.expires_at.isoformat() if k.expires_at else None,
                    "expired": k in expired,
                }
                for k in access.keys
            ],
            "refused": [c.row() for c in mine],
        },
    )


def _quota_text(quota: Quota) -> str:
    label, unit = QUOTA_NAMES.get(quota.name, (quota.name, ""))
    return f"{label} {quota.in_use}{unit} of {quota.limit}{unit}"


def quota_finding(
    name: str, quotas: list[Quota], near_ratio: float, headroom: list[Headroom]
) -> Finding:
    """The project's limits it is at or near, and what the zone's hosts have free."""
    limited = [q for q in quotas if q.limit >= 0]
    at_limit = [q for q in limited if q.in_use >= q.limit]
    near = [q for q in limited if q not in at_limit and q.in_use >= near_ratio * q.limit]
    if at_limit:
        parts = ["At its limit: " + ", ".join(_quota_text(q) for q in at_limit)]
    else:
        parts = ["No quota at its limit"]
    if near:
        parts.append(f"near it (at least {near_ratio:.0%}): " + ", ".join(map(_quota_text, near)))
    for zone in headroom:
        parts.append(
            f"{zone.zone} has {zone.vcpus_free} vCPUs and {zone.ram_free_mb} MB RAM free "
            f"on {zone.hosts_up} of {plural(zone.hosts, 'host')} up"
        )
    return Finding(
        CueStatus.OK,
        f"{name}'s project. " + "; ".join(parts),
        {
            "quotas": [
                {"name": q.name, "limit": q.limit, "in_use": q.in_use, "at_limit": q in at_limit}
                for q in quotas
            ],
            "headroom": [
                {
                    "zone": z.zone,
                    "hosts_up": z.hosts_up,
                    "hosts": z.hosts,
                    "vcpus_free": z.vcpus_free,
                    "ram_free_mb": z.ram_free_mb,
                }
                for z in headroom
            ],
        },
    )


def security_finding(changes: list[Change], burst: int, minutes: int) -> Finding:
    """The refused requests in the reporter's projects, by the address they came from, and the
    addresses that sent at least `burst` of them."""
    refused = [c for c in changes if c.failed()]
    if not refused:
        return Finding(
            CueStatus.EMPTY,
            f"No refused requests in the reporter's projects in the last {minutes} min",
            {"addresses": []},
        )
    by_address: dict[str, list[Change]] = {}
    for c in refused:
        by_address.setdefault(c.source_ip, []).append(c)
    ranked = sorted(by_address.items(), key=lambda item: (-len(item[1]), item[0]))
    rows = [
        {
            "address": address or None,
            "refused": len(found),
            "users": sorted({c.user_name for c in found}),
            "burst": len(found) >= burst,
        }
        for address, found in ranked
    ]
    parts = [
        f"{len(found)} from {address or 'an unknown address'} "
        f"by {', '.join(sorted({c.user_name for c in found}))}"
        + (" (a burst)" if len(found) >= burst else "")
        for address, found in ranked
    ]
    return Finding(
        CueStatus.OK,
        f"{plural(len(refused), 'refused request')} in the reporter's projects in the last "
        f"{minutes} min: " + "; ".join(parts),
        {"addresses": rows, "burst": burst},
    )


# ── a server's firewall and a network's ports ──


def _rule_text(rule: Rule) -> str:
    protocol = rule.protocol or "any protocol"
    if rule.port_min is None:
        ports = "all ports"
    elif rule.port_min == rule.port_max:
        ports = f"port {rule.port_min}"
    else:
        ports = f"ports {rule.port_min}-{rule.port_max}"
    return f"{protocol} {ports} from {rule.remote_ip_prefix or 'anywhere'}"


def firewall_finding(name: str, groups: list[SecurityGroup]) -> Finding:
    """What the server's security groups let in."""
    if not groups:
        return Finding(CueStatus.EMPTY, f"{name} has no security group", {"groups": []})
    ingress = [(g, r) for g in groups for r in g.rules if r.direction == "ingress"]
    allowed = (
        "lets in " + "; ".join(f"{_rule_text(r)} ({g.name})" for g, r in ingress)
        if ingress
        else "lets nothing in"
    )
    return Finding(
        CueStatus.OK,
        f"{name}'s {plural(len(groups), 'security group')} {allowed}",
        {
            "groups": [
                {
                    "name": g.name,
                    "ingress": [
                        {
                            "protocol": r.protocol,
                            "port_min": r.port_min,
                            "port_max": r.port_max,
                            "remote": r.remote_ip_prefix,
                        }
                        for r in g.rules
                        if r.direction == "ingress"
                    ],
                }
                for g in groups
            ]
        },
    )


def ports_finding(name: str, ports: list[Port]) -> Finding:
    """How many of the network's ports are in each state, and which are not active."""
    if not ports:
        return Finding(CueStatus.EMPTY, f"{name} has no ports", {"ports": []})
    counts: dict[str, int] = {}
    for p in ports:
        counts[p.status] = counts.get(p.status, 0) + 1
    states = ", ".join(f"{n} {status}" for status, n in sorted(counts.items()))
    inactive = [p for p in ports if p.status != "ACTIVE"]
    named = (
        "; not active: " + ", ".join(f"{p.status} {', '.join(p.ips) or p.id}" for p in inactive)
        if inactive
        else ""
    )
    return Finding(
        CueStatus.OK,
        f"{plural(len(ports), 'port')} on {name}: {states}{named}",
        {
            "counts": counts,
            "inactive": [{"id": p.id, "status": p.status, "ips": p.ips} for p in inactive],
        },
    )
