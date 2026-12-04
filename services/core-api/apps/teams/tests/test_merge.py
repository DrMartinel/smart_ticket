"""The plan that turns teams into departments (ADR-0067)."""

from __future__ import annotations

import uuid
from typing import Any

from apps.teams.migrations._merge import DepartmentRow, MemberRow, TeamRow, plan


def team(slug: str, **fields) -> TeamRow:
    row: dict[str, Any] = {
        "strategy": "least_loaded",
        "max_open_per_member": None,
        "calendar_id": None,
    }
    row |= {"is_fallback": False, "is_active": True, **fields}
    return TeamRow(id=uuid.uuid4(), slug=slug, name=slug.title(), **row)


def department(code: str, head: uuid.UUID | None = None, **fields) -> DepartmentRow:
    row: dict[str, Any] = {"is_default": False, "archived": False, **fields}
    return DepartmentRow(id=uuid.uuid4(), code=code, head_id=head, **row)


def member(of: TeamRow, home: DepartmentRow | None, name: str, role: str = "member") -> MemberRow:
    return MemberRow(of.id, uuid.uuid4(), name, role, True, None, home.id if home else None)


def test_a_team_whose_members_share_a_department_becomes_it():
    network, it_network = team("network"), department("IT-NETWORK")

    result = plan([network], [it_network], [member(network, it_network, "khoa")])

    assert result.target == {network.id: it_network.id}
    assert result.slugs[it_network.id] == "network"
    assert not result.problems and not result.created


def test_a_team_without_a_match_gets_its_own_department():
    network, general = team("network"), department("GENERAL", is_default=True)
    khoa = member(network, general, "khoa")

    result = plan([network], [general], [khoa])

    assert [(t.slug, code) for t, code in result.created] == [("network", "NETWORK")]
    assert result.placed == {khoa.user_id: network.id}


def test_two_teams_in_one_department_each_get_their_own():
    one, two, shared = team("one"), team("two"), department("IT")

    result = plan([one, two], [shared], [member(one, shared, "a"), member(two, shared, "b")])

    assert len(result.created) == 2


def test_a_team_made_from_a_department_goes_back_to_it():
    home = department("IT")
    again = team("it")
    again.id = home.id

    result = plan([again], [home], [])

    assert result.target == {home.id: home.id} and not result.created


def test_an_archived_department_is_not_matched():
    network, old = team("network"), department("OLD", archived=True)

    result = plan([network], [old], [member(network, old, "khoa")])

    assert [t.slug for t, _ in result.created] == ["network"]


def test_a_person_in_two_teams_stops_the_migration():
    one, two, home = team("one"), team("two"), department("IT")

    result = plan([one, two], [home], [member(one, home, "khoa"), member(two, home, "khoa")])

    assert result.problems == ["khoa is in several teams: one, two"]


def test_a_lead_who_is_not_the_head_stops_the_migration():
    network, home = team("network"), department("IT", head=uuid.uuid4())

    result = plan([network], [home], [member(network, home, "duc", "lead")])

    assert len(result.problems) == 1 and "duc" in result.problems[0]


def test_two_leads_stop_the_migration():
    network, home = team("network"), department("IT")

    result = plan(
        [network], [home], [member(network, home, "a", "lead"), member(network, home, "b", "lead")]
    )

    assert result.problems == ["team network has several leads: a, b"]


def test_a_lead_becomes_the_head_of_a_department_with_none():
    network, home = team("network"), department("IT")
    duc = member(network, home, "duc", "lead")

    assert plan([network], [home], [duc]).heads == {home.id: duc.user_id}


def test_a_department_code_never_takes_a_team_s_slug():
    network, it_network, other = team("network"), department("IT-NETWORK"), department("NETWORK")

    result = plan([network], [it_network, other], [member(network, it_network, "khoa")])

    assert result.slugs == {it_network.id: "network", other.id: "network-2"}
