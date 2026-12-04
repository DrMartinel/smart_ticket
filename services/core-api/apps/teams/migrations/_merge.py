"""Plans the merge of teams into departments (ADR-0067), for migration teams.0007 and
`manage.py plan_department_merge`."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TeamRow:
    id: uuid.UUID
    slug: str
    name: str
    strategy: str
    max_open_per_member: int | None
    calendar_id: uuid.UUID | None
    is_fallback: bool
    is_active: bool


@dataclass
class DepartmentRow:
    id: uuid.UUID
    code: str
    is_default: bool
    archived: bool
    head_id: uuid.UUID | None


@dataclass
class MemberRow:
    team_id: uuid.UUID
    user_id: uuid.UUID
    username: str
    role: str
    is_available: bool
    last_assigned_at: Any
    department_id: uuid.UUID | None


@dataclass
class Plan:
    """What the merge does; `problems` are reasons it must not run."""

    # Team id -> the department it becomes.
    target: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    # Teams that need a new department, with its code.
    created: list[tuple[TeamRow, str]] = field(default_factory=list)
    # Department id -> slug, for departments that exist.
    slugs: dict[uuid.UUID, str] = field(default_factory=dict)
    # Department id -> its new head.
    heads: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    # People to move -> their department.
    placed: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def plan(teams: list[TeamRow], departments: list[DepartmentRow], members: list[MemberRow]) -> Plan:
    result = Plan()
    by_team: dict[uuid.UUID, list[MemberRow]] = {}
    teams_of: dict[str, set[str]] = {}
    slug_of = {t.id: t.slug for t in teams}
    for m in members:
        by_team.setdefault(m.team_id, []).append(m)
        teams_of.setdefault(m.username, set()).add(slug_of[m.team_id])
    for username, slugs in sorted(teams_of.items()):
        if len(slugs) > 1:
            result.problems.append(f"{username} is in several teams: {', '.join(sorted(slugs))}")

    usable = {d.id for d in departments if not d.is_default and not d.archived}
    wanted: dict[uuid.UUID, uuid.UUID] = {}
    existing = {d.id for d in departments}
    for team in teams:
        # A team the reverse migration made from a department goes back to it.
        if team.id in existing:
            wanted[team.id] = team.id
            continue
        homes = {m.department_id for m in by_team.get(team.id, [])}
        if len(homes) == 1:
            [home] = homes
            if home in usable:
                wanted[team.id] = home
    claims = list(wanted.values())
    codes = {d.code for d in departments}
    heads = {d.id: d.head_id for d in departments}
    for team in sorted(teams, key=lambda t: t.slug):
        home = wanted.get(team.id)
        if home is not None and claims.count(home) == 1:
            result.target[team.id] = home
        else:
            code = fresh(team.slug.upper()[:30].rstrip("-"), codes)
            codes.add(code)
            result.created.append((team, code))
            result.target[team.id] = team.id
            for m in by_team.get(team.id, []):
                result.placed[m.user_id] = team.id
        department = result.target[team.id]
        leads = [m for m in by_team.get(team.id, []) if m.role == "lead"]
        if len(leads) > 1:
            names = ", ".join(sorted(m.username for m in leads))
            result.problems.append(f"team {team.slug} has several leads: {names}")
        elif leads and heads.get(department) is None:
            result.heads[department] = leads[0].user_id
        elif leads and heads[department] != leads[0].user_id:
            result.problems.append(
                f"team {team.slug}'s lead {leads[0].username} is not its department's head"
            )

    taken = {t.slug for t in teams}
    matched = {home: slug_of[t] for t, home in result.target.items()}
    for d in sorted(departments, key=lambda d: d.code):
        slug = matched.get(d.id) or fresh(d.code.lower(), taken)
        taken.add(slug)
        result.slugs[d.id] = slug
    return result


def fresh(name: str, taken: set[str]) -> str:
    """`name`, or with the first free number after it."""
    n, candidate = 1, name
    while candidate in taken:
        n += 1
        candidate = f"{name[: 29 - len(str(n))]}-{n}"
    return candidate


def read(cursor: Any) -> tuple[list[TeamRow], list[DepartmentRow], list[MemberRow]]:
    """The rows the plan is made from, before the merge."""
    cursor.execute(
        "SELECT id, slug, name, strategy, max_open_per_member, calendar_id, is_fallback, is_active "
        "FROM team_teams"
    )
    teams = [TeamRow(*row) for row in cursor.fetchall()]
    cursor.execute(
        "SELECT id, code, is_default, archived_at IS NOT NULL, head_id FROM acc_departments"
    )
    departments = [DepartmentRow(*row) for row in cursor.fetchall()]
    cursor.execute(
        "SELECT m.team_id, m.user_id, u.username, m.role, m.is_available, m.last_assigned_at, "
        "u.department_id FROM team_memberships m JOIN accounts_user u ON u.id = m.user_id"
    )
    members = [MemberRow(*row) for row in cursor.fetchall()]
    return teams, departments, members
