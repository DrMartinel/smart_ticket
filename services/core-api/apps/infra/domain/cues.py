"""The fixed cue templates per resource kind and the overview set (F17 §o.6): the structured
query each template sends, and the summary code writes from what it answers, in numbers and
names (BR-F17-16, BR-F17-17, BR-F17-19)."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from enum import StrEnum
from typing import Any

from apps.infra.domain.observations import Count, LogLine, Series
from apps.infra.domain.queries import LogCount, LogSearch, MetricQuery, Window
from apps.infra.domain.resources import Alert, Server
from apps.infra.domain.vocabulary import (
    CueStatus,
    HelpProblem,
    InfraError,
    InfraRefusal,
    ResourceKind,
)


class CueTemplate(StrEnum):
    SERVER_STATE = "server.state"
    SERVER_CPU = "server.cpu"
    SERVER_MEMORY = "server.memory"
    SERVER_ERROR_LOGS = "server.error_logs"
    SERVER_ALERTS = "server.alerts"
    VOLUME_READ_LATENCY = "volume.read_latency"
    VOLUME_WRITE_LATENCY = "volume.write_latency"
    VOLUME_IOPS_QUOTA = "volume.iops_quota"
    VOLUME_ALERTS = "volume.alerts"
    NETWORK_DROPPED = "network.dropped_packets"
    NETWORK_ALERTS = "network.alerts"
    OVERVIEW_ALERTS = "overview.alerts"
    OVERVIEW_NOT_RUNNING = "overview.servers_not_running"
    OVERVIEW_ERROR_LOGS = "overview.error_logs"
    OVERVIEW_IOPS_QUOTA = "overview.iops_quota"
    OVERVIEW_CPU = "overview.cpu"
    OVERVIEW_MEMORY = "overview.memory"
    OVERVIEW_DISK = "overview.disk"
    OVERVIEW_READ_LATENCY = "overview.read_latency"
    OVERVIEW_DROPPED = "overview.dropped_packets"
    CONTEXT_ACCOUNT = "context.account"
    CONTEXT_HEALTH = "context.health"
    CONTEXT_CHANGES = "context.changes"
    CONTEXT_REQUEST = "context.request"
    CONTEXT_HISTORY = "context.history"
    SERVER_PLACEMENT = "server.placement"
    SERVER_FAULT = "server.fault"
    SERVER_POWER = "server.power"
    SERVER_CONSOLE = "server.console"
    VOLUME_STATE = "volume.state"
    CONTEXT_ACCESS = "context.access"
    CONTEXT_QUOTA = "context.quota"
    CONTEXT_SECURITY = "context.security"
    SERVER_FIREWALL = "server.firewall"
    NETWORK_PORTS = "network.ports"


TEMPLATES: dict[ResourceKind, tuple[CueTemplate, ...]] = {
    ResourceKind.SERVER: (
        CueTemplate.SERVER_STATE,
        CueTemplate.SERVER_CPU,
        CueTemplate.SERVER_MEMORY,
        CueTemplate.SERVER_ERROR_LOGS,
        CueTemplate.SERVER_ALERTS,
    ),
    ResourceKind.VOLUME: (
        CueTemplate.VOLUME_READ_LATENCY,
        CueTemplate.VOLUME_WRITE_LATENCY,
        CueTemplate.VOLUME_IOPS_QUOTA,
        CueTemplate.VOLUME_ALERTS,
    ),
    ResourceKind.NETWORK: (CueTemplate.NETWORK_DROPPED, CueTemplate.NETWORK_ALERTS),
}

OVERVIEW = (
    CueTemplate.OVERVIEW_ALERTS,
    CueTemplate.OVERVIEW_NOT_RUNNING,
    CueTemplate.OVERVIEW_ERROR_LOGS,
    CueTemplate.OVERVIEW_IOPS_QUOTA,
    CueTemplate.OVERVIEW_CPU,
    CueTemplate.OVERVIEW_MEMORY,
    CueTemplate.OVERVIEW_DISK,
    CueTemplate.OVERVIEW_READ_LATENCY,
    CueTemplate.OVERVIEW_DROPPED,
)

# The statuses the cloud answers a request it refuses for who sent it, and one over a limit.
ACCESS_STATUSES = (401, 403)
OVER_LIMIT_STATUS = 413

# What a run reads about a resource beyond its kind's own templates.
ABOUT_RESOURCE: dict[ResourceKind, tuple[CueTemplate, ...]] = {
    ResourceKind.SERVER: (
        CueTemplate.SERVER_PLACEMENT,
        CueTemplate.SERVER_FAULT,
        CueTemplate.SERVER_POWER,
        CueTemplate.SERVER_CONSOLE,
    ),
    ResourceKind.VOLUME: (CueTemplate.VOLUME_STATE,),
    ResourceKind.NETWORK: (CueTemplate.NETWORK_PORTS,),
}

# The templates about one resource that its kind's metrics, logs and alerts don't cover.
RESOURCE_CONTEXT = frozenset(
    {
        *(t for templates in ABOUT_RESOURCE.values() for t in templates),
        CueTemplate.SERVER_FIREWALL,
        CueTemplate.CONTEXT_CHANGES,
        CueTemplate.CONTEXT_HISTORY,
        CueTemplate.CONTEXT_QUOTA,
    }
)

# The templates read once per run, about the ticket rather than one of its resources.
TICKET_WIDE = frozenset(
    {
        CueTemplate.CONTEXT_ACCOUNT,
        CueTemplate.CONTEXT_HEALTH,
        CueTemplate.CONTEXT_REQUEST,
        CueTemplate.CONTEXT_ACCESS,
        CueTemplate.CONTEXT_SECURITY,
    }
)


OVERVIEW_GROUP = "overview"


class CueNeeds(StrEnum):
    """What a template needs from its ticket before it can be read."""

    NOTHING = "nothing"
    RESOURCE = "resource"
    REQUEST = "request"


NEEDS: dict[CueTemplate, CueNeeds] = {
    **{
        t: CueNeeds.RESOURCE
        for t in CueTemplate
        if t.value.split(".")[0] in {k.value for k in ResourceKind}
    },
    **{t: CueNeeds.NOTHING for t in OVERVIEW},
    CueTemplate.CONTEXT_ACCOUNT: CueNeeds.NOTHING,
    CueTemplate.CONTEXT_HEALTH: CueNeeds.NOTHING,
    CueTemplate.CONTEXT_ACCESS: CueNeeds.NOTHING,
    CueTemplate.CONTEXT_SECURITY: CueNeeds.NOTHING,
    CueTemplate.CONTEXT_REQUEST: CueNeeds.REQUEST,
    CueTemplate.CONTEXT_CHANGES: CueNeeds.RESOURCE,
    CueTemplate.CONTEXT_HISTORY: CueNeeds.RESOURCE,
    CueTemplate.CONTEXT_QUOTA: CueNeeds.RESOURCE,
}

# What a category may carry on its own: the overview set as one entry, and the templates about
# the ticket that need neither a resource nor a request.
BASELINE_OFFERED: tuple[str, ...] = (
    OVERVIEW_GROUP,
    CueTemplate.CONTEXT_ACCOUNT.value,
    CueTemplate.CONTEXT_HEALTH.value,
    CueTemplate.CONTEXT_ACCESS.value,
    CueTemplate.CONTEXT_SECURITY.value,
)

BASELINE_LABELS: dict[str, str] = {
    OVERVIEW_GROUP: "Cloud overview: alerts, stopped servers, errors, IOPS, CPU, memory, disk",
    CueTemplate.CONTEXT_ACCOUNT.value: "The reporter's account",
    CueTemplate.CONTEXT_HEALTH.value: "Platform health and open incidents",
    CueTemplate.CONTEXT_ACCESS.value: "The reporter's current access",
    CueTemplate.CONTEXT_SECURITY.value: "Recent security events",
}

BASELINE_DESCRIPTIONS: dict[str, str] = {
    OVERVIEW_GROUP: (
        "Runs across the reporter's cloud projects when no specific resource is linked to the"
        " ticket."
    ),
    CueTemplate.CONTEXT_ACCOUNT.value: (
        "Reads the reporter's customer company, support tier, and cloud account status."
    ),
    CueTemplate.CONTEXT_HEALTH.value: (
        "Checks control-plane service health and currently open platform incidents."
    ),
    CueTemplate.CONTEXT_ACCESS.value: (
        "Inspects the reporter's cloud roles, API keys, and recent 401/403 refusals. Also runs"
        " automatically on access-denied tickets."
    ),
    CueTemplate.CONTEXT_SECURITY.value: (
        "Groups recent refused requests across the reporter's projects by source IP and flags"
        " bursts. Also runs automatically on security/access-denied tickets."
    ),
}

TEMPLATE_SUMMARIES: dict[CueTemplate, str] = {
    CueTemplate.OVERVIEW_ALERTS: "Firing alerts across the reporter's projects, ordered by start time.",
    CueTemplate.OVERVIEW_NOT_RUNNING: "Servers currently in ERROR or SHUTOFF state and when they changed.",
    CueTemplate.OVERVIEW_ERROR_LOGS: "Servers with the highest count of ERROR log lines in the window.",
    CueTemplate.OVERVIEW_IOPS_QUOTA: "Volumes closest to or at 100% of their IOPS quota.",
    CueTemplate.OVERVIEW_CPU: "Servers with the highest peak CPU utilization.",
    CueTemplate.OVERVIEW_MEMORY: "Servers with the highest peak memory utilization.",
    CueTemplate.OVERVIEW_DISK: "Servers with the fullest root disk.",
    CueTemplate.OVERVIEW_READ_LATENCY: "Volumes with the slowest read latency.",
    CueTemplate.OVERVIEW_DROPPED: "Servers with the highest rate of dropped receive packets.",
    CueTemplate.CONTEXT_ACCOUNT: (
        "Customer company name, support tier, and whether the cloud domain is active or suspended."
    ),
    CueTemplate.CONTEXT_HEALTH: (
        "Down control-plane services (binary and host) and any open platform incidents."
    ),
    CueTemplate.CONTEXT_ACCESS: (
        "Cloud username, project roles, expired API keys, and recent 401/403 requests by the"
        " reporter."
    ),
    CueTemplate.CONTEXT_SECURITY: (
        "Refused requests across the reporter's projects ranked by source IP, highlighting bursts."
    ),
}


def baseline_templates_of(key: str) -> tuple[CueTemplate, ...]:
    """The concrete cue templates included under a baseline offering key."""
    return OVERVIEW if key == OVERVIEW_GROUP else (CueTemplate(key),)


def templates_for(
    kind: ResourceKind | None,
    problem: HelpProblem | None,
    request_id: str | None,
    request_status: int | None,
    baseline: frozenset[str] | None = None,
) -> tuple[CueTemplate, ...]:
    """The templates a run reads: about a resource of `kind`, or the overview when there is
    none, then the ticket-wide ones, for the problem filed and the status the cloud answered the
    request the ticket names. A `baseline` (the templates its category carries) replaces the
    overview, account and health a run reads by default, and adds access and security; without
    one the run reads them all."""
    chosen: list[CueTemplate] = []
    if kind is None:
        if baseline is None or OVERVIEW_GROUP in baseline:
            chosen = list(OVERVIEW)
    else:
        chosen = [*TEMPLATES[kind], *ABOUT_RESOURCE[kind]]
        if kind is ResourceKind.SERVER and problem is HelpProblem.UNREACHABLE:
            chosen.append(CueTemplate.SERVER_FIREWALL)
        chosen += [CueTemplate.CONTEXT_CHANGES, CueTemplate.CONTEXT_HISTORY]
        if (
            problem in (HelpProblem.QUOTA, HelpProblem.WONT_START)
            or request_status == OVER_LIMIT_STATUS
        ):
            chosen.append(CueTemplate.CONTEXT_QUOTA)
    for template in (CueTemplate.CONTEXT_ACCOUNT, CueTemplate.CONTEXT_HEALTH):
        if baseline is None or template.value in baseline:
            chosen.append(template)
    if request_id:
        chosen.append(CueTemplate.CONTEXT_REQUEST)
    held = baseline or frozenset()
    if (
        problem is HelpProblem.ACCESS_DENIED
        or request_status in ACCESS_STATUSES
        or CueTemplate.CONTEXT_ACCESS.value in held
    ):
        chosen.append(CueTemplate.CONTEXT_ACCESS)
    if problem in (HelpProblem.SECURITY, HelpProblem.ACCESS_DENIED) or (
        CueTemplate.CONTEXT_SECURITY.value in held
    ):
        chosen.append(CueTemplate.CONTEXT_SECURITY)
    return tuple(chosen)


# Each template's source, as a summary names it, and what its cue is about.
SOURCES: dict[CueTemplate, tuple[str, str]] = {
    CueTemplate.SERVER_STATE: ("the cloud", "state"),
    CueTemplate.SERVER_CPU: ("Prometheus", "CPU"),
    CueTemplate.SERVER_MEMORY: ("Prometheus", "memory"),
    CueTemplate.SERVER_ERROR_LOGS: ("Elasticsearch", "log"),
    CueTemplate.SERVER_ALERTS: ("Alertmanager", "alert"),
    CueTemplate.VOLUME_READ_LATENCY: ("Prometheus", "read latency"),
    CueTemplate.VOLUME_WRITE_LATENCY: ("Prometheus", "write latency"),
    CueTemplate.VOLUME_IOPS_QUOTA: ("Prometheus", "IOPS"),
    CueTemplate.VOLUME_ALERTS: ("Alertmanager", "alert"),
    CueTemplate.NETWORK_DROPPED: ("Prometheus", "dropped packets"),
    CueTemplate.NETWORK_ALERTS: ("Alertmanager", "alert"),
    CueTemplate.OVERVIEW_ALERTS: ("Alertmanager", "alert"),
    CueTemplate.OVERVIEW_NOT_RUNNING: ("the cloud", "server state"),
    CueTemplate.OVERVIEW_ERROR_LOGS: ("Elasticsearch", "log"),
    CueTemplate.OVERVIEW_IOPS_QUOTA: ("Prometheus", "IOPS"),
    CueTemplate.OVERVIEW_CPU: ("Prometheus", "CPU"),
    CueTemplate.OVERVIEW_MEMORY: ("Prometheus", "memory"),
    CueTemplate.OVERVIEW_DISK: ("Prometheus", "disk"),
    CueTemplate.OVERVIEW_READ_LATENCY: ("Prometheus", "read latency"),
    CueTemplate.OVERVIEW_DROPPED: ("Prometheus", "dropped packets"),
    CueTemplate.CONTEXT_ACCOUNT: ("the cloud", "account"),
    CueTemplate.CONTEXT_HEALTH: ("the cloud", "service health"),
    CueTemplate.CONTEXT_CHANGES: ("the cloud's audit log", "change"),
    CueTemplate.CONTEXT_REQUEST: ("the cloud's audit log", "cloud request"),
    CueTemplate.CONTEXT_HISTORY: ("core-api", "ticket history"),
    CueTemplate.SERVER_PLACEMENT: ("the cloud", "placement"),
    CueTemplate.SERVER_FAULT: ("the cloud", "fault"),
    CueTemplate.SERVER_POWER: ("the cloud's audit log", "power change"),
    CueTemplate.SERVER_CONSOLE: ("the cloud", "console"),
    CueTemplate.VOLUME_STATE: ("the cloud", "volume state"),
    CueTemplate.CONTEXT_ACCESS: ("the cloud", "access"),
    CueTemplate.CONTEXT_QUOTA: ("the cloud", "quota"),
    CueTemplate.CONTEXT_SECURITY: ("the cloud's audit log", "refused request"),
    CueTemplate.SERVER_FIREWALL: ("the cloud", "security group"),
    CueTemplate.NETWORK_PORTS: ("the cloud", "port"),
}

_BACKENDS = {
    "prometheus": "Prometheus",
    "elasticsearch": "Elasticsearch",
    "alertmanager": "Alertmanager",
    "cloud": "the cloud",
}

# The label an alert names each kind of resource by.
ALERT_LABEL = {
    ResourceKind.SERVER: "server_id",
    ResourceKind.VOLUME: "volume_id",
    ResourceKind.NETWORK: "network_id",
}

# The log dataset and level the error-log cues read (OQ-F17-07).
LOG_DATASET = "instance"
ERROR_LEVEL = "ERROR"
NOT_RUNNING = ("ERROR", "SHUTOFF")


@dataclass(frozen=True)
class Finding:
    """What one cue says: its status, its summary and its masked evidence."""

    status: CueStatus
    summary: str
    evidence: dict[str, Any]


@dataclass(frozen=True)
class Clock:
    """Writes a summary's times in one time zone, with its offset."""

    zone: tzinfo

    def at(self, when: datetime) -> str:
        local = when.astimezone(self.zone)
        offset = local.strftime("%z")
        label = offset[:3] + (f":{offset[3:]}" if offset[3:] != "00" else "")
        return f"{local:%H:%M} ({label})"


@dataclass(frozen=True)
class Peak:
    value: float
    at: datetime
    latest: float


def instant(t: float) -> datetime:
    return datetime.fromtimestamp(t, UTC)


def merged(series: list[Series]) -> dict[float, float]:
    """The highest value of `series` at each time."""
    points: dict[float, float] = {}
    for s in series:
        for t, v in s.points:
            if v is not None:
                points[t] = max(points.get(t, v), v)
    return points


def peak_of(points: dict[float, float]) -> Peak | None:
    """The earliest highest point and the last point, None for no points."""
    if not points:
        return None
    at, value = max(points.items(), key=lambda p: (p[1], -p[0]))
    return Peak(value, instant(at), points[max(points)])


def percent(ratio: float) -> str:
    return f"{ratio * 100:.0f} %"


def millis(seconds: float) -> str:
    return f"{seconds * 1000:.0f} ms"


def per_second(rate: float) -> str:
    return f"{rate:.1f}/s"


def averaged(step: int) -> str:
    """How a rate cue's points were taken, for its summary: "averaged over 11-minute steps"."""
    for unit, size in (("hour", 3600), ("minute", 60)):
        if step >= 2 * size or step % size == 0:
            return f"averaged over {round(step / size)}-{unit} steps"
    return f"averaged over {step}-second steps"


def started(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def since(text: str, clock: Clock) -> str:
    at = started(text)
    return clock.at(at) if at else text


# ── metric usage ──


@dataclass(frozen=True)
class Usage:
    """A metric a cue shows the peak and latest of, for one resource: a gauge's highest value in
    each step, or a counter's rate averaged over each step."""

    label: str
    metric: str
    by: str
    show: Callable[[float], str]
    function: str | None = None
    aggregate: str | None = None

    def query(self, resource_id: str, window: Window, step: int) -> MetricQuery:
        return MetricQuery(
            metric=self.metric,
            window=window,
            step_seconds=step,
            filters={self.by: [resource_id]},
            function=self.function,
            function_seconds=step if self.function else None,
            aggregate=self.aggregate,
        )

    def finding(self, name: str, series: list[Series], clock: Clock, step: int) -> Finding:
        found = peak_of(merged(series))
        if found is None:
            return Finding(CueStatus.EMPTY, f"No {self.label.lower()} data for {name}", {})
        resolution = f", {averaged(step)}" if self.function == "rate" else ""
        return Finding(
            CueStatus.OK,
            f"{self.label} peaked at {self.show(found.value)} at {clock.at(found.at)}, "
            f"now {self.show(found.latest)}{resolution}",
            {"peak": found.value, "peak_at": found.at.isoformat(), "latest": found.latest},
        )


USAGE = {
    CueTemplate.SERVER_CPU: Usage(
        "CPU", "cloud_server_cpu_utilization_ratio", "server_id", percent, "max_over_time"
    ),
    CueTemplate.SERVER_MEMORY: Usage(
        "Memory", "cloud_server_memory_used_ratio", "server_id", percent, "max_over_time"
    ),
    CueTemplate.VOLUME_READ_LATENCY: Usage(
        "Read latency",
        "cloud_volume_read_latency_seconds",
        "volume_id",
        millis,
        "max_over_time",
    ),
    CueTemplate.VOLUME_WRITE_LATENCY: Usage(
        "Write latency",
        "cloud_volume_write_latency_seconds",
        "volume_id",
        millis,
        "max_over_time",
    ),
    CueTemplate.NETWORK_DROPPED: Usage(
        "Dropped packets",
        "cloud_port_rx_dropped_total",
        "network_id",
        per_second,
        function="rate",
        aggregate="sum",
    ),
}


def step_for(window: Window, step: int, points: int) -> int:
    """The step a metric cue reads `window` at: `step`, widened so a range query over the window
    answers at most `points` points a series."""
    return max(step, math.ceil(window.seconds() / (points - 1)))


@dataclass(frozen=True)
class Ranked:
    """An overview metric: one value a resource over the whole window, its peak for a gauge or
    its average rate for a counter, the highest listed first."""

    title: str
    usage: Usage
    kind: ResourceKind
    by: str
    name: str

    def query(self, window: Window) -> MetricQuery:
        seconds = window.seconds()
        return MetricQuery(
            self.usage.metric,
            window,
            seconds,
            function=self.usage.function,
            function_seconds=seconds,
        )

    def finding(self, series: list[Series], top: int) -> Finding:
        """The `top` resources whose value, the last point of each series, is highest; a
        resource with several series shows once, at its highest."""
        highest: dict[str, tuple[str, str, float]] = {}
        for s in series:
            found = peak_of(merged([s]))
            if found is None:
                continue
            name, resource_id = s.labels.get(self.name, ""), s.labels.get(self.by, "")
            key = resource_id or name
            if key not in highest or found.latest > highest[key][2]:
                highest[key] = (name, resource_id, found.latest)
        peaks = sorted(highest.values(), key=lambda p: (-p[2], p[0]))[:top]
        rows = f"{self.kind.value}s"
        if not peaks:
            label = self.usage.label.lower()
            return Finding(CueStatus.EMPTY, f"No {label} data in these projects", {rows: []})
        return Finding(
            CueStatus.OK,
            f"{self.title}: "
            + ", ".join(f"{name} {self.usage.show(value)}" for name, _, value in peaks),
            {
                rows: [
                    {**linkable(self.kind, resource_id, name), "peak": value}
                    for name, resource_id, value in peaks
                ]
            },
        )


RANKED = {
    CueTemplate.OVERVIEW_CPU: Ranked(
        "Highest CPU", USAGE[CueTemplate.SERVER_CPU], ResourceKind.SERVER, "server_id", "server"
    ),
    CueTemplate.OVERVIEW_MEMORY: Ranked(
        "Highest memory",
        USAGE[CueTemplate.SERVER_MEMORY],
        ResourceKind.SERVER,
        "server_id",
        "server",
    ),
    CueTemplate.OVERVIEW_DISK: Ranked(
        "Fullest root disk",
        Usage("Disk", "cloud_server_disk_used_ratio", "server_id", percent, "max_over_time"),
        ResourceKind.SERVER,
        "server_id",
        "server",
    ),
    CueTemplate.OVERVIEW_READ_LATENCY: Ranked(
        "Slowest reads",
        USAGE[CueTemplate.VOLUME_READ_LATENCY],
        ResourceKind.VOLUME,
        "volume_id",
        "volume",
    ),
    CueTemplate.OVERVIEW_DROPPED: Ranked(
        "Most dropped packets",
        Usage("Dropped packets", "cloud_port_rx_dropped_total", "server_id", per_second, "rate"),
        ResourceKind.SERVER,
        "server_id",
        "server",
    ),
}


# ── IOPS against quota ──


@dataclass(frozen=True)
class Ratios:
    """A volume's IOPS rate over its quota at each time."""

    volume_id: str
    name: str
    points: dict[float, float]


def iops_queries(
    window: Window, step: int, volume_id: str | None
) -> tuple[MetricQuery, MetricQuery]:
    """The IOPS rate and the IOPS quota of one volume, or of every volume in the scope."""
    filters = {"volume_id": [volume_id]} if volume_id else {}
    rate = MetricQuery(
        "cloud_volume_iops_total",
        window,
        step,
        filters,
        function="rate",
        function_seconds=step,
    )
    return rate, MetricQuery("cloud_volume_iops_quota", window, step, filters)


def iops_ratios(rates: list[Series], quotas: list[Series]) -> list[Ratios]:
    """Each volume's rate divided by its quota at the times both have a value."""
    quota_of = {s.labels.get("volume_id", ""): {t: v for t, v in s.points if v} for s in quotas}
    found = []
    for s in rates:
        volume_id = s.labels.get("volume_id", "")
        quota = quota_of.get(volume_id, {})
        points = {t: v / quota[t] for t, v in s.points if v is not None and t in quota}
        if points:
            found.append(Ratios(volume_id, s.labels.get("volume", volume_id), points))
    return found


def iops_finding(name: str, ratios: list[Ratios], clock: Clock, step: int) -> Finding:
    points: dict[float, float] = {}
    for r in ratios:
        for t, v in r.points.items():
            points[t] = max(points.get(t, v), v)
    found = peak_of(points)
    if found is None:
        return Finding(CueStatus.EMPTY, f"No IOPS or quota data for {name}", {})
    full = next((t for t in sorted(points) if round(points[t] * 100) >= 100), None)
    evidence = {
        "peak_ratio": found.value,
        "peak_at": found.at.isoformat(),
        "first_full_at": instant(full).isoformat() if full is not None else None,
        "latest_ratio": found.latest,
    }
    if full is not None:
        summary = (
            f"IOPS reached 100 % of quota at {clock.at(instant(full))}, now {percent(found.latest)}"
        )
    else:
        summary = (
            f"IOPS peaked at {percent(found.value)} of quota at {clock.at(found.at)}, "
            f"now {percent(found.latest)}"
        )
    return Finding(CueStatus.OK, f"{summary}, {averaged(step)}", evidence)


# ── logs ──


def error_lines(server_id: str, window: Window, size: int) -> LogSearch:
    """One server's error lines, newest first."""
    return LogSearch(
        window=window,
        dataset=LOG_DATASET,
        filters={"server_id": [server_id], "level": [ERROR_LEVEL]},
        size=size,
    )


def error_counts(window: Window, size: int) -> LogCount:
    """The servers with the most error lines in the scope, by ID."""
    return LogCount(
        window=window,
        dataset=LOG_DATASET,
        by="server_id",
        size=size,
        filters={"level": [ERROR_LEVEL]},
    )


def log_finding(name: str, total: int, lines: list[LogLine]) -> Finding:
    if total == 0:
        return Finding(CueStatus.EMPTY, f"No error lines in {name}'s logs", {"total": 0})
    return Finding(
        CueStatus.OK,
        f"{total} error line{'s' if total != 1 else ''} in {name}'s logs",
        {"total": total, "lines": [{"at": line.at, "message": line.message} for line in lines]},
    )


# ── alerts and state ──


def about(alerts: list[Alert], kind: ResourceKind, resource_id: str) -> list[Alert]:
    """The alerts whose labels name the resource."""
    return [a for a in alerts if a.labels.get(ALERT_LABEL[kind]) == resource_id]


def alert_row(alert: Alert) -> dict[str, Any]:
    return {
        "name": alert.name,
        "severity": alert.severity,
        "state": alert.state,
        "starts_at": alert.starts_at,
        "summary": alert.summary,
    }


def alerts_finding(name: str, alerts: list[Alert], clock: Clock) -> Finding:
    if not alerts:
        return Finding(CueStatus.EMPTY, f"No alerts firing on {name}", {"alerts": []})
    ordered = sorted(alerts, key=lambda a: a.starts_at)
    return Finding(
        CueStatus.OK,
        "; ".join(f"{a.name} firing since {since(a.starts_at, clock)}" for a in ordered),
        {"alerts": [alert_row(a) for a in ordered]},
    )


def state_finding(server: Server, now: datetime) -> Finding:
    state = server.status + (f" ({server.task_state})" if server.task_state else "")
    changed = started(server.updated)
    if changed is None:
        summary = state
    else:
        minutes = max(0, int((now - changed).total_seconds() // 60))
        summary = f"{state}, last changed {minutes} min ago"
    return Finding(
        CueStatus.OK,
        summary,
        {"status": server.status, "task_state": server.task_state, "updated": server.updated},
    )


# ── the overview ──


def linkable(kind: ResourceKind, resource_id: str | None, name: str) -> dict[str, Any]:
    """An overview row's resource, which a person may link when its ID is known."""
    return {"kind": kind.value, "resource_id": resource_id, "resource": name}


def alert_subject(alert: Alert) -> dict[str, Any]:
    """The volume, server or network an alert's labels name, in that order."""
    for kind in (ResourceKind.VOLUME, ResourceKind.SERVER, ResourceKind.NETWORK):
        resource_id = alert.labels.get(ALERT_LABEL[kind])
        if resource_id:
            return linkable(kind, resource_id, alert.labels.get(kind.value, resource_id))
    return {"resource": "its project"}


def overview_alerts(alerts: list[Alert], top: int, clock: Clock) -> Finding:
    if not alerts:
        return Finding(CueStatus.EMPTY, "No alerts firing in these projects", {"alerts": []})
    rows = [
        {**alert_row(a), **alert_subject(a)}
        for a in sorted(alerts, key=lambda a: a.starts_at)[:top]
    ]
    count = f"{len(alerts)} alert{'s' if len(alerts) != 1 else ''} firing: "
    return Finding(
        CueStatus.OK,
        count
        + "; ".join(
            f"{r['name']} firing on {r['resource']} since {since(r['starts_at'], clock)}"
            for r in rows
        ),
        {"alerts": rows},
    )


def not_running(servers: list[Server], top: int, clock: Clock) -> Finding:
    stopped = sorted(
        (s for s in servers if s.status in NOT_RUNNING), key=lambda s: (s.updated, s.name)
    )[:top]
    if not stopped:
        return Finding(CueStatus.EMPTY, "No server in ERROR or SHUTOFF", {"servers": []})
    return Finding(
        CueStatus.OK,
        "; ".join(f"{s.name} {s.status} since {since(s.updated, clock)}" for s in stopped),
        {
            "servers": [
                {
                    **linkable(ResourceKind.SERVER, s.id, s.name),
                    "status": s.status,
                    "since": s.updated,
                }
                for s in stopped
            ]
        },
    )


def most_errors(counts: list[Count], names: dict[str, str]) -> Finding:
    """The servers with the most error lines, counted by ID and named from `names`."""
    if not counts:
        return Finding(CueStatus.EMPTY, "No error lines in these projects", {"servers": []})
    rows = [(c.value, names.get(c.value, c.value), c.lines) for c in counts]
    return Finding(
        CueStatus.OK,
        "Most error lines: " + ", ".join(f"{name} {lines}" for _, name, lines in rows),
        {
            "servers": [
                {**linkable(ResourceKind.SERVER, server_id, name), "lines": lines}
                for server_id, name, lines in rows
            ]
        },
    )


def nearest_quota(ratios: list[Ratios], top: int, step: int) -> Finding:
    peaks = sorted(((r, max(r.points.values())) for r in ratios), key=lambda p: (-p[1], p[0].name))[
        :top
    ]
    if not peaks:
        return Finding(CueStatus.EMPTY, "No IOPS or quota data in these projects", {"volumes": []})
    return Finding(
        CueStatus.OK,
        f"Nearest their IOPS quota, {averaged(step)}: "
        + ", ".join(f"{r.name} {percent(p)}" for r, p in peaks),
        {
            "volumes": [
                {**linkable(ResourceKind.VOLUME, r.volume_id, r.name), "peak_ratio": p}
                for r, p in peaks
            ]
        },
    )


# ── a cue whose read failed or was cut ──


def cut_short(template: CueTemplate, finding: Finding) -> Finding:
    """The cue an answer cut to the result cap leaves: never `ok` or `empty`. A log cue keeps its
    count and says some lines are not shown; any other says its summary covers only part of the
    answer, or none of it."""
    source, noun = SOURCES[template]
    note = f"the {source} {noun} answer was over the result cap"
    if template is CueTemplate.SERVER_ERROR_LOGS:
        summary = (
            f"{finding.summary}; lines over the result cap are not shown: open the query for them"
        )
    elif finding.status is CueStatus.EMPTY:
        summary = f"No summary: {note}; open the query for it"
    else:
        summary = (
            f"{finding.summary}, from part of the answer: {note}; open the query for all of it"
        )
    return Finding(CueStatus.CUT, summary, {**finding.evidence, "cut": True})


def failed(template: CueTemplate, error: InfraError) -> Finding:
    """The cue a refused, missing or unreachable read leaves, naming its source and reason."""
    source, noun = SOURCES[template]
    details = error.details if isinstance(error.details, dict) else {}
    if error.code is InfraRefusal.QUERY_REFUSED:
        check = str(details.get("reason", ""))
        return Finding(
            CueStatus.REFUSED,
            f"{source[0].upper()}{source[1:]} {noun} query refused ({check}): {error.message}",
            {"check": check},
        )
    if error.code is InfraRefusal.NOT_FOUND:
        return Finding(
            CueStatus.EMPTY, f"{source[0].upper()}{source[1:]} has no such resource now", {}
        )
    backend = _BACKENDS.get(str(details.get("backend", "")), source)
    return Finding(
        CueStatus.UNAVAILABLE,
        f"{backend[0].upper()}{backend[1:]} was unreachable; no {noun} cue",
        {"backend": backend},
    )
