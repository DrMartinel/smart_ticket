"""Response shapes of the team, assignment and availability endpoints (F2)."""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Iterable
from typing import TYPE_CHECKING, cast

from ninja import Schema

from apps.teams.models import Leave, Reassignment, Team, TeamMembership
from apps.teams.domain.workload import TeamFindingCode
from apps.tickets.domain.insights import FindingTone
from apps.tickets.models import Ticket
from apps.tickets.response_schema import FlowDayOut

if TYPE_CHECKING:
    from apps.teams.models import LoadedMembership


class TeamOut(Schema):
    slug: str
    name: str
    categories: list[str]
    strategy: str
    max_open_per_member: int | None
    is_fallback: bool
    is_active: bool
    members_count: int
    # How many members are active, available and not on leave today.
    on_duty_count: int = 0
    leads: list[str]

    @staticmethod
    def resolve_categories(team: Team) -> list[str]:
        return sorted(c.category for c in team.categories.all())

    @staticmethod
    def resolve_members_count(team: Team) -> int:
        return len(team.memberships.all())

    @staticmethod
    def resolve_on_duty_count(team: Team) -> int:
        members = cast("Iterable[LoadedMembership]", team.memberships.all())
        return sum(m.is_available and m.user.is_active and not m.on_leave for m in members)

    @staticmethod
    def resolve_leads(team: Team) -> list[str]:
        return sorted(m.user.username for m in team.memberships.all() if m.role == "lead")


class MemberOut(Schema):
    username: str
    role: str
    is_available: bool

    @staticmethod
    def resolve_username(member: TeamMembership) -> str:
        return member.user.username


class TeamDetailOut(TeamOut):
    members: list[MemberOut]

    @staticmethod
    def resolve_members(team: Team) -> list[TeamMembership]:
        return sorted(team.memberships.all(), key=lambda m: (m.role != "lead", m.user.username))


class TeamLoadOut(Schema):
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
    per_person: float | None


class WorkloadRowOut(Schema):
    user: str
    role: str
    available: bool
    on_leave: bool
    open: int
    here: int
    elsewhere: int
    late: int
    due_soon: int
    cap: int | None
    oldest_due: datetime.datetime | None
    last_assigned_at: datetime.datetime | None
    next_pick: bool
    flagged: bool


class TeamFindingOut(Schema):
    code: TeamFindingCode
    tone: FindingTone
    count: int
    of: int
    user: str


class TeamWorkloadOut(Schema):
    load: TeamLoadOut
    flow: list[FlowDayOut]
    findings: list[TeamFindingOut]
    average: float
    members: list[WorkloadRowOut]


class ReassignmentOut(Schema):
    reason_code: str
    note_masked: str
    actor: str
    created_at: datetime.datetime

    @staticmethod
    def resolve_actor(row: Reassignment) -> str:
        return row.actor.username


class AssignedTicketOut(Schema):
    public_id: str
    team: str | None
    assigned_to: str | None
    category: str | None
    version: int
    last_reassignment: ReassignmentOut | None

    @staticmethod
    def resolve_team(ticket: Ticket) -> str | None:
        return ticket.team.slug if ticket.team else None

    @staticmethod
    def resolve_assigned_to(ticket: Ticket) -> str | None:
        return ticket.assigned_to.username if ticket.assigned_to else None

    @staticmethod
    def resolve_last_reassignment(ticket: Ticket) -> Reassignment | None:
        return ticket.reassignments.select_related("actor").first()


class ReassignTeamOut(Schema):
    slug: str
    name: str
    # The categories to choose from when the ticket can't keep its own.
    categories: list[str]
    members: list[str]


class ReassignOptionsOut(Schema):
    note_min_chars: int
    teams: list[ReassignTeamOut]
    may_take_over: bool = False


class MembershipOut(Schema):
    team: str
    team_name: str
    role: str
    is_available: bool

    @staticmethod
    def resolve_team(member: TeamMembership) -> str:
        return member.team.slug

    @staticmethod
    def resolve_team_name(member: TeamMembership) -> str:
        return member.team.name


class LeaveOut(Schema):
    id: uuid.UUID
    user: str
    starts_on: datetime.date
    ends_on: datetime.date
    note: str

    @staticmethod
    def resolve_user(leave: Leave) -> str:
        return leave.user.username


class MyAvailabilityOut(Schema):
    memberships: list[MembershipOut]
    leaves: list[LeaveOut]
