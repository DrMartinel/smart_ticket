"""What a move says it will do, and the owner a workflow action leaves alone."""

from __future__ import annotations

import json
from typing import Any

import pytest

from apps.lifecycle.domain.effects import EffectKind, MoveEffect, move_effects
from apps.lifecycle.domain.resolver import MoveOption
from apps.lifecycle.models import Workflow, WorkflowAction, Transition, WorkflowStatus
from apps.lifecycle.domain.vocabulary import Direction
from apps.lifecycle.request_schema import ActionIn, StatusPatch
from apps.lifecycle.services.config import workflow_config
from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.tests.conftest import put_in
from apps.accounts.models import Department
from apps.teams.testing import join
from apps.teams.services.assignment import assignment
from apps.tickets.domain.masking import NERError
from apps.tickets.models import Ticket, TicketComment

VARIABLES = {
    "ticket.id": "TKT-1",
    "ticket.reporterEmail": "lan@example.test",
    "field.Resolution": "old text",
}


def action(code: str, **params: Any) -> WorkflowAction:
    return WorkflowAction(action=code, params=params)


def effects(*actions: WorkflowAction, owned: bool = False) -> tuple[MoveEffect, ...]:
    return move_effects(actions, VARIABLES, owned=owned)


def test_a_public_comment_shows_what_the_customer_will_read():
    found = effects(
        action("add_comment", visibility="public", body="{{ticket.id}}: {{field.Resolution}}")
    )

    assert found == (MoveEffect(EffectKind.CUSTOMER, "TKT-1: [Resolution]"),)


def test_a_staff_note_is_not_an_effect():
    assert effects(action("add_comment", visibility="internal", body="x")) == ()


def test_an_email_to_the_requester_is_a_customer_message():
    found = effects(
        action("send_email", to="{{ticket.reporterEmail}}", subject="s", body="Hello"),
        action("send_email", to="boss@example.test", subject="s", body="x"),
    )

    assert found == (
        MoveEffect(EffectKind.CUSTOMER, "Hello"),
        MoveEffect(EffectKind.EMAIL, "Emails boss@example.test"),
    )


def test_a_team_action_is_an_effect_only_when_it_can_change_the_owner():
    keep = action("assign_team", team="network", pick_member=True)
    replace = action("assign_team", team="security", replace_owner=True)

    assert effects(keep, owned=True) == ()
    assert [e.kind for e in effects(keep, owned=False)] == [EffectKind.OWNER]
    assert [e.kind for e in effects(replace, owned=True)] == [EffectKind.OWNER]


def test_a_webhook_never_shows_its_parameters():
    assert effects(action("call_webhook", url="http://x", headers='{"A": "secret"}')) == ()


def test_the_way_back_of_a_two_way_move_is_not_named_after_the_way_there():
    asking = Transition(name="Ask requester")
    working = WorkflowStatus(name="In progress")

    assert MoveOption(working, asking, Direction.REVERSE).name == "Back to In progress"
    assert MoveOption(working, asking, Direction.FORWARD).name == "Ask requester"


# ── the owner ──


def assign_on_entry(status: WorkflowStatus, **params: Any) -> None:
    workflow_config.update_status(
        status,
        StatusPatch(actions=[ActionIn.model_validate({"action": "assign_team", "params": params})]),
    )


@pytest.mark.django_db
@pytest.mark.parametrize(("replace", "team"), [(False, "compute"), (True, "network")])
def test_a_workflow_action_replaces_an_owner_only_when_told_to(
    ticket, strict, technician_user, celery, replace, team
):
    compute = Department.objects.get(slug="compute")
    join(compute, technician_user)
    put_in(ticket, strict.review)
    Ticket.objects.filter(pk=ticket.pk).update(
        team=compute, assigned_team="compute", assigned_to=technician_user
    )
    assign_on_entry(strict.working, team="network", pick_member=True, replace_owner=replace)

    lifecycle.move(
        ticket.id, strict.working.id, actor=technician_user, force=False, expected_version=None
    )
    celery.drain()

    ticket = Ticket.objects.get(pk=ticket.pk)
    assert ticket.assigned_team == team
    assert (ticket.assigned_to == technician_user) is not replace


@pytest.mark.django_db
def test_a_team_action_still_moves_a_ticket_whose_owner_is_away(
    ticket, strict, technician_user, celery
):
    compute = Department.objects.get(slug="compute")
    technician_user.is_available = False
    technician_user.save(update_fields=["is_available"])
    join(compute, technician_user)
    put_in(ticket, strict.review)
    Ticket.objects.filter(pk=ticket.pk).update(
        team=compute, assigned_team="compute", assigned_to=technician_user
    )
    assign_on_entry(strict.working, team="network", pick_member=True)

    lifecycle.move(
        ticket.id, strict.working.id, actor=technician_user, force=False, expected_version=None
    )
    celery.drain()

    assert Ticket.objects.get(pk=ticket.pk).assigned_team == "network"


@pytest.mark.django_db
def test_the_moves_a_person_sees_carry_their_effects(ticket, strict, technician_user):
    assert not assignment.is_owned(ticket)
    put_in(ticket, strict.review)
    assign_on_entry(strict.working, team="network", pick_member=True)

    option = next(o for o in lifecycle.options(ticket) if o.status.id == strict.working.id)

    assert [e.kind for e in option.effects] == [EffectKind.OWNER]


# ── a message that could not be masked ──


@pytest.mark.django_db
def test_a_move_whose_message_is_held_does_not_happen(
    ticket, strict, technician_user, api_as, monkeypatch
):
    async def ner_fails(*a: Any, **kw: Any) -> list[str]:
        raise NERError("ner down")

    monkeypatch.setattr("apps.tickets.domain.masking.llm_ner", ner_fails)
    put_in(ticket, strict.working)

    response = api_as(technician_user).post(
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        json.dumps({"status_id": str(strict.hold.id), "reply": "Which server?"}),
        content_type="application/json",
    )

    assert (response.status_code, response.json()["code"]) == (409, "reply_held")
    assert Ticket.objects.get(pk=ticket.pk).status == strict.working.key
    held = TicketComment.objects.get(ticket=ticket)
    assert held.hidden_for_review is True
    assert held.review_items.get().queue == "mask_failed"


# ── the migration ──


@pytest.mark.django_db
def test_security_rules_keep_replacing_the_owner():
    from importlib import import_module

    from django.apps import apps

    migration = import_module("apps.lifecycle.migrations.0016_security_replaces_owner")
    status = Workflow.objects.default().statuses.first()
    security = Department.objects.get(categories__category="security")
    made = [
        WorkflowAction.objects.create(status=status, action="assign_team", params={"team": slug})
        for slug in (security.slug, "network")
    ]

    migration.keep_replacing(apps, None)

    for row in made:
        row.refresh_from_db()
    assert made[0].params.get("replace_owner") is True
    assert "replace_owner" not in made[1].params
