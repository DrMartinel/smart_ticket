"""The staff board: each ticket's column, over every workflow, and who may see it."""

import pytest
from django.utils import timezone

from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.tests.conftest import make_ticket, put_in
from apps.review.models import ReviewItem
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db

URL = "/api/tickets/board"


def columns(client, query=""):
    return {c["public_id"]: c["column"] for c in client.get(f"{URL}?{query}").json()["items"]}


def owned(ticket, user, *, claimed=True):
    Ticket.objects.filter(pk=ticket.pk).update(
        assigned_to=user, accepted_at=timezone.now() if claimed else None
    )
    return ticket


def test_each_ticket_is_in_one_column(api_as, employee_user, manager_user, technician_user):
    reviewed, waiting, worked = (make_ticket(employee_user) for _ in range(3))
    done, closed, blocked = (make_ticket(employee_user) for _ in range(3))
    ReviewItem.objects.create(ticket=owned(reviewed, technician_user), queue="low_confidence")
    owned(worked, technician_user)
    for ticket in (done, closed):
        lifecycle.automatic_move(ticket, "resolved")
    lifecycle.automatic_move(closed, "closed")
    Ticket.objects.filter(pk=blocked.pk).update(status="blocked")
    client = api_as(manager_user)

    assert columns(client, "scope=everyone") == {
        reviewed.public_id: "review",
        waiting.public_id: "to_claim",
        worked.public_id: "in_progress",
        done.public_id: "resolved",
        closed.public_id: "closed",
        blocked.public_id: "review",
    }
    assert client.get(f"{URL}?scope=everyone").json()["counts"] == {
        "review": 2,
        "to_claim": 1,
        "in_progress": 1,
        "resolved": 1,
        "closed": 1,
    }


def test_a_ticket_still_in_triage_is_never_shown_as_work(api_as, employee_user, technician_user):
    ticket = owned(make_ticket(employee_user), technician_user)
    Ticket.objects.filter(pk=ticket.pk).update(status="new")

    assert columns(api_as(technician_user)) == {ticket.public_id: "review"}


def test_a_held_comment_does_not_put_its_ticket_in_review(api_as, employee_user, technician_user):
    from apps.tickets.models import TicketComment

    ticket = owned(make_ticket(employee_user), technician_user)
    comment = TicketComment.objects.create(
        ticket=ticket, author=employee_user, body_masked="x", pii_level="none"
    )
    ReviewItem.objects.create(ticket=ticket, queue="pii_verify", comment=comment)

    assert columns(api_as(technician_user)) == {ticket.public_id: "in_progress"}


def test_tickets_of_every_workflow_share_the_board(api_as, employee_user, technician_user, strict):
    elsewhere = owned(make_ticket(employee_user), technician_user)
    here = owned(put_in(make_ticket(employee_user), strict.working), technician_user)

    assert set(columns(api_as(technician_user))) == {elsewhere.public_id, here.public_id}


def test_a_full_column_still_reports_its_whole_count(api_as, employee_user, technician_user):
    for _ in range(3):
        owned(make_ticket(employee_user), technician_user)
    reviewed = owned(make_ticket(employee_user), technician_user)
    ReviewItem.objects.create(ticket=reviewed, queue="low_confidence")

    board = api_as(technician_user).get(f"{URL}?per_column=2").json()

    shown = [c["column"] for c in board["items"]]
    assert shown.count("in_progress") == 2 and shown.count("review") == 1
    assert board["counts"] == {"in_progress": 3, "review": 1}


def test_a_persons_board_keeps_what_they_finished(api_as, employee_user, technician_user):
    mine = owned(make_ticket(employee_user), technician_user)
    lifecycle.automatic_move(mine, "resolved")
    not_mine = make_ticket(employee_user)
    lifecycle.automatic_move(not_mine, "resolved")

    assert columns(api_as(technician_user), "scope=mine") == {mine.public_id: "resolved"}


def test_a_requester_cannot_see_the_board(api_as, employee_user):
    assert api_as(employee_user).get(URL).status_code == 403


def test_the_board_search_filters_by_id_or_subject(api_as, employee_user, technician_user):
    wanted = owned(make_ticket(employee_user), technician_user)
    other = owned(make_ticket(employee_user), technician_user)
    Ticket.objects.filter(pk=other.pk).update(subject_masked="Printer jam")
    client = api_as(technician_user)

    assert set(columns(client, f"q={wanted.public_id[-4:]}")) == {wanted.public_id}
    assert set(columns(client, "q=printer")) == {other.public_id}
