"""The staff tabs each person is offered, what each holds, and the board's columns."""

import pytest
from django.utils import timezone

from apps.accounts.models import Department
from apps.lifecycle.tests.conftest import make_ticket
from apps.review.models import ReviewItem
from apps.teams.testing import join
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db


@pytest.fixture
def network() -> Department:
    return Department.objects.create(code="T-NET", slug="t-network", name="Net team")


@pytest.fixture
def storage() -> Department:
    return Department.objects.create(code="T-STO", slug="t-storage", name="Storage team")


def tabs(client) -> dict[str, tuple[str, int]]:
    return {t["key"]: (t["label"], t["count"]) for t in client.get("/api/tickets/scopes").json()}


def board(client, scope: str) -> dict[str, str]:
    body = client.get(f"/api/tickets/board?scope={scope}").json()
    return {card["public_id"]: card["column"] for card in body["items"]}


def test_mine_is_offered_even_when_it_holds_nothing(api_as, technician_user):
    assert tabs(api_as(technician_user))["mine"] == ("Mine", 0)


def test_a_support_person_sees_mine_and_their_team_by_name(
    api_as, employee_user, technician_user, network
):
    join(network, technician_user)
    ticket = make_ticket(employee_user)
    Ticket.objects.filter(pk=ticket.pk).update(team=network)

    offered = tabs(api_as(technician_user))

    assert offered == {"mine": ("Mine", 0), "team:t-network": ("Net team", 1)}


def test_a_team_with_no_tickets_is_not_offered(api_as, technician_user, network):
    join(network, technician_user)

    assert "team:t-network" not in tabs(api_as(technician_user))


def test_a_team_tab_holds_only_that_team_s_tickets(
    api_as, employee_user, technician_user, network, storage
):
    join(network, technician_user)
    ours, theirs = make_ticket(employee_user), make_ticket(employee_user)
    Ticket.objects.filter(pk=ours.pk).update(team=network)
    Ticket.objects.filter(pk=theirs.pk).update(team=storage)

    assert list(board(api_as(technician_user), "team:t-network")) == [ours.public_id]


def test_a_team_the_person_is_not_in_holds_nothing(
    api_as, employee_user, technician_user, network, storage
):
    join(network, technician_user)
    theirs = make_ticket(employee_user)
    Ticket.objects.filter(pk=theirs.pk).update(team=storage)

    assert board(api_as(technician_user), "team:t-storage") == {}


def test_a_manager_is_also_offered_everyone(api_as, employee_user, manager_user):
    make_ticket(employee_user)

    offered = tabs(api_as(manager_user))

    assert offered["everyone"] == ("Everyone", 1)


def test_only_someone_reading_every_ticket_may_open_everyone(
    api_as, employee_user, technician_user, network, storage
):
    join(network, technician_user)
    theirs = make_ticket(employee_user)
    Ticket.objects.filter(pk=theirs.pk).update(team=storage)

    assert "everyone" not in tabs(api_as(technician_user))
    assert board(api_as(technician_user), "everyone") == {}


def test_security_is_offered_its_holds(api_as, employee_user, security_user):
    held, other = make_ticket(employee_user), make_ticket(employee_user)
    ReviewItem.objects.create(ticket=held, queue="injection", priority=1)
    client = api_as(security_user)

    assert tabs(client)["security"] == ("Security holds", 1)
    assert list(board(client, "security")) == [held.public_id]
    assert other.public_id not in board(client, "security")


def test_security_holds_are_not_offered_to_support(api_as, employee_user, technician_user):
    held = make_ticket(employee_user)
    ReviewItem.objects.create(ticket=held, queue="injection", priority=1)

    assert "security" not in tabs(api_as(technician_user))


def test_an_unknown_scope_is_refused(api_as, technician_user):
    client = api_as(technician_user)

    for key in ("nobody", "team", "mine:x"):
        assert client.get(f"/api/tickets/board?scope={key}").status_code == 422


def test_an_unclaimed_ticket_waits_in_to_claim_until_its_owner_claims_it(
    api_as, employee_user, technician_user
):
    routed, claimed = make_ticket(employee_user), make_ticket(employee_user)
    Ticket.objects.filter(pk__in=[routed.pk, claimed.pk]).update(assigned_to=technician_user)
    Ticket.objects.filter(pk=claimed.pk).update(accepted_at=timezone.now())

    columns = board(api_as(technician_user), "mine")

    assert columns == {routed.public_id: "to_claim", claimed.public_id: "in_progress"}


def test_mine_keeps_a_finished_ticket_after_the_open_ones(api_as, employee_user, technician_user):
    done, open_ = make_ticket(employee_user), make_ticket(employee_user)
    Ticket.objects.filter(pk__in=[done.pk, open_.pk]).update(assigned_to=technician_user)
    Ticket.objects.filter(pk=done.pk).update(resolved_at=timezone.now())

    rows = api_as(technician_user).get("/api/tickets?scope=mine").json()["items"]

    assert [r["public_id"] for r in rows] == [open_.public_id, done.public_id]
