"""Migrations 0011 and 0012: one department per category becomes the support layers L1, L2 and L3,
and their resolved tickets follow."""

from __future__ import annotations

from importlib import import_module

import pytest
from django.apps import apps
from django.utils import timezone

from apps.accounts.models import Assignment, Department, User
from apps.reports.services.facts import report_facts
from apps.teams.models import TeamCategory
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db


def adopt() -> None:
    import_module("apps.teams.migrations.0011_support_layers").adopt(apps, None)


def join_layers() -> None:
    import_module("apps.teams.migrations.0012_resolved_tickets_join_their_layer").join_layers(
        apps, None
    )


def owners() -> dict[str, str]:
    return dict(TeamCategory.objects.values_list("category", "team__code"))


def test_l1_owns_every_category_but_security_s_and_is_the_fallback():
    before = owners()

    adopt()

    after = owners()
    assert after.pop("security") == before["security"]
    assert set(after.values()) == {"L1"}
    fallback = Department.objects.fallback()
    assert fallback is not None and fallback.code == "L1"


def test_open_tickets_move_to_their_layer_and_closed_ones_stay(network, ticket_in):
    left = {slug: ticket_in(slug) for slug in ("other", "network", "platform", "security")}
    closed = ticket_in("network", resolved_at=timezone.now())

    adopt()

    for ticket in (*left.values(), closed):
        ticket.refresh_from_db()
    assert {slug: ticket.team.slug for slug, ticket in left.items()} == {
        "other": "l1",
        "network": "l2",
        "platform": "l3",
        "security": "security",
    }
    assert left["network"].assigned_team == "l2"
    assert closed.team.slug == "network"


def test_people_follow_their_department_and_a_head_leads_the_layer(network):
    duc = network.people["duc"]

    adopt()

    l2 = Department.objects.get(code="L2")
    placed = set(User.objects.filter(department=l2).values_list("username", flat=True))
    assert placed == {"duc.tm", "khoa.lv", "nam.pt", "vy.tt", "ha.vt"}
    assert l2.head in (duc, network.people["ha"])
    assert Assignment.objects.filter(
        user=l2.head, scope_department=l2, ended_at__isnull=True
    ).exists()


def test_an_emptied_department_is_archived_with_its_scoped_grants_ended(network):
    adopt()

    old = Department.objects.get(slug="network")
    assert old.archived_at is not None and old.head is None
    assert not Assignment.objects.filter(scope_department=old, ended_at__isnull=True).exists()
    assert not Assignment.objects.filter(scope_team=old, ended_at__isnull=True).exists()


def test_a_second_run_changes_nothing(network):
    adopt()
    before = list(Department.objects.order_by("code").values()), owners()

    adopt()

    assert (list(Department.objects.order_by("code").values()), owners()) == before


def test_resolved_tickets_and_their_report_facts_follow_to_their_layer(ticket_in):
    closed = {
        slug: ticket_in(slug, resolved_at=timezone.now())
        for slug in ("other", "network", "platform", "security")
    }
    report_facts.build(full=True)
    adopt()

    join_layers()

    for ticket in closed.values():
        ticket.refresh_from_db()
    layers = {"other": "l1", "network": "l2", "platform": "l3", "security": "security"}
    assert {slug: t.team.slug for slug, t in closed.items()} == layers
    assert {slug: t.assigned_team for slug, t in closed.items()} == layers
    assert {slug: t.facts.team for slug, t in closed.items()} == layers


def test_a_layer_s_technician_reads_the_tickets_its_old_department_resolved(network, ticket_in):
    closed = ticket_in("network", resolved_at=timezone.now())
    adopt()
    khoa = User.objects.get(username="khoa.lv")
    assert not Ticket.objects.filter(Ticket.objects.reach(khoa), pk=closed.pk).exists()

    join_layers()

    assert Ticket.objects.filter(Ticket.objects.reach(khoa), pk=closed.pk).exists()


def test_a_live_department_keeps_its_resolved_tickets(ticket_in):
    closed = ticket_in("network", resolved_at=timezone.now())

    join_layers()

    closed.refresh_from_db()
    assert closed.team.slug == "network"


@pytest.fixture
def ticket_in(network):
    """`ticket_in(slug)` is a ticket with that department."""
    from apps.teams.tests.conftest import handed_off

    def make(slug: str, **fields):
        team = Department.objects.get(slug=slug)
        return handed_off(network.people["lan"], team=team, assigned_team=slug, **fields)

    return make
