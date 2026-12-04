"""Each team's figures, what they are said to show, and who may read them."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.sla.models import Clock, Policy
from apps.teams.domain.workload import MemberLoad, TeamFindingCode, TeamLoad, findings_of
from apps.accounts.models import Department
from apps.accounts.models import User
from apps.tickets.models import Ticket
from apps.tickets.tests.test_router import make_thresholds

TH = make_thresholds().reports
CALM = TeamLoad("a", "A", 4, 0, 0, 0, members=4, available=4, opened=0, finished=0)


def member(user: str, here: int, *, elsewhere: int = 0, away: bool = False) -> MemberLoad:
    return MemberLoad(
        user=user,
        role="member",
        available=not away,
        on_leave=False,
        open=here + elsewhere,
        elsewhere=elsewhere,
        late=0,
        due_soon=0,
        cap=None,
        oldest_due=None,
        last_assigned_at=None,
        next_pick=False,
        flagged=away and here + elsewhere > 0,
    )


def codes(load: TeamLoad, members=()):
    return [f.code for f in findings_of(load, members, TH)]


def late(ticket: Ticket) -> None:
    policy, _ = Policy.objects.get_or_create(
        name="t", defaults={"order": 900, "response_minutes": 1, "resolution_minutes": 1}
    )
    now = timezone.now()
    Clock.objects.create(
        ticket=ticket,
        kind="resolution",
        policy=policy,
        policy_snapshot={},
        state="breached",
        started_at=now,
        elapsed_as_of=now,
        warned_at=now,
        breached_at=now,
    )


def test_a_calm_team_has_no_findings():
    assert codes(CALM, [member("a", 2), member("b", 2)]) == []


def test_work_with_nobody_available_comes_first():
    stranded = replace(CALM, available=0, late=1)
    assert codes(stranded)[0] == TeamFindingCode.NOBODY_AVAILABLE
    assert TeamFindingCode.SHORT_STAFFED not in codes(stranded)


def test_an_empty_team_with_everyone_away_is_not_a_problem():
    assert codes(replace(CALM, open=0, available=0)) == []


def test_tickets_in_other_teams_do_not_make_someone_overloaded_here():
    busy_elsewhere = [member("a", 2, elsewhere=20), member("b", 2)]
    assert codes(CALM, busy_elsewhere) == []


def test_someone_with_far_more_than_the_others_is_named():
    [found] = findings_of(CALM, [member("a", 9), member("b", 3), member("c", 1)], TH)
    assert (found.code, found.user, found.count, found.of) == ("overloaded", "a", 9, 2)


def test_tickets_held_by_someone_away_are_counted():
    [found] = findings_of(CALM, [member("a", 3, away=True), member("b", 1), member("c", 1)], TH)
    assert (found.code, found.count, found.of) == ("away_holding", 3, 1)


def test_work_held_elsewhere_by_someone_away_is_not_this_teams_finding():
    assert codes(CALM, [member("a", 0, elsewhere=3, away=True), member("b", 1)]) == []


def test_half_a_team_away_is_short_staffed():
    assert codes(replace(CALM, available=2)) == [TeamFindingCode.SHORT_STAFFED]


def test_the_team_figures_count_its_own_tickets_only(network, api_as):
    mine = list(Ticket.objects.filter(assigned_to=network.people["khoa"])[:3])
    Ticket.objects.filter(pk__in=[t.pk for t in mine]).update(team=network.team)
    Ticket.objects.filter(pk=mine[0].pk).update(assigned_to=None)
    Ticket.objects.filter(pk=mine[1].pk).update(resolved_at=timezone.now())
    late(mine[0])

    body = api_as(network.people["duc"]).get("/api/teams/network/workload").json()

    load = body["load"]
    assert (load["open"], load["late"], load["unowned"]) == (2, 1, 1)
    assert (load["opened"], load["finished"]) == (3, 1)
    assert (load["members"], load["available"], load["per_person"]) == (4, 2, 1.0)
    assert body["flow"][-1]["open_at_end"] == 2
    khoa = next(m for m in body["members"] if m["user"] == "khoa.lv")
    assert (khoa["open"], khoa["here"], khoa["elsewhere"]) == (2, 1, 1)


def test_a_member_reads_totals_but_no_colleagues_name(network, api_as):
    Ticket.objects.filter(assigned_to=network.people["duc"]).update(team=network.team)

    lead = api_as(network.people["duc"]).get("/api/teams/network/workload").json()
    member_ = api_as(network.people["khoa"]).get("/api/teams/network/workload").json()

    assert "duc.tm" in [f["user"] for f in lead["findings"]]
    assert member_["load"] == lead["load"]
    assert "duc.tm" not in str(member_["findings"]) + str(member_["members"])


def test_a_manager_sees_every_team_and_the_hardest_pressed_first(network, api_as):
    User.objects.filter(department=network.team).update(is_available=False)
    Ticket.objects.filter(assigned_to=network.people["duc"]).update(team=network.team)

    rows = api_as(network.people["huy"]).get("/api/teams/workload").json()

    assert rows[0]["slug"] == "network" and rows[0]["per_person"] is None
    assert len(rows) == Department.objects.live().count()


def test_a_member_sees_only_their_own_teams(network, api_as):
    rows = api_as(network.people["khoa"]).get("/api/teams/workload").json()

    assert [r["slug"] for r in rows] == ["network"]


def test_a_requester_sees_no_teams_workload(network, api_as):
    assert api_as(network.people["lan"]).get("/api/teams/workload").status_code == 403


def test_tickets_before_the_window_are_not_counted_as_opened(network, api_as):
    Ticket.objects.filter(assigned_to=network.people["khoa"]).update(
        team=network.team, created_at=timezone.now() - timedelta(days=60)
    )

    [row] = api_as(network.people["khoa"]).get("/api/teams/workload").json()

    assert (row["opened"], row["open"]) == (0, 4)


@pytest.mark.parametrize("path", ["tickets", "tickets/board"])
def test_the_owner_filter_lists_one_persons_tickets(network, api_as, path):
    Ticket.objects.filter(assigned_to=network.people["khoa"]).update(team=network.team)
    items = (
        api_as(network.people["duc"])
        .get(f"/api/{path}?scope=team:network&owner=khoa.lv")
        .json()["items"]
    )

    assert len(items) == 4
    assert {i["assignee"] for i in items} == {"khoa.lv"}


def test_the_overview_names_each_finding_s_team(network, api_as):
    User.objects.filter(department=network.team).update(is_available=False)
    Ticket.objects.filter(assigned_to=network.people["duc"]).update(team=network.team)

    body = api_as(network.people["huy"]).get("/api/teams/overview").json()

    first = body["findings"][0]
    assert (first["team"], first["code"]) == ("network", "nobody_available")
    assert first["team_name"] == network.team.name
    assert len(body["teams"]) == Department.objects.live().count()


def test_the_overview_flow_counts_every_visible_team_s_tickets(network, api_as):
    Ticket.objects.filter(assigned_to=network.people["khoa"]).update(team=network.team)

    body = api_as(network.people["huy"]).get("/api/teams/overview").json()

    assert (
        body["flow"][-1]["open_at_end"]
        == Ticket.objects.filter(
            team__in=Department.objects.live(), resolved_at__isnull=True
        ).count()
    )


def test_a_member_s_overview_names_no_one_else(network, api_as):
    held = network.people["khoa"]
    Ticket.objects.filter(assigned_to=held).update(team=network.team)
    other = network.people["vy"]

    body = api_as(other).get("/api/teams/overview").json()

    assert {f["team"] for f in body["findings"]} <= {"network"}
    assert all(f["user"] in ("", other.username) for f in body["findings"])


def test_a_requester_gets_no_overview(network, api_as):
    assert api_as(network.people["lan"]).get("/api/teams/overview").status_code == 403
