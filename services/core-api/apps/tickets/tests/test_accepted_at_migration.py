"""tickets.0029 marks a ticket accepted only when its owner has already worked it."""

from __future__ import annotations

from typing import Any

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

BEFORE = [("tickets", "0028_route_to_team_is_no_runbook")]
AFTER = [("tickets", "0029_ticket_accepted_at")]


def migrate(targets: list[tuple[str, str]]) -> Any:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


@pytest.fixture(autouse=True)
def back_to_the_latest():
    yield
    migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


def owned_ticket(apps: Any, number: int) -> Any:
    User = apps.get_model("accounts", "User")
    reporter, _ = User.objects.get_or_create(
        username="lan.nt", defaults={"email": "lan@example.test", "password": "x"}
    )
    owner, _ = User.objects.get_or_create(
        username="khoa.lv", defaults={"email": "khoa@example.test", "password": "x"}
    )
    return apps.get_model("tickets", "Ticket").objects.create(
        public_id=f"TKT-MIG-{number:03d}",
        reporter=reporter,
        assigned_to=owner,
        subject_masked="VPN drops",
        body_masked="VPN drops every hour",
        pii_level="routine",
    )


def test_only_a_ticket_its_owner_worked_counts_as_accepted():
    old = migrate(BEFORE)
    worked = owned_ticket(old, 1)
    untouched = owned_ticket(old, 2)
    old.get_model("tickets", "TicketComment").objects.create(
        ticket=worked,
        author=worked.assigned_to,
        author_kind="staff",
        body_masked="Looking into it",
        visibility="public",
        pii_level="routine",
    )

    new = migrate(AFTER)

    Ticket = new.get_model("tickets", "Ticket")
    assert Ticket.objects.get(pk=worked.pk).accepted_at is not None
    assert Ticket.objects.get(pk=untouched.pk).accepted_at is None
