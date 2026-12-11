"""Similar resolved tickets beside a ticket: which are listed, what each shows, and the "This
helped" press (F20, ADR-0076)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from django.db import DatabaseError
from django.utils import timezone

from apps.accounts.models import Department
from apps.audit.models import AuditLog
from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.tests.conftest import make_ticket
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.tickets.models import (
    CommentAuthorKind,
    CommentVisibility,
    Incident,
    Ticket,
    TicketComment,
    TicketRating,
    TicketSimilarUse,
)
from apps.tickets.services.solved_before import SolvedBefore
from apps.tickets.domain.patterns import PIILevel

pytestmark = pytest.mark.django_db

MODEL = "bge-m3"


def vector(cosine: float) -> list[float]:
    """A unit vector whose cosine to the first axis is `cosine`."""
    return [cosine, math.sqrt(1 - cosine**2)] + [0.0] * 1022


def embedded(reporter, cosine: float = 1.0, model: str = MODEL) -> Ticket:
    ticket = make_ticket(reporter)
    ticket.store_embedding(vector(cosine), model)
    return ticket


def solved(reporter, cosine: float, model: str = MODEL) -> Ticket:
    ticket = embedded(reporter, cosine, model)
    lifecycle.automatic_move(ticket, "resolved")
    ticket.refresh_from_db()
    return ticket


def comment(ticket: Ticket, body: str, visibility: CommentVisibility, **extra) -> TicketComment:
    return TicketComment.objects.create(
        ticket=ticket,
        author_kind=CommentAuthorKind.STAFF.value,
        visibility=visibility.value,
        body_masked=body,
        pii_level=PIILevel.ROUTINE.value,
        **extra,
    )


def panel(client, ticket: Ticket) -> dict:
    response = client.get(f"/api/tickets/{ticket.public_id}/solved-before")
    assert response.status_code == 200
    return response.json()


def listed(client, ticket: Ticket) -> list[str]:
    return [i["public_id"] for i in panel(client, ticket)["items"]]


# ── failures and refusals ──


def test_a_ticket_with_no_embedding_says_so_not_nothing_found(
    api_as, employee_user, technician_user
):
    solved(employee_user, 0.95)
    ticket = make_ticket(employee_user)

    assert panel(api_as(technician_user), ticket) == {"state": "no_embedding", "items": []}


def test_a_failed_search_still_answers_with_its_state(
    api_as, employee_user, technician_user, monkeypatch
):
    solved(employee_user, 0.95)
    ticket = embedded(employee_user)

    def broken(*_args):
        raise DatabaseError("hnsw index unavailable")

    monkeypatch.setattr(SolvedBefore, "nearest", broken)

    assert panel(api_as(technician_user), ticket) == {"state": "search_failed", "items": []}


def test_the_flag_turns_the_panel_off(api_as, employee_user, technician_user):
    solved(employee_user, 0.95)
    ticket = embedded(employee_user)
    flags_off(FlagBranch.SOLVED_BEFORE)

    assert panel(api_as(technician_user), ticket) == {"state": "off", "items": []}


def test_a_requester_cannot_read_the_panel(api_as, employee_user):
    ticket = embedded(employee_user)

    response = api_as(employee_user).get(f"/api/tickets/{ticket.public_id}/solved-before")

    assert response.status_code == 403


def test_nothing_above_the_floor_is_none_found_not_an_error(api_as, employee_user, technician_user):
    solved(employee_user, 0.5)
    ticket = embedded(employee_user)

    assert panel(api_as(technician_user), ticket) == {"state": "none_found", "items": []}


# ── which tickets are listed ──


def test_nearest_resolved_tickets_come_first_and_open_ones_never(
    api_as, employee_user, technician_user
):
    close = solved(employee_user, 0.95)
    related = solved(employee_user, 0.80)
    embedded(employee_user, 0.99)
    ticket = embedded(employee_user)

    body = panel(api_as(technician_user), ticket)

    assert body["state"] == "ok"
    assert [i["public_id"] for i in body["items"]] == [close.public_id, related.public_id]
    assert [i["band"] for i in body["items"]] == ["very_close", "related"]


def test_a_ticket_the_viewer_cannot_read_is_never_listed(api_as, employee_user, technician_user):
    other_team = Department.objects.create(code="HR", name="HR")
    hidden = solved(employee_user, 0.95)
    Ticket.objects.filter(pk=hidden.pk).update(team=other_team)
    ticket = embedded(employee_user)

    assert hidden.public_id not in listed(api_as(technician_user), ticket)


def test_an_embedding_from_another_model_is_never_compared(api_as, employee_user, technician_user):
    solved(employee_user, 0.95, model="another-model")
    ticket = embedded(employee_user)

    assert listed(api_as(technician_user), ticket) == []


def test_the_ticket_its_duplicates_and_its_incident_are_left_out(
    api_as, employee_user, technician_user
):
    incident = Incident.objects.create(
        public_id="INC-2026-9001",
        title="VPN outage",
        category="network",
        severity="major",
        detected_by="human",
    )
    original = solved(employee_user, 0.97)
    duplicate = solved(employee_user, 0.96)
    same_incident = solved(employee_user, 0.95)
    kept = solved(employee_user, 0.90)
    ticket = embedded(employee_user)
    lifecycle.automatic_move(ticket, "resolved")
    Ticket.objects.filter(pk=ticket.pk).update(duplicate_of=original, incident=incident)
    Ticket.objects.filter(pk=duplicate.pk).update(duplicate_of=ticket)
    Ticket.objects.filter(pk=same_incident.pk).update(incident=incident)

    assert listed(api_as(technician_user), ticket) == [kept.public_id]


def test_a_ticket_whose_masking_failed_is_never_listed(api_as, employee_user, technician_user):
    unmasked = solved(employee_user, 0.95)
    Ticket.objects.filter(pk=unmasked.pk).update(pii_level=PIILevel.MASK_FAILED.value)
    ticket = embedded(employee_user)

    assert listed(api_as(technician_user), ticket) == []


# ── what each row shows ──


def test_a_hidden_or_discarded_comment_is_never_a_resolution(
    api_as, employee_user, technician_user
):
    source = embedded(employee_user, 0.95)
    comment(source, "Gửi tới [EMAIL_1]", CommentVisibility.PUBLIC)
    comment(source, "raw note", CommentVisibility.INTERNAL, hidden_for_review=True)
    comment(source, "discarded reply", CommentVisibility.PUBLIC, discarded_at=timezone.now())
    lifecycle.automatic_move(source, "resolved")
    ticket = embedded(employee_user)

    [row] = panel(api_as(technician_user), ticket)["items"]

    assert row["resolution"]["reply"] == "Gửi tới [EMAIL_1]"
    assert row["resolution"]["note"] == ""


def test_a_comment_after_the_resolution_is_not_the_resolution(
    api_as, employee_user, technician_user
):
    source = embedded(employee_user, 0.95)
    comment(source, "Reinstalled the 3.x client.", CommentVisibility.PUBLIC)
    lifecycle.automatic_move(source, "resolved")
    comment(source, "Thanks again!", CommentVisibility.PUBLIC)
    ticket = embedded(employee_user)

    [row] = panel(api_as(technician_user), ticket)["items"]

    assert row["resolution"]["reply"] == "Reinstalled the 3.x client."


def test_a_cloud_change_that_was_made_is_part_of_the_resolution(
    api_as, employee_user, technician_user
):
    source = solved(employee_user, 0.95)
    for outcome in ("done", "unknown"):
        AuditLog.objects.record(
            "infra_change",
            actor_type="human",
            ticket_id=source.id,
            payload={
                "change": "reboot",
                "target_kind": "server",
                "target_id": f"vm-{outcome}",
                "outcome": outcome,
            },
        )
    ticket = embedded(employee_user)

    [row] = panel(api_as(technician_user), ticket)["items"]

    assert row["resolution"]["cloud_changes"] == ["reboot server vm-done"]


def test_a_resolution_that_did_not_hold_is_labelled_and_keeps_its_place(
    api_as, employee_user, technician_user
):
    failed = solved(employee_user, 0.95)
    TicketRating.objects.create(ticket=failed, resolution_seq=failed.resolution_seq, score=2)
    Ticket.objects.filter(pk=failed.pk).update(reopened_count=1)
    held = solved(employee_user, 0.90)
    TicketRating.objects.create(ticket=held, resolution_seq=held.resolution_seq, score=5)
    ticket = embedded(employee_user)

    rows = panel(api_as(technician_user), ticket)["items"]

    assert [r["public_id"] for r in rows] == [failed.public_id, held.public_id]
    assert rows[0]["outcome"] == {"reopened": True, "rating": 2, "rated_low": True}
    assert rows[1]["outcome"] == {"reopened": False, "rating": 5, "rated_low": False}


# ── "This helped" ──


def test_a_press_on_a_ticket_the_panel_does_not_offer_is_refused(
    api_as, employee_user, technician_user
):
    far = solved(employee_user, 0.5)
    ticket = embedded(employee_user)

    response = api_as(technician_user).post(
        f"/api/tickets/{ticket.public_id}/solved-before/{far.public_id}/helped"
    )

    assert (response.status_code, response.json()["code"]) == (422, "solved_before_not_offered")
    assert not TicketSimilarUse.objects.exists()


def test_a_press_is_recorded_once_and_undone(api_as, employee_user, technician_user):
    source = solved(employee_user, 0.95)
    ticket = embedded(employee_user)
    client = api_as(technician_user)
    url = f"/api/tickets/{ticket.public_id}/solved-before/{source.public_id}/helped"

    assert client.post(url).json() == {"source": source.public_id, "helped": True}
    assert client.post(url).status_code == 200
    [use] = TicketSimilarUse.objects.all()
    assert (use.person, use.source, round(use.similarity, 2)) == (technician_user, source, 0.95)
    assert panel(client, ticket)["items"][0]["helped_by_me"] is True

    assert client.delete(url).json() == {"source": source.public_id, "helped": False}
    assert not TicketSimilarUse.objects.exists()


# ── the boundary ──


def test_nothing_before_handoff_reads_solved_before():
    """ADR-0076: the router and the pipeline never import the similar-ticket service."""
    tickets = Path(__file__).resolve().parents[1]
    for path in (tickets / "domain" / "router.py", tickets / "services" / "pipeline.py"):
        assert "solved_before" not in path.read_text(encoding="utf-8")
