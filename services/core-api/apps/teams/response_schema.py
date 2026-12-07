"""Response shapes of the team, assignment and availability endpoints (F2)."""

from __future__ import annotations

import datetime
import uuid
from typing import TYPE_CHECKING, cast

from ninja import Schema

from apps.accounts.models import Department, User
from apps.teams.models import Leave, Reassignment
from apps.teams.domain.workload import TeamFindingCode
from apps.tickets.domain.insights import FindingTone
from apps.tickets.models import Ticket
from apps.tickets.response_schema import FlowDayOut

if TYPE_CHECKING:
    from apps.accounts.models import LoadedUser


def staff_of(team: Department) -> list[LoadedUser]:
    """The department's members, as `_teams()` prefetched them."""
    return cast("list[LoadedUser]", getattr(team, "staff"))


def role_in(team: Department, user: User) -> str:
    return "lead" if team.is_lead(user) else "member"


class TeamOut(Schema):
    slug: str
    # The department's code.
    code: str = ""
    parent: str | None = None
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
    def resolve_categories(team: Department) -> list[str]:
        return sorted(c.category for c in team.categories.all())

    @staticmethod
    def resolve_members_count(team: Department) -> int:
        return len(staff_of(team))

    @staticmethod
    def resolve_on_duty_count(team: Department) -> int:
        return sum(m.is_available and not m.on_leave for m in staff_of(team))

    @staticmethod
    def resolve_leads(team: Department) -> list[str]:
        return [team.head.username] if team.head and team.is_lead(team.head) else []

    @staticmethod
    def resolve_parent(team: Department) -> str | None:
        return team.parent.code if team.parent else None

    @staticmethod
    def resolve_is_active(team: Department) -> bool:
        return team.archived_at is None


class MemberOut(Schema):
    username: str
    role: str
    is_available: bool


class TeamDetailOut(TeamOut):
    members: list[MemberOut]

    @staticmethod
    def resolve_members(team: Department) -> list[MemberOut]:
        members = [
            MemberOut(username=m.username, role=role_in(team, m), is_available=m.is_available)
            for m in staff_of(team)
        ]
        return sorted(members, key=lambda m: (m.role != "lead", m.username))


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


class DepartmentFindingOut(TeamFindingOut):
    team: str
    team_name: str


class TeamsOverviewOut(Schema):
    teams: list[TeamLoadOut]
    flow: list[FlowDayOut]
    findings: list[DepartmentFindingOut]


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
    tags: list[str] = []
    primary_tag: str | None = None
    version: int
    last_reassignment: ReassignmentOut | None

    @staticmethod
    def resolve_tags(ticket: Ticket) -> list[str]:
        return ticket.tag_slugs

    @staticmethod
    def resolve_primary_tag(ticket: Ticket) -> str | None:
        return ticket.primary_tag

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
    code: str = ""
    parent: str | None = None


class ReassignOptionsOut(Schema):
    note_min_chars: int
    teams: list[ReassignTeamOut]
    may_take_over: bool = False


class MembershipOut(Schema):
    team: str
    team_name: str
    role: str
    is_available: bool

    @classmethod
    def of(cls, user: User) -> list[MembershipOut]:
        """The user's department when they take its tickets, else nothing."""
        team = user.department
        if team is None or not team.has_member(user):
            return []
        return [
            cls(
                team=team.slug,
                team_name=team.name,
                role=role_in(team, user),
                is_available=user.is_available,
            )
        ]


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
