"""Which tickets a person reads: the handling department's, and private categories (ADR-0068)."""

from __future__ import annotations

import json
import uuid

import pytest

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import Department, User
from apps.accounts.services.departments import DepartmentDraft, departments
from apps.categories.models import Category
from apps.lifecycle.tests.conftest import make_ticket
from apps.review.models import ReviewItem
from apps.teams.models import Reassignment
from apps.tickets.models import StaffView, Ticket, TicketTag


def person(username: str, role: str, department: Department) -> User:
    return User.objects.create_user(
        username=username, password="x", role=role, department=department
    )


@pytest.fixture
def org(db):
    """IT with Network under it, HR beside it, a manager, staff in each and an employee."""
    boss = person("boss", "manager", Department.objects.get(is_default=True))
    it = departments.create(boss, "IT", DepartmentDraft(name="IT"), "new unit")
    net = departments.create(boss, "IT-NET", DepartmentDraft(name="Network", parent="IT"), "new")
    hr = departments.create(boss, "HR", DepartmentDraft(name="HR"), "new unit")
    sales = departments.create(boss, "SALES", DepartmentDraft(name="Sales"), "new unit")
    Category.objects.create(slug="hr-case", name="HR case", description="x", is_private=True)
    return {
        "boss": boss,
        "it": it,
        "net": net,
        "hr": hr,
        "it_tech": person("it.tech", "technician", it),
        "net_tech": person("net.tech", "technician", net),
        "hr_tech": person("hr.tech", "technician", hr),
        "asker": person("asker", "employee", sales),
        "sales": sales,
    }


def ticket_for(org, team: Department | None, category: str = "network") -> Ticket:
    ticket = make_ticket(org["asker"])
    Ticket.objects.filter(pk=ticket.pk).update(team=team, category=category)
    ticket.refresh_from_db()
    return ticket


def reads(user: User, ticket: Ticket) -> bool:
    Access.forget(user)
    listed = Ticket.objects.visible_to(user).filter(pk=ticket.pk).exists()
    covered = Access.of(user).covers_ticket(Permission.TICKETS_READ, ticket)
    assert listed == covered or ticket.reporter_id == user.pk or ticket.assigned_to_id == user.pk
    return listed


def test_hr_staff_do_not_read_an_it_ticket(org):
    assert not reads(org["hr_tech"], ticket_for(org, org["net"]))


def test_it_staff_do_not_read_an_hr_ticket(org):
    assert not reads(org["it_tech"], ticket_for(org, org["hr"], "hr-case"))


def test_staff_read_tickets_of_departments_under_theirs(org):
    assert reads(org["it_tech"], ticket_for(org, org["net"]))


def test_staff_do_not_read_tickets_of_the_department_above(org):
    assert not reads(org["net_tech"], ticket_for(org, org["it"]))


def test_staff_with_no_department_read_no_team_s_tickets(org):
    loner = User.objects.create_user(username="loner", password="x", role="technician")
    assert not reads(loner, ticket_for(org, org["net"]))


def test_an_assignee_still_reads_the_ticket(org):
    ticket = ticket_for(org, org["net"])
    Ticket.objects.filter(pk=ticket.pk).update(assigned_to=org["hr_tech"])
    assert Ticket.objects.visible_to(org["hr_tech"]).filter(pk=ticket.pk).exists()


def test_a_manager_does_not_read_a_private_ticket_outside_their_department(org):
    assert not reads(org["boss"], ticket_for(org, org["hr"], "hr-case"))


def test_a_manager_still_reads_every_other_ticket(org):
    assert reads(org["boss"], ticket_for(org, org["net"]))


def test_the_handling_department_reads_a_private_ticket(org):
    assert reads(org["hr_tech"], ticket_for(org, org["hr"], "hr-case"))


def test_a_department_head_does_not_read_a_private_ticket_their_people_raised(org):
    head = person("sales.head", "manager", org["sales"])
    departments.move_headship(org["boss"], org["sales"], head)
    Access.forget(head)
    ticket = ticket_for(org, org["hr"], "hr-case")
    assert not Access.of(head).covers_ticket(Permission.TICKETS_READ, ticket)
    assert not Ticket.objects.in_department_of(head).filter(pk=ticket.pk).exists()


def test_a_department_head_reads_an_ordinary_ticket_their_people_raised(org):
    head = person("sales.head", "employee", org["sales"])
    departments.move_headship(org["boss"], org["sales"], head)
    assert Ticket.objects.in_department_of(head).filter(pk=ticket_for(org, org["net"]).pk).exists()


def test_the_reporter_reads_their_own_private_ticket(org):
    ticket = ticket_for(org, org["hr"], "hr-case")
    assert Ticket.objects.visible_to(org["asker"]).filter(pk=ticket.pk).exists()


def test_any_technician_reads_a_ticket_no_team_has_yet(org):
    assert reads(org["hr_tech"], ticket_for(org, None))


def test_a_private_ticket_with_no_team_is_hidden_from_technicians(org):
    assert not reads(org["it_tech"], ticket_for(org, None, "hr-case"))


def in_review(ticket: Ticket, queue: str = "low_confidence"):
    return ReviewItem.objects.create(ticket=ticket, queue=queue, priority=2)


def test_a_reviewer_reads_another_team_s_ticket_in_review(org):
    ticket = ticket_for(org, org["net"])
    in_review(ticket)
    assert reads(org["hr_tech"], ticket)


def test_a_reviewer_stops_reading_it_once_the_review_is_decided(org):
    ticket = ticket_for(org, org["net"])
    item = in_review(ticket)
    item.state = "decided"
    item.save(update_fields=["state"])
    assert not reads(org["hr_tech"], ticket)


def test_a_technician_does_not_read_a_ticket_in_security_s_review(org):
    ticket = ticket_for(org, org["net"])
    in_review(ticket, "injection")
    assert not reads(org["hr_tech"], ticket)


def test_a_private_ticket_in_review_stays_with_its_department(org):
    ticket = ticket_for(org, org["hr"], "hr-case")
    in_review(ticket)
    assert not reads(org["it_tech"], ticket)


def test_a_private_second_tag_hides_the_ticket_outside_the_handling_department(org):
    ticket = ticket_for(org, org["net"])
    TicketTag.objects.create(ticket=ticket, tag=Category.objects.get(slug="hr-case"))
    head = person("sales.head", "manager", org["sales"])
    departments.move_headship(org["boss"], org["sales"], head)

    assert not reads(org["boss"], ticket)
    assert not reads(head, ticket)
    assert reads(org["net_tech"], ticket)


def test_a_second_tag_that_is_not_private_hides_nothing(org):
    ticket = ticket_for(org, org["net"])
    TicketTag.objects.create(ticket=ticket, tag=Category.objects.get(slug="access"))

    assert reads(org["boss"], ticket)


def test_a_private_second_tag_hides_a_ticket_with_no_team(org):
    ticket = ticket_for(org, None)
    TicketTag.objects.create(ticket=ticket, tag=Category.objects.get(slug="hr-case"))

    assert not reads(org["it_tech"], ticket)


def test_a_private_second_tag_hides_the_ticket_s_related_rows(org):
    ticket = ticket_for(org, org["net"])
    in_review(ticket)
    TicketTag.objects.create(ticket=ticket, tag=Category.objects.get(slug="hr-case"))

    def reached(user: User) -> bool:
        scope = Access.of(user).ticket_filter(Permission.TICKETS_READ, prefix="ticket__")
        return ReviewItem.objects.filter(scope).exists()

    assert not reached(org["boss"])
    assert reached(org["net_tech"])


# ── a ticket its holder passed on ──


def passed_on(org, category: str = "network") -> Ticket:
    """A ticket `it.tech` held in IT and reassigned to HR, where nobody has it."""
    ticket = ticket_for(org, org["hr"], category)
    Reassignment.objects.create(
        ticket=ticket,
        from_user=org["it_tech"],
        from_team=org["it"],
        to_team=org["hr"],
        reason_code="skill",
        note_masked="needs a specialist",
        actor=org["it_tech"],
    )
    return ticket


READS = [
    "/api/tickets/{id}",
    "/api/tickets/{id}/detail",
    "/api/tickets/{id}/comments",
    "/api/tickets/{id}/sla",
    "/api/lifecycle/tickets/{id}",
    "/api/lifecycle/tickets/{id}/transfers",
]

WRITES = [
    ("post", "/api/tickets/{id}/take", {"expected_version": 1}),
    ("post", "/api/tickets/{id}/accept", {"expected_version": 1}),
    ("post", "/api/tickets/{id}/put-back", {"expected_version": 1}),
    ("post", "/api/tickets/{id}/comments", {"body": "hello", "visibility": "public"}),
    ("post", "/api/tickets/{id}/brief", {}),
    ("post", "/api/tickets/{id}/reply-drafts", {"target": "reply"}),
    (
        "post",
        "/api/tickets/{id}/reassign",
        {"to_team": "it", "reason_code": "skill", "note": "I want it back", "expected_version": 1},
    ),
    (
        "patch",
        "/api/tickets/{id}/priority",
        {"priority": "P1", "reason": "urgent now", "expected_version": 1},
    ),
    ("post", "/api/tickets/{id}/cues/resources", {"kind": "server", "resource_id": "s-1"}),
    ("post", "/api/tickets/{id}/cues/recheck", {}),
    ("post", "/api/lifecycle/tickets/{id}/move", {"status_id": str(uuid.uuid4())}),
    ("post", "/api/itsm/tickets/{id}/runbooks/RB-RESET-PASSWORD/execute", {"payload": {}}),
]


@pytest.mark.parametrize("route", READS)
def test_a_former_holder_still_reads_the_ticket(org, api_as, route):
    ticket = passed_on(org)
    assert api_as(org["it_tech"]).get(route.format(id=ticket.public_id)).status_code == 200


@pytest.mark.parametrize("method, route, body", WRITES, ids=[w[1] for w in WRITES])
def test_a_former_holder_changes_nothing(org, api_as, method, route, body):
    ticket = passed_on(org)
    call = getattr(api_as(org["it_tech"]), method)
    answer = call(
        route.format(id=ticket.public_id), json.dumps(body), content_type="application/json"
    )
    assert answer.status_code == 403, answer.content


def test_the_detail_says_a_former_holder_only_reads(org, api_as):
    path = f"/api/tickets/{passed_on(org).public_id}/detail"
    assert api_as(org["it_tech"]).get(path).json()["read_only"] is True
    assert api_as(org["hr_tech"]).get(path).json()["read_only"] is False


def test_a_former_holder_s_teammate_does_not_read_it(org):
    ticket = passed_on(org)
    mate = person("it.mate", "technician", org["it"])
    assert not Ticket.objects.visible_to(mate).filter(pk=ticket.pk).exists()
    assert not Access.of(mate).reads_ticket(Permission.TICKETS_READ, ticket)


def test_a_former_holder_does_not_read_a_private_ticket(org, api_as):
    ticket = passed_on(org, "hr-case")
    for route in READS:
        path = route.format(id=ticket.public_id)
        assert api_as(org["it_tech"]).get(path).status_code in (403, 404), route


def test_a_private_second_tag_hides_a_passed_on_ticket(org):
    ticket = passed_on(org)
    TicketTag.objects.create(ticket=ticket, tag=Category.objects.get(slug="hr-case"))
    assert not Access.of(org["it_tech"]).reads_ticket(Permission.TICKETS_READ, ticket)


def test_a_former_holder_who_left_support_does_not_read_it(org):
    ticket = passed_on(org)
    org["it_tech"].role = "employee"
    org["it_tech"].save(update_fields=["role"])
    Access.forget(org["it_tech"])
    assert not Access.of(org["it_tech"]).reads_ticket(Permission.TICKETS_READ, ticket)
    assert not Ticket.objects.visible_to(org["it_tech"]).filter(pk=ticket.pk).exists()


def test_a_passed_on_ticket_is_in_none_of_the_former_holder_s_lists(org):
    ticket = passed_on(org)
    for view in StaffView:
        assert not Ticket.objects.in_view(view, org["it_tech"]).filter(pk=ticket.pk).exists()
