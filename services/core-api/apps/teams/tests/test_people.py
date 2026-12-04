"""Availability, leave, the team queue and workload, and team configuration (F2)."""

from __future__ import annotations

import json
from datetime import timedelta

from apps.audit.models import AuditLog
from apps.categories.models import Category
from apps.accounts.domain.access import Access
from apps.accounts.models import Department
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import User
from apps.accounts.services.departments import departments
from apps.teams.testing import join
from apps.teams.models import Leave, TeamCategory
from apps.teams.tests.conftest import handed_off, person
from apps.teams.services.assignment import today
from apps.tickets.models import Ticket

JSON = "application/json"


def send(client, method: str, url: str, body: dict | None = None):
    return getattr(client, method)(url, json.dumps(body or {}), content_type=JSON)


# ── availability and leave ──


def test_going_unavailable_moves_nothing(network, api_as):
    """AC-F2-08: vy.tt keeps her 3 tickets; the lead sees them flagged."""
    User.objects.filter(pk=network.people["vy"].pk).update(is_available=True)

    response = send(
        api_as(network.people["vy"]), "put", "/api/me/availability", {"is_available": False}
    )

    assert response.status_code == 200
    assert Ticket.objects.filter(assigned_to=network.people["vy"]).count() == 3
    rows = {
        r["user"]: r
        for r in api_as(network.people["duc"]).get("/api/teams/network/workload").json()["members"]
    }
    assert rows["vy.tt"] == {**rows["vy.tt"], "available": False, "open": 3, "flagged": True}
    assert AuditLog.objects.filter(event="availability_changed").count() == 1


def test_a_member_sees_only_their_own_workload_row(network, api_as):
    rows = api_as(network.people["khoa"]).get("/api/teams/network/workload").json()["members"]

    assert [r["user"] for r in rows] == ["khoa.lv"]


def test_someone_outside_the_team_sees_no_workload(network, api_as):
    response = api_as(network.people["ha"]).get("/api/teams/network/workload")

    assert response.status_code == 403
    assert response.json()["code"] == "not_a_member"


def test_leave_today_makes_a_member_ineligible_and_is_shown(network, api_as):
    rows = {
        r["user"]: r
        for r in api_as(network.people["huy"]).get("/api/teams/network/workload").json()["members"]
    }

    assert rows["nam.pt"]["on_leave"] is True
    assert rows["nam.pt"]["flagged"] is True
    assert rows["khoa.lv"]["on_leave"] is False


def test_a_leave_ending_before_it_starts_is_refused(network, api_as):
    response = send(
        api_as(network.people["khoa"]),
        "post",
        "/api/me/leaves",
        {"starts_on": str(today()), "ends_on": str(today() - timedelta(days=1))},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "bad_dates"


def test_a_lead_adds_leave_for_a_member_and_the_note_is_masked(network, api_as):
    response = send(
        api_as(network.people["duc"]),
        "post",
        "/api/me/leaves",
        {
            "starts_on": str(today()),
            "ends_on": str(today()),
            "note": "Nghỉ ốm, gọi 0912345678",
            "user": "khoa.lv",
        },
    )

    assert response.status_code == 201
    leave = Leave.objects.get(user=network.people["khoa"])
    assert "0912345678" not in leave.note
    assert AuditLog.objects.filter(event="leave_changed").count() == 1


def test_a_member_cannot_add_leave_for_someone_else(network, api_as):
    response = send(
        api_as(network.people["khoa"]),
        "post",
        "/api/me/leaves",
        {"starts_on": str(today()), "ends_on": str(today()), "user": "vy.tt"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "lead_required"


def test_my_availability_lists_teams_and_leave(network, api_as):
    body = api_as(network.people["nam"]).get("/api/me/availability").json()

    assert [m["team"] for m in body["memberships"]] == ["network"]
    assert len(body["leaves"]) == 1


# ── the team queue ──


def test_the_queue_lists_unowned_tickets_first(network, api_as):
    owned = handed_off(network.people["lan"], team=network.team, assigned_to=network.people["khoa"])
    unowned = handed_off(network.people["lan"], team=network.team)

    items = api_as(network.people["khoa"]).get("/api/teams/network/queue").json()["items"]

    ids = [i["public_id"] for i in items]
    assert ids.index(unowned.public_id) < ids.index(owned.public_id)
    unassigned = api_as(network.people["khoa"]).get("/api/teams/network/queue?unassigned=true")
    assert [i["public_id"] for i in unassigned.json()["items"]] == [unowned.public_id]


def test_the_queue_is_for_the_team(network, api_as):
    response = api_as(network.people["ha"]).get("/api/teams/network/queue")

    assert response.status_code == 403


# ── team configuration ──


def test_a_category_owned_elsewhere_is_refused(network, api_as):
    """UC-F2-06 1x."""
    response = send(
        api_as(network.people["huy"]),
        "patch",
        "/api/teams/access",
        {"categories": ["access", "network"], "reason": "Access nhận cả mạng"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "category_taken"


def test_a_category_left_without_a_team_is_refused(network, api_as):
    """UC-F2-06 1y."""
    response = send(
        api_as(network.people["huy"]),
        "patch",
        "/api/teams/network",
        {"categories": [], "reason": "Giải thể nhóm mạng"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "category_unowned"
    assert TeamCategory.objects.get(category="network").team == network.team


def test_an_inactive_category_needs_no_team(network, api_as):
    Category.objects.filter(slug="network").update(is_active=False)

    response = send(
        api_as(network.people["huy"]),
        "patch",
        "/api/teams/network",
        {"categories": [], "reason": "Mạng không còn là một danh mục"},
    )

    assert response.status_code == 200
    assert not TeamCategory.objects.filter(category="network").exists()


def test_a_team_cannot_claim_an_inactive_category(network, api_as):
    Category.objects.filter(slug="network").update(is_active=False)

    response = send(
        api_as(network.people["huy"]),
        "patch",
        "/api/teams/access",
        {"categories": ["access", "network"], "move_categories": True, "reason": "Gộp nhóm"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "unknown_category"
    assert TeamCategory.objects.get(category="network").team == network.team


def test_a_team_claims_a_category_added_as_a_row(network, api_as):
    """ADR-0049 part 2: an extra category needs a row, not a code change."""
    Category.objects.create(slug="facilities", name="Facilities", description="Office facilities.")

    response = send(
        api_as(network.people["huy"]),
        "patch",
        "/api/teams/access",
        {"categories": ["access", "facilities"], "reason": "Access nhận cả cơ sở vật chất"},
    )

    assert response.status_code == 200
    assert TeamCategory.objects.get(category="facilities").team.slug == "access"


def test_a_team_cannot_claim_a_category_with_no_row(network, api_as):
    response = send(
        api_as(network.people["huy"]),
        "patch",
        "/api/teams/access",
        {"categories": ["access", "facilities"], "reason": "x"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "unknown_category"
    assert not TeamCategory.objects.filter(category="facilities").exists()


def test_a_category_moves_when_asked_and_is_audited(network, api_as):
    response = send(
        api_as(network.people["huy"]),
        "patch",
        "/api/teams/access",
        {"categories": ["access", "network"], "move_categories": True, "reason": "Gộp nhóm"},
    )

    assert response.status_code == 200
    assert TeamCategory.objects.get(category="network").team.slug == "access"
    (audit,) = AuditLog.objects.filter(event="team_changed")
    assert audit.payload["before"]["categories"] == ["access"]
    assert audit.payload["after"]["categories"] == ["access", "network"]


def test_a_team_change_needs_a_reason(network, api_as):
    response = send(
        api_as(network.people["huy"]), "patch", "/api/teams/network", {"strategy": "round_robin"}
    )

    assert response.json()["code"] == "reason_required"


def test_a_person_placed_in_a_department_takes_its_tickets(network, api_as):
    newcomer = person("tu.dv")

    response = send(
        api_as(network.people["huy"]),
        "post",
        f"/api/org/departments/{network.team.code}/people",
        {"username": "tu.dv", "reason": "Joins networking"},
    )

    assert response.status_code == 200
    newcomer.refresh_from_db()
    assert network.team.has_member(newcomer)


def test_an_employee_in_a_department_is_never_given_a_ticket(network):
    join(network.team, network.people["lan"])

    assert network.people["lan"] not in network.team.eligible(today())
    assert not network.team.has_member(network.people["lan"])


def test_moving_a_person_returns_their_open_tickets(network):
    khoa = network.people["khoa"]
    held = handed_off(network.people["lan"], team=network.team, assigned_to=khoa)
    elsewhere = handed_off(
        network.people["lan"], team=Department.objects.get(slug="access"), assigned_to=khoa
    )

    departments.place(network.people["huy"], khoa, Department.objects.get(slug="compute"), "moves")

    held.refresh_from_db()
    elsewhere.refresh_from_db()
    assert (held.team, held.assigned_to) == (network.team, None)
    assert elsewhere.assigned_to == khoa


def test_a_head_cannot_change_handling_settings(network, api_as):
    response = send(
        api_as(network.people["duc"]),
        "patch",
        "/api/teams/network",
        {"strategy": "round_robin", "reason": "x"},
    )

    assert response.status_code == 403


def test_a_parent_does_not_get_its_childrens_tickets(network):
    parent = Department.objects.create(code="IT-ALL", name="IT")
    boss = person("boss.it")
    join(parent, boss, lead=True)
    Department.objects.filter(pk=network.team.pk).update(parent=parent)

    assert boss not in network.team.eligible(today())
    assert not network.team.is_lead(boss)


def test_a_head_does_not_lead_child_departments(network):
    parent = Department.objects.create(code="IT-ALL", name="IT")
    boss = person("boss.it")
    join(parent, boss, lead=True)
    Department.objects.filter(pk=network.team.pk).update(parent=parent)

    team_ids = Access.of(boss).team_ids(Permission.REPORTS_TEAMS_READ)
    assert team_ids == frozenset({parent.pk})


def test_the_staff_list_leaves_out_requesters_and_the_deactivated(network, api_as):
    network.people["khoa"].is_active = False
    network.people["khoa"].save(update_fields=["is_active"])

    listed = api_as(network.people["huy"]).get("/api/accounts/staff")
    refused = api_as(network.people["duc"]).get("/api/accounts/staff")

    names = [row["username"] for row in listed.json()]
    assert "lan.nt" not in names and "khoa.lv" not in names
    assert {"duc.tm", "huy.pq", "anh.lh"} <= set(names)
    assert refused.status_code == 403
