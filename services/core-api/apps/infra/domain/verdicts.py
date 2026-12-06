"""What a cue's stored evidence says is wrong, and how a repeated cue compares with the one it
repeats (ADR-0075)."""

from __future__ import annotations

from typing import Any

from apps.infra.domain.vocabulary import Concern, CueChange, CueStatus

_UNREAD = (CueStatus.UNAVAILABLE.value, CueStatus.REFUSED.value, CueStatus.CUT.value)
_ALERTS = ("server.alerts", "volume.alerts", "network.alerts", "overview.alerts")


def unread(status: str) -> bool:
    """Whether a cue could not be read in full."""
    return status in _UNREAD


def _rows(evidence: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = evidence.get(key)
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def _listed(evidence: dict[str, Any], key: str) -> bool:
    value = evidence.get(key)
    return isinstance(value, list) and len(value) > 0


def concern(template: str, status: str, evidence: dict[str, Any]) -> Concern | None:
    """How badly the cloud reports `template`'s subject as wrong, or None; a cue that could not
    be read in full is a warning."""
    if unread(status):
        return Concern.WARN
    if status != CueStatus.OK.value:
        return None
    ev = evidence
    if template in _ALERTS:
        alerts = _rows(ev, "alerts")
        if not alerts:
            return None
        return (
            Concern.DANGER if any(a.get("severity") == "critical" for a in alerts) else Concern.WARN
        )
    if template == "overview.servers_not_running":
        return Concern.DANGER if _rows(ev, "servers") else None
    if template == "server.state":
        status_text = ev.get("status")
        return (
            Concern.DANGER
            if isinstance(status_text, str) and status_text not in ("", "ACTIVE")
            else None
        )
    if template == "server.fault":
        return Concern.DANGER
    if template == "server.placement":
        return Concern.DANGER if ev.get("host_up") is False else None
    if template == "server.error_logs":
        total = ev.get("total")
        return Concern.WARN if isinstance(total, (int, float)) and total > 0 else None
    if template == "overview.error_logs":
        return Concern.WARN if _rows(ev, "servers") else None
    if template == "volume.iops_quota":
        return Concern.WARN if ev.get("first_full_at") else None
    if template == "volume.state":
        return Concern.DANGER if _listed(ev, "down") else None
    if template == "network.ports":
        return Concern.WARN if _listed(ev, "inactive") else None
    if template == "context.health":
        return Concern.DANGER if _listed(ev, "down") or _listed(ev, "incidents") else None
    if template == "context.changes":
        return (
            Concern.WARN
            if any(c.get("outcome") == "failure" for c in _rows(ev, "changes"))
            else None
        )
    if template == "context.request":
        change = ev.get("change")
        return (
            Concern.WARN
            if isinstance(change, dict) and change.get("outcome") == "failure"
            else None
        )
    if template == "context.quota":
        return Concern.WARN if any(q.get("at_limit") is True for q in _rows(ev, "quotas")) else None
    if template == "context.access":
        expired = any(k.get("expired") is True for k in _rows(ev, "keys"))
        return Concern.WARN if expired or _rows(ev, "refused") else None
    if template == "context.security":
        return (
            Concern.DANGER if any(a.get("burst") is True for a in _rows(ev, "addresses")) else None
        )
    if template == "context.account":
        return Concern.DANGER if ev.get("enabled") is False else None
    return None


def compare(
    before: tuple[str, str, dict[str, Any]], after: tuple[str, str, dict[str, Any]]
) -> CueChange | None:
    """How the cue `after` stands against the one it repeats, each a (template, status,
    evidence); None when neither names a concern. A cue that could not be read now is unknown,
    never cleared."""
    if unread(after[1]):
        return CueChange.UNKNOWN
    then = None if unread(before[1]) else concern(*before)
    now = concern(*after)
    if now is None:
        return CueChange.CLEARED if then is not None else None
    if then is None:
        return CueChange.NEW
    return CueChange.WORSE if now is Concern.DANGER and then is Concern.WARN else CueChange.STILL
