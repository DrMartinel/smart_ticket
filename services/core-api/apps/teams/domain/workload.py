"""What a team's figures show about how it copes."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from apps.tickets.domain.insights import FindingTone, FlowDay

if TYPE_CHECKING:
    from config.settings.base import ReportsThresholds


@dataclass(frozen=True)
class TeamLoad:
    """One team's open tickets, its people, and what came and went in the window."""

    slug: str
    name: str
    open: int
    late: int
    due_soon: int
    unowned: int
    members: int
    available: int
    opened: int
    finished: int

    @property
    def per_person(self) -> float | None:
        """Open tickets for each available person; None when nobody is available."""
        return self.open / self.available if self.available else None

    def strain(self) -> tuple[bool, float, int]:
        """How hard pressed the team is, to order teams by: work with nobody available first."""
        stranded = self.open > 0 and self.available == 0
        return stranded, self.per_person or 0, self.late


@dataclass(frozen=True)
class MemberLoad:
    """One member's load (UC-F2-04); `open` is in every team, `late` and `due_soon` in this one's,
    and `flagged` marks open work held by someone away (BR-F2-07)."""

    user: str
    role: str
    available: bool
    on_leave: bool
    open: int
    elsewhere: int
    late: int
    due_soon: int
    cap: int | None
    oldest_due: datetime | None
    last_assigned_at: datetime | None
    next_pick: bool
    flagged: bool

    @property
    def here(self) -> int:
        return self.open - self.elsewhere


class TeamFindingCode(StrEnum):
    NOBODY_AVAILABLE = "nobody_available"
    LATE = "late"
    UNOWNED = "unowned"
    AWAY_HOLDING = "away_holding"
    SHORT_STAFFED = "short_staffed"
    BACKLOG_GROWING = "backlog_growing"
    BACKLOG_SHRINKING = "backlog_shrinking"
    OVERLOADED = "overloaded"


@dataclass(frozen=True)
class TeamFinding:
    """One thing a team's figures show: `count` of `of`, about `user` when it names one."""

    code: TeamFindingCode
    tone: FindingTone
    count: int
    of: int
    user: str = ""


@dataclass(frozen=True)
class TeamWorkload:
    """A team's figures, its flow, what stands out, and the members the reader may see."""

    load: TeamLoad
    flow: list[FlowDay]
    findings: list[TeamFinding]
    # This team's open tickets per member who is around.
    average: float
    members: list[MemberLoad]


@dataclass(frozen=True)
class DepartmentFinding:
    """One thing a team's figures show, named by the team it is about."""

    team: str
    team_name: str
    code: TeamFindingCode
    tone: FindingTone
    count: int
    of: int
    user: str = ""


@dataclass(frozen=True)
class TeamsOverview:
    """Every team the reader may see: their figures, their joint flow, and what stands out in each."""

    teams: list[TeamLoad]
    flow: list[FlowDay]
    findings: list[DepartmentFinding]


def average_of(members: Iterable[MemberLoad]) -> float:
    """This team's open tickets per member who is around."""
    held = [m.here for m in members if m.available and not m.on_leave]
    return sum(held) / len(held) if held else 0


def findings_of(
    load: TeamLoad, members: Sequence[MemberLoad], th: ReportsThresholds
) -> list[TeamFinding]:
    """What stands out, worst first; `members` is everyone in the team."""
    code, tone = TeamFindingCode, FindingTone
    found: list[TeamFinding] = []
    if load.open and not load.available:
        found.append(TeamFinding(code.NOBODY_AVAILABLE, tone.DANGER, load.open, load.members))
    if load.late:
        found.append(TeamFinding(code.LATE, tone.DANGER, load.late, load.open))
    if load.unowned:
        found.append(TeamFinding(code.UNOWNED, tone.DANGER, load.unowned, load.open))
    away = [m for m in members if m.flagged and m.here]
    if away:
        found.append(
            TeamFinding(code.AWAY_HOLDING, tone.WARN, sum(m.here for m in away), len(away))
        )
    if load.open and load.available and load.members >= load.available * th.insight_factor:
        found.append(TeamFinding(code.SHORT_STAFFED, tone.WARN, load.available, load.members))
    around = [m for m in members if m.available and not m.on_leave]
    if len(around) > 1:
        top = max(around, key=lambda m: m.here)
        usual = average_of(m for m in around if m is not top)
        if top.here >= th.insight_min_tickets and top.here >= usual * th.insight_factor:
            found.append(TeamFinding(code.OVERLOADED, tone.WARN, top.here, round(usual), top.user))
    if load.opened + load.finished >= th.insight_min_tickets:
        if load.opened >= load.finished * th.insight_factor:
            found.append(TeamFinding(code.BACKLOG_GROWING, tone.WARN, load.opened, load.finished))
        elif load.finished >= load.opened * th.insight_factor:
            found.append(TeamFinding(code.BACKLOG_SHRINKING, tone.OK, load.finished, load.opened))
    order = list(FindingTone)
    return sorted(found, key=lambda f: order.index(f.tone))
