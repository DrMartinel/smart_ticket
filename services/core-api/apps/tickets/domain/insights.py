"""The figures of a staff view's tickets, and the findings they show."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from config.settings.base import ReportsThresholds


@dataclass(frozen=True)
class Share:
    """How many of some tickets have one value, and how many of those are late or due soon."""

    key: str
    name: str
    count: int
    late: int
    due_soon: int


@dataclass(frozen=True)
class FlowDay:
    """Tickets opened and finished on a day, and how many were open at its end."""

    day: date
    opened: int
    finished: int
    open_at_end: int


@dataclass(frozen=True)
class AgeRow:
    """Open tickets of one next step, counted by age bucket."""

    step: str
    counts: list[int]


class FindingCode(StrEnum):
    AT_RISK_UNOWNED = "at_risk_unowned"
    LATE = "late"
    BACKLOG_GROWING = "backlog_growing"
    BACKLOG_SHRINKING = "backlog_shrinking"
    LATE_TEAM = "late_team"
    LATE_TYPE = "late_type"
    OWNER_OVERLOADED = "owner_overloaded"
    AGING = "aging"


class FindingTone(StrEnum):
    DANGER = "danger"
    WARN = "warn"
    OK = "ok"


@dataclass(frozen=True)
class Finding:
    """One thing the figures show: `count` of `of`, about `key`, and the filters that list it."""

    code: FindingCode
    tone: FindingTone
    count: int
    of: int
    key: str = ""
    name: str = ""
    filters: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TicketSummary:
    """The figures of a staff view's tickets."""

    total: int
    due_soon: int
    late: int
    at_risk_unowned: int
    by_step: dict[str, int]
    by_status: list[Share]
    by_priority: list[Share]
    by_team: list[Share]
    by_owner: list[Share]
    by_category: list[Share]
    # The ages in days that separate the buckets of `ages`.
    age_bounds: list[int]
    ages: list[AgeRow]
    # Empty when the view or its filters say nothing about finished tickets.
    flow: list[FlowDay]
    findings: list[Finding] = field(default_factory=list)


def risk(figures: TicketSummary, th: ReportsThresholds) -> list[Finding]:
    found = []
    if figures.at_risk_unowned:
        found.append(
            Finding(
                FindingCode.AT_RISK_UNOWNED,
                FindingTone.DANGER,
                figures.at_risk_unowned,
                figures.due_soon,
                filters={"step": "take", "due_soon": "true"},
            )
        )
    if figures.late:
        found.append(
            Finding(
                FindingCode.LATE,
                FindingTone.DANGER,
                figures.late,
                figures.total,
                filters={"due_soon": "true"},
            )
        )
    return found


def backlog(figures: TicketSummary, th: ReportsThresholds) -> list[Finding]:
    opened = sum(d.opened for d in figures.flow)
    finished = sum(d.finished for d in figures.flow)
    if opened + finished < th.insight_min_tickets:
        return []
    if opened >= finished * th.insight_factor:
        return [Finding(FindingCode.BACKLOG_GROWING, FindingTone.WARN, opened, finished)]
    if finished >= opened * th.insight_factor:
        return [Finding(FindingCode.BACKLOG_SHRINKING, FindingTone.OK, finished, opened)]
    return []


def late_groups(figures: TicketSummary, th: ReportsThresholds) -> list[Finding]:
    found = []
    for code, rows, filter_key in (
        (FindingCode.LATE_TEAM, figures.by_team, "team"),
        (FindingCode.LATE_TYPE, figures.by_category, None),
    ):
        worst = max(
            (r for r in rows if r.key and r.late and r.count >= th.insight_min_tickets),
            key=lambda r: r.late / r.count,
            default=None,
        )
        if worst is None:
            continue
        rest = figures.total - worst.count
        rest_late = figures.late - worst.late
        if rest == 0 or worst.late / worst.count < th.insight_factor * rest_late / rest:
            continue
        found.append(
            Finding(
                code,
                FindingTone.WARN,
                worst.late,
                worst.count,
                worst.key,
                worst.name,
                {filter_key: worst.key} if filter_key else {},
            )
        )
    return found


def overload(figures: TicketSummary, th: ReportsThresholds) -> list[Finding]:
    owners = [r for r in figures.by_owner if r.key]
    if len(owners) < 2:
        return []
    top = max(owners, key=lambda r: r.count)
    others = sum(r.count for r in owners) - top.count
    usual = others / (len(owners) - 1)
    if top.count < th.insight_min_tickets or top.count < th.insight_factor * usual:
        return []
    return [
        Finding(
            FindingCode.OWNER_OVERLOADED,
            FindingTone.WARN,
            top.count,
            round(usual),
            top.key,
            top.name,
        )
    ]


def aging(figures: TicketSummary, th: ReportsThresholds) -> list[Finding]:
    old = sum(row.counts[-1] for row in figures.ages)
    if not old:
        return []
    stuck = max(figures.ages, key=lambda row: row.counts[-1])
    return [
        Finding(
            FindingCode.AGING,
            FindingTone.WARN,
            stuck.counts[-1],
            old,
            stuck.step,
            filters={"step": stuck.step},
        )
    ]


RULES = (risk, backlog, late_groups, overload, aging)


def findings_of(figures: TicketSummary, th: ReportsThresholds) -> list[Finding]:
    """What stands out in the figures, worst first."""
    order = list(FindingTone)
    return sorted(
        (f for rule in RULES for f in rule(figures, th)), key=lambda f: order.index(f.tone)
    )
