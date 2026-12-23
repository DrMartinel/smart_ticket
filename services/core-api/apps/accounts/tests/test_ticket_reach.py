"""Which tickets a person reads: the handling department's, and private categories (ADR-0068)."""

from __future__ import annotations

import pytest

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.models import Department, User
from apps.accounts.services.departments import DepartmentDraft, departments
from apps.categories.models import Category
from apps.lifecycle.tests.conftest import make_ticket
from apps.review.models import ReviewItem
from apps.tickets.models import Ticket, TicketTag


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
