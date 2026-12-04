"""A ticket's stage, the moves and replies review holds back, the workflow map, and a move saved
together with its fields and reply."""

from __future__ import annotations

import json
from typing import Any

import pytest

from apps.lifecycle.domain.errors import LifecycleError
from apps.lifecycle.domain.resolver import MapStep
from apps.lifecycle.domain.rules import FieldType, RuleCode
from apps.lifecycle.domain.vocabulary import (
    ActionCode,
    FailureCode,
    PipelineStatus,
    Position,
    Stage,
    Trigger,
)
from apps.lifecycle.models import CustomField, TicketFieldValue, Transition, Workflow
from apps.lifecycle.request_schema import ActionIn, FieldIn, RuleIn, TransitionPatch
from apps.lifecycle.services.config import workflow_config
from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.tests.conftest import StrictFlow, make_ticket, put_in
from apps.review.models import ReviewItem
from apps.tickets.domain.router import ReviewQueue
from apps.tickets.models import CommentVisibility, Ticket, TicketComment
from apps.tickets.services.comments import CommentError, CommentRefusal, comments

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def ner_finds_nothing(monkeypatch):
    async def fake_ner(*a: Any, **kw: Any) -> list[str]:
        return []

    monkeypatch.setattr("apps.tickets.domain.masking.llm_ner", fake_ner)


def in_review(ticket: Ticket, **kw: Any) -> ReviewItem:
    return ReviewItem.objects.create(
        ticket=ticket, **{"queue": ReviewQueue.LOW_CONFIDENCE.value, **kw}
    )


def reload(ticket: Ticket) -> Ticket:
    return Ticket.objects.get(pk=ticket.pk)


def working(ticket: Ticket, strict: StrictFlow) -> Ticket:
    return put_in(ticket, strict.working)


@pytest.fixture
def fix(strict: StrictFlow) -> CustomField:
    """A text field the move from working to done requires."""
    field = workflow_config.add_field(
        strict.workflow, FieldIn(name="Fix", field_type=FieldType.TEXTAREA)
    )
    done = Transition.objects.get(from_status=strict.working, to_status=strict.done)
    workflow_config.update_transition(
        done, TransitionPatch(rules=[RuleIn(field_id=field.id, rule=RuleCode.REQUIRED)])
    )
    return field


def move(client, ticket: Ticket, status, **body: Any):
    return client.post(
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        json.dumps({"status_id": str(status.id), **body}),
        content_type="application/json",
    )


# ── the stage ──


def test_a_ticket_still_being_triaged_is_in_review(employee_user):
    assert make_ticket(employee_user, at=PipelineStatus.NEW).stage() is Stage.REVIEW


def test_an_open_review_is_the_review_stage_whatever_the_status(ticket, strict):
    working(ticket, strict)
    item = in_review(ticket)
    assert reload(ticket).stage() is Stage.REVIEW

    item.state = "resolved"
    item.save(update_fields=["state"])

    assert reload(ticket).stage() is Stage.WORK


def test_a_held_comment_does_not_send_a_ticket_back_to_review(ticket, technician_user):
    comment = comments.system(ticket, "held")
    in_review(ticket, comment=comment, queue=ReviewQueue.MASK_FAILED.value)

    assert reload(ticket).stage() is Stage.WORK


def test_an_open_runbook_suggestion_does_not_hold_a_ticket_in_review(ticket, strict):
    working(ticket, strict)
    in_review(ticket, queue=ReviewQueue.RUNBOOK_APPROVAL.value)

    assert reload(ticket).stage() is Stage.WORK


def test_a_resolved_ticket_is_past_review(ticket, strict):
    in_review(ticket)
    lifecycle.request_move(
        working(ticket, strict).id, strict.done.id, actor=None, trigger=Trigger.ACTION
    )

    assert reload(ticket).stage() is Stage.RESOLVE


# ── what review holds back ──


def test_a_person_cannot_move_a_ticket_in_review(ticket, strict, technician_user):
    in_review(working(ticket, strict))

    with pytest.raises(LifecycleError) as e:
        lifecycle.move(
            ticket.id, strict.hold.id, actor=technician_user, force=False, expected_version=None
        )

    assert e.value.code is FailureCode.TICKET_IN_REVIEW
    assert reload(ticket).status == strict.working.key
    assert lifecycle.options(reload(ticket)) == []


def test_review_does_not_stop_the_systems_own_moves(ticket, strict):
    in_review(working(ticket, strict))

    lifecycle.request_move(ticket.id, strict.hold.id, actor=None, trigger=Trigger.ACTION)

    assert reload(ticket).status == strict.hold.key


def test_a_manager_may_still_force_a_ticket_in_review(ticket, strict, manager_user):
    in_review(working(ticket, strict))

    lifecycle.move(ticket.id, strict.hold.id, actor=manager_user, force=True, expected_version=None)

    assert reload(ticket).status == strict.hold.key


def test_a_public_reply_waits_for_review_and_a_staff_note_does_not(ticket, technician_user):
    in_review(ticket)

    def write(visibility: CommentVisibility) -> TicketComment:
        return comments.by_staff(
            reload(ticket),
            technician_user,
            "Looking into it.",
            visibility=visibility,
            move_to_waiting=False,
            expected_version=None,
        )

    with pytest.raises(CommentError) as e:
        write(CommentVisibility.PUBLIC)
    assert e.value.code == CommentRefusal.TICKET_IN_REVIEW
    assert not ticket.comments.exists()

    assert write(CommentVisibility.INTERNAL).body_masked == "Looking into it."


# ── a move with its fields and reply ──


def test_a_refused_move_saves_neither_its_fields_nor_its_reply(
    api_as, ticket, strict, fix, technician_user
):
    other = workflow_config.add_field(
        strict.workflow, FieldIn(name="Other", field_type=FieldType.TEXT)
    )
    working(ticket, strict)

    response = move(
        api_as(technician_user),
        ticket,
        strict.done,
        values={str(other.id): "x"},
        reply="It is fixed.",
    )

    assert response.status_code == 422
    assert response.json()["code"] == "rule_violation"
    assert response.json()["details"][0]["field_id"] == str(fix.id)
    assert not TicketFieldValue.objects.filter(ticket=ticket).exists()
    assert not ticket.comments.exists()
    assert reload(ticket).status == strict.working.key


def test_a_stale_version_saves_nothing(api_as, ticket, strict, fix, technician_user):
    working(ticket, strict)

    response = move(
        api_as(technician_user),
        ticket,
        strict.done,
        values={str(fix.id): "x"},
        reply="It is fixed.",
        expected_version=99,
    )

    assert response.json()["code"] == "version_conflict"
    assert not TicketFieldValue.objects.filter(ticket=ticket).exists()
    assert not ticket.comments.exists()


def test_a_move_saves_its_fields_and_reply_together(api_as, ticket, strict, fix, technician_user):
    working(ticket, strict)

    response = move(
        api_as(technician_user),
        ticket,
        strict.done,
        values={str(fix.id): "Cleared old logs"},
        reply="It is fixed.",
    )

    assert response.status_code == 200
    assert reload(ticket).status == strict.done.key
    assert TicketFieldValue.objects.get(ticket=ticket, field=fix).value == "Cleared old logs"
    reply = ticket.comments.get()
    assert (reply.body_masked, reply.visibility, reply.author) == (
        "It is fixed.",
        "public",
        technician_user,
    )


def test_a_moves_fields_and_reply_are_masked_with_their_own_placeholders(
    api_as, ticket, strict, fix, technician_user
):
    working(ticket, strict)

    move(
        api_as(technician_user),
        ticket,
        strict.done,
        values={str(fix.id): "Wrote to a@example.com"},
        reply="Write to b@example.com",
    )

    assert TicketFieldValue.objects.get(ticket=ticket, field=fix).value == "Wrote to [EMAIL_1]"
    assert ticket.comments.get().body_masked == "Write to [EMAIL_2]"
    assert set(reload(ticket).pii_map) == {"[EMAIL_1]", "[EMAIL_2]"}


@pytest.mark.parametrize("extra", ["values", "reply"])
def test_a_move_takes_no_fields_or_reply_from_someone_who_may_not_write_them(
    api_as, ticket, strict, fix, technician_user, monkeypatch, extra
):
    from apps.accounts.domain.access import Access
    from apps.accounts.domain.catalog import Permission

    working(ticket, strict)
    sent: dict[str, dict[str, Any]] = {
        "values": {"values": {str(fix.id): "x"}},
        "reply": {"reply": "x"},
    }
    denied = {"values": Permission.TICKETS_FIELDS_WRITE, "reply": Permission.TICKETS_COMMENT}
    covers = Access.covers_ticket
    monkeypatch.setattr(
        Access,
        "covers_ticket",
        lambda self, p, t: p is not denied[extra] and covers(self, p, t),
    )

    response = move(
        api_as(technician_user),
        ticket,
        strict.hold,
        **sent[extra],
    )

    assert response.status_code == 403
    assert reload(ticket).status == strict.working.key
    assert not TicketFieldValue.objects.filter(ticket=ticket).exists()
    assert not ticket.comments.exists()


def test_a_reply_is_refused_with_a_move_that_has_steps_to_finish_first(
    api_as, ticket, strict, fix, technician_user, celery
):
    workflow_config.update_transition(
        strict.working.outgoing.get(to_status=strict.done),
        TransitionPatch(
            actions=[
                ActionIn(
                    action=ActionCode.TRIGGER_N8N,
                    params={"webhook_url": "http://localhost/n8n"},
                    position=Position.BEFORE,
                )
            ]
        ),
    )
    working(ticket, strict)
    client = api_as(technician_user)
    waits = {
        o["status"]["key"]: o["waits"]
        for o in client.get(f"/api/lifecycle/tickets/{ticket.public_id}/transitions").json()
    }
    assert waits == {strict.hold.key: False, strict.done.key: True}

    values = {str(fix.id): "Cleared old logs"}
    response = move(client, ticket, strict.done, values=values, reply="It is fixed.")

    assert response.status_code == 409
    assert response.json()["code"] == "move_not_done"
    assert not ticket.comments.exists()
    assert not TicketFieldValue.objects.filter(ticket=ticket).exists()
    assert not ticket.transfers.open().exists()
    assert reload(ticket).status == strict.working.key


# ── what the page is told about the moves ──


def test_a_move_lists_the_fields_it_needs_before_it_is_tried(
    api_as, ticket, strict, fix, technician_user
):
    working(ticket, strict)
    url = f"/api/lifecycle/tickets/{ticket.public_id}/transitions"

    def needs() -> dict[str, list[Any]]:
        return {o["status"]["key"]: o["needs"] for o in api_as(technician_user).get(url).json()}

    assert needs() == {
        strict.hold.key: [],
        strict.done.key: [
            {"field_id": str(fix.id), "rule": "required", "params": {}, "is_met": False}
        ],
    }

    TicketFieldValue.objects.create(ticket=ticket, field=fix, value="Cleared old logs")

    assert needs()[strict.done.key][0]["is_met"] is True


def test_the_usual_move_goes_forward_and_comes_back_from_a_side_status(ticket, strict):
    def usual() -> str:
        return next(o.status.key for o in lifecycle.options(reload(ticket)) if o.is_usual)

    put_in(ticket, strict.review)
    assert usual() == strict.working.key
    put_in(ticket, strict.working)
    assert usual() == strict.done.key
    put_in(ticket, strict.hold)
    assert usual() == strict.working.key


def test_the_map_branches_side_statuses_off_the_main_line(api_as, ticket, strict, technician_user):
    put_in(ticket, strict.hold)

    body = api_as(technician_user).get(f"/api/lifecycle/tickets/{ticket.public_id}").json()

    assert [(step["status"]["key"], [s["key"] for s in step["side"]]) for step in body["map"]] == [
        (strict.working.key, [strict.hold.key]),
        (strict.done.key, []),
    ]


def test_every_seeded_workflow_shows_every_status_a_ticket_is_worked_in(ticket):
    for workflow in Workflow.objects.all():
        shown: list[MapStep] = lifecycle.map_of(put_in(ticket, workflow.statuses.all()[0]))
        keys = [s.key for step in shown for s in [step.status, *step.side]]
        worked = {
            s.key for s in workflow.statuses.all() if not s.is_pipeline and not s.is_completed
        }

        assert worked <= set(keys), workflow.name
        assert len(keys) == len(set(keys)), workflow.name
        assert shown[-1].status.is_completed, workflow.name


def test_one_move_is_usual_wherever_a_person_may_move_a_ticket(ticket):
    for workflow in Workflow.objects.all():
        for status in workflow.statuses.all():
            options = lifecycle.options(put_in(reload(ticket), status))

            assert sum(o.is_usual for o in options) == (1 if options else 0), (
                workflow.name,
                status.key,
            )


def test_the_ticket_page_is_told_the_stage(api_as, ticket, technician_user):
    in_review(ticket)

    body = api_as(technician_user).get(f"/api/tickets/{ticket.public_id}/detail").json()

    assert body["stage"] == "review"
    assert body["review"]["queue"] == ReviewQueue.LOW_CONFIDENCE.value
