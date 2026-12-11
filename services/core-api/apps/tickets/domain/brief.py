"""A ticket's record as the catch-up brief reads it, and the lines of a brief that are kept (F21,
ADR-0077)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from apps.tickets.domain.masking import regex_scan
from infrastructure.dtos import BriefItem, BriefLine, BriefResponse

EntryKind = Literal["ticket", "comment", "event"]
SECTIONS = ("happened", "tried", "waiting")
REQUESTER = "the requester"
_PREFIX: dict[EntryKind, str] = {"ticket": "t", "comment": "c", "event": "e"}
_CODE = re.compile(r"^[\w .:/@+()-]{1,80}$")


@dataclass(frozen=True)
class Entry:
    """One piece of a ticket's record: the ticket, a visible comment or an allowlisted event."""

    kind: EntryKind
    id: str
    at: datetime
    author: str
    text: str

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


@dataclass(frozen=True)
class BriefInput:
    """The items sent to ai-engine, each ref's entry, and the newest entry of the record."""

    items: list[BriefItem]
    entries: dict[str, Entry]
    through_ref: str
    truncated: bool

    @classmethod
    def of(
        cls, record: Sequence[Entry], *, max_items: int, head_items: int, max_chars: int
    ) -> BriefInput:
        """The record oldest first; past `max_items`, the first `head_items` and the newest rest,
        each text cut to `max_chars`."""
        ordered = sorted(record, key=lambda e: (e.kind != "ticket", e.at))
        truncated = len(ordered) > max_items
        chosen = (
            [*ordered[:head_items], *ordered[len(ordered) - (max_items - head_items) :]]
            if truncated
            else ordered
        )
        counts: dict[EntryKind, int] = {"ticket": 0, "comment": 0, "event": 0}
        items: list[BriefItem] = []
        entries: dict[str, Entry] = {}
        for entry in chosen:
            counts[entry.kind] += 1
            ref = f"{_PREFIX[entry.kind]}{counts[entry.kind]}"
            entries[ref] = entry
            items.append(
                BriefItem(
                    ref=ref,
                    kind=entry.kind,
                    at=entry.at.strftime("%Y-%m-%d %H:%M"),
                    author=entry.author,
                    text=entry.text[:max_chars],
                )
            )
        return cls(
            items=items,
            entries=entries,
            through_ref=max(record, key=lambda e: e.at).key if record else "",
            truncated=truncated,
        )

    def cited(self, line: BriefLine, withheld: set[str], max_chars: int) -> dict[str, Any] | None:
        """The line as stored when it cites refs, every one sent and not withheld, fits
        `max_chars` and the regex tier finds nothing in it; else None."""
        text = line.text.strip()
        refs = list(dict.fromkeys(line.refs))
        if not text or len(text) > max_chars or not refs:
            return None
        if any(ref not in self.entries or ref in withheld for ref in refs):
            return None
        if regex_scan(text):
            return None
        return {
            "text": text,
            "refs": [{"kind": self.entries[r].kind, "id": self.entries[r].id} for r in refs],
        }


@dataclass(frozen=True)
class KeptBrief:
    """The lines of each section that passed, with refs as stored, and how many were dropped."""

    sections: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    dropped: int = 0

    def is_empty(self) -> bool:
        return not any(self.sections.values())


def keep_lines(
    response: BriefResponse, sent: BriefInput, *, max_lines: int, max_chars: int
) -> KeptBrief:
    """Each section's lines whose every ref was sent and not withheld, that fit `max_chars` and
    in which the regex tier finds nothing, at most `max_lines` a section."""
    withheld = set(response.withheld_refs)
    sections: dict[str, list[dict[str, Any]]] = {}
    dropped = 0
    for name in SECTIONS:
        kept: list[dict[str, Any]] = []
        for line in getattr(response, name):
            stored = sent.cited(line, withheld, max_chars)
            if stored is None or len(kept) >= max_lines:
                dropped += 1
                continue
            kept.append(stored)
        sections[name] = kept
    return KeptBrief(sections=sections, dropped=dropped)


def event_text(name: str, data: Mapping[str, Any], who: Callable[[str], str]) -> str | None:
    """The event as one plain line from its fixed fields, or None when it is not allowlisted;
    `who` names a username as the brief shows it."""
    describe = _EVENTS.get(name)
    if describe is None:
        return None
    return describe(_Fields(data, who))


class _Fields:
    """An event's data, read only through values shaped like codes or names."""

    def __init__(self, data: Mapping[str, Any], who: Callable[[str], str]) -> None:
        self.data = data
        self.who = who

    def code(self, key: str) -> str | None:
        value = self.data.get(key)
        if isinstance(value, bool) or value is None:
            return None
        text = str(value)
        return text if _CODE.match(text) else None

    def person(self, key: str) -> str | None:
        name = self.code(key)
        return None if name is None or name == "system" else self.who(name)

    def by(self) -> str:
        person = self.person("by")
        return f" by {person}" if person else ""


def _assigned(f: _Fields) -> str:
    return f"Assigned to {f.person('assignee') or 'nobody'} in team {f.code('team') or '?'}{f.by()}"


def _reassigned(f: _Fields) -> str:
    reason = f.code("reason")
    return (
        f"Reassigned from {f.person('previous_assignee') or 'nobody'} to "
        f"{f.person('assignee') or 'nobody'} in team {f.code('team') or '?'}{f.by()}"
        + (f" (reason: {reason})" if reason else "")
    )


def _fields_changed(f: _Fields) -> str:
    names = f.data.get("fields")
    shown = (
        [n for n in names if isinstance(n, str) and _CODE.match(n)]
        if isinstance(names, list)
        else []
    )
    return f"Fields changed: {', '.join(shown) or '?'}{f.by()}"


_EVENTS: dict[str, Callable[[_Fields], str]] = {
    "ticket.handed_off": lambda f: f"Handed off to staff ({f.code('status') or '?'})",
    "ticket.assigned": _assigned,
    "ticket.reassigned": _reassigned,
    "ticket.unassigned": lambda f: (
        f"Unassigned from {f.person('previous_assignee') or 'nobody'}{f.by()}"
    ),
    "ticket.moved": lambda f: (
        f"Status moved from {f.code('from') or '?'} to {f.code('to') or '?'}{f.by()}"
    ),
    "ticket.workflow_changed": lambda f: (
        f"Workflow changed from {f.code('from') or '?'} to {f.code('to') or '?'}"
    ),
    "ticket.priority_changed": lambda f: (
        f"Priority changed from {f.code('from') or '?'} to {f.code('to') or '?'}{f.by()}"
    ),
    "ticket.field_changed": _fields_changed,
    "ticket.escalated": lambda f: f"Escalated{f.by()}",
    "ticket.resolved": lambda f: f"Resolved (resolution {f.code('resolution_seq') or '1'})",
    "ticket.reopened": lambda f: f"Reopened{f.by()}",
    "ticket.rated_low": lambda f: "The requester rated the resolution low",
    "ticket.idle": lambda f: (
        f"Idle in {f.code('status') or '?'} for {f.code('business_minutes') or '?'} business minutes"
    ),
    "sla.warning": lambda f: (
        f"SLA {f.code('kind') or ''} target close, due {f.code('due_at') or '?'}"
    ),
    "sla.breached": lambda f: (
        f"SLA {f.code('kind') or ''} target breached, due {f.code('due_at') or '?'}"
    ),
    "runbook.started": lambda f: f"Runbook {f.code('runbook') or '?'} started",
    "runbook.finished": lambda f: f"Runbook finished: {f.code('state') or '?'}",
    "incident.ticket_linked": lambda f: f"Linked to incident {f.code('incident') or '?'}",
    "incident.resolved": lambda f: f"Incident {f.code('incident') or '?'} resolved",
    "security.ticket_released": lambda f: "Released by security",
    "infra.change_on_your_resource": lambda f: (
        f"Cloud change {f.code('kind') or '?'} on {f.code('target') or 'a resource'}"
    ),
}

ALLOWED_EVENTS = frozenset(_EVENTS)
