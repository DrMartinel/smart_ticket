"""The ADR-0071 data migration tickets.0028 renames stored `route_to_team` proposals."""

from __future__ import annotations

from typing import Any

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

BEFORE = [("tickets", "0027_drop_trust_score_and_self_confidence")]


def migrate(targets: list[tuple[str, str]]) -> Any:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


@pytest.fixture(autouse=True)
def back_to_the_latest():
    yield
    migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


def run_proposing(apps: Any, intent: str, number: int) -> Any:
    """An AI run whose stored proposal is `intent`."""
    reporter, _ = apps.get_model("accounts", "User").objects.get_or_create(
        username="lan.nt", defaults={"email": "lan@example.test", "password": "x"}
    )
    ticket = apps.get_model("tickets", "Ticket").objects.create(
        public_id=f"TKT-MIG-{number:03d}",
        reporter=reporter,
        subject_masked="VPN drops",
        body_masked="VPN drops every hour",
        pii_level="routine",
        source="chat",
    )
    return apps.get_model("tickets", "AiRun").objects.create(
        ticket=ticket,
        idempotency_key=f"{ticket.id}:1",
        prompt_version="propose.v11",
        model="t",
        graph_version="t",
        trust_signals={},
        proposed_draft={"proposed_intent": intent, "reasoning": "kept"},
    )


def test_an_old_route_to_team_proposal_reads_as_no_runbook():
    old = migrate(BEFORE)
    routed = run_proposing(old, "route_to_team", 1)
    runbook = run_proposing(old, "runbook", 2)

    new = migrate([("tickets", "0028_route_to_team_is_no_runbook")])

    AiRun = new.get_model("tickets", "AiRun")
    assert AiRun.objects.get(pk=routed.pk).proposed_draft == {
        "proposed_intent": "no_runbook",
        "reasoning": "kept",
    }
    assert AiRun.objects.get(pk=runbook.pk).proposed_draft["proposed_intent"] == "runbook"
