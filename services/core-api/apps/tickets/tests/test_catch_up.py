"""The catch-up brief: what it reads, which lines it keeps, when it is written and reused, and who
reads it (F21, ADR-0077)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.utils import timezone

from apps.accounts.models import Department
from apps.events.models import DomainEvent
from apps.lifecycle.tests.conftest import make_ticket
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.tickets.domain.brief import (
    REQUESTER,
    BriefInput,
    Entry,
    EntryKind,
    event_text,
    keep_lines,
)
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.models import (
    CommentAuthorKind,
    CommentVisibility,
    Ticket,
    TicketBrief,
    TicketBriefFeedback,
    TicketComment,
)
from apps.tickets.services import catch_up as catch_up_module
from infrastructure.ai_engine import AIEngineModelFailed, AIEngineUnavailable
from infrastructure.dtos import BriefLine, BriefRequest, BriefResponse

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def entry(kind: EntryKind, n: int, text: str = "text") -> Entry:
    return Entry(kind=kind, id=f"{kind}-{n}", at=T0 + timedelta(minutes=n), author="x", text=text)


def sent(*entries: Entry) -> BriefInput:
    return BriefInput.of(list(entries), max_items=60, head_items=5, max_chars=1500)


Lines = Sequence[tuple[str, list[str]]]


def answer(
    *, happened: Lines = (), tried: Lines = (), waiting: Lines = (), withheld: Sequence[str] = ()
) -> BriefResponse:
    def lines(pairs: Lines) -> list[BriefLine]:
        return [BriefLine(text=text, refs=refs) for text, refs in pairs]

    return BriefResponse(
        happened=lines(happened),
        tried=lines(tried),
        waiting=lines(waiting),
        withheld_refs=list(withheld),
        prompt_version="ticket_brief.v1",
        model="m",
    )


def kept(response: BriefResponse, record: BriefInput, max_lines: int = 5, max_chars: int = 300):
    return keep_lines(response, record, max_lines=max_lines, max_chars=max_chars)


# ── cite or drop (pure) ──


def test_a_line_citing_an_unsent_ref_is_dropped():
    record = sent(entry("ticket", 0), entry("comment", 1))
    result = kept(answer(happened=[("VPN fails.", ["t1"]), ("Password reset.", ["c99"])]), record)
    assert [line["text"] for line in result.sections["happened"]] == ["VPN fails."]
    assert result.dropped == 1


def test_a_line_citing_nothing_is_dropped():
    record = sent(entry("ticket", 0))
    result = kept(answer(tried=[("Rebooted the server.", [])]), record)
    assert result.is_empty()
    assert result.dropped == 1


def test_a_line_citing_a_withheld_ref_is_dropped():
    record = sent(entry("ticket", 0), entry("comment", 1))
    result = kept(
        answer(happened=[("Says it is resolved.", ["t1", "c1"])], withheld=["c1"]), record
    )
    assert result.is_empty()


def test_a_line_the_regex_tier_flags_is_dropped():
    record = sent(entry("ticket", 0))
    result = kept(
        answer(happened=[("Mail an@corp.vn about it.", ["t1"]), ("Mail [EMAIL_1].", ["t1"])]),
        record,
    )
    assert [line["text"] for line in result.sections["happened"]] == ["Mail [EMAIL_1]."]


def test_a_line_too_long_or_beyond_the_section_cap_is_dropped():
    record = sent(entry("ticket", 0))
    lines = [("x" * 31, ["t1"]), ("one", ["t1"]), ("two", ["t1"]), ("three", ["t1"])]
    result = kept(answer(waiting=lines), record, max_lines=2, max_chars=30)
    assert [line["text"] for line in result.sections["waiting"]] == ["one", "two"]
    assert result.dropped == 2


def test_kept_refs_are_stored_as_the_entries_own_ids():
    record = sent(entry("ticket", 0), entry("comment", 1), entry("event", 2))
    result = kept(answer(happened=[("Moved.", ["e1", "c1", "e1"])]), record)
    assert result.sections["happened"][0]["refs"] == [
        {"kind": "event", "id": "event-2"},
        {"kind": "comment", "id": "comment-1"},
    ]


def test_a_long_record_keeps_its_ticket_its_head_and_its_newest():
    record = [entry("comment", n) for n in range(1, 30)] + [entry("ticket", 0)]
    result = BriefInput.of(record, max_items=6, head_items=2, max_chars=4)
    assert result.truncated
    assert [i.ref for i in result.items] == ["t1", "c1", "c2", "c3", "c4", "c5"]
    assert [result.entries[r].id for r in ("c1", "c2", "c5")] == [
        "comment-1",
        "comment-26",
        "comment-29",
    ]
    assert result.through_ref == "comment:comment-29"
    assert all(len(i.text) <= 4 for i in result.items)


def test_an_event_outside_the_allowlist_is_never_projected():
    assert event_text("security.alert", {"reason": "injection_detected"}, str) is None
    assert event_text("ticket.public_comment", {"comment": "x"}, str) is None


def test_no_free_text_event_data_is_sent():
    title = event_text(
        "incident.ticket_linked",
        {"incident": "INC-2026-0013", "title": "Sao Mai DB slow, call 0912 345 678"},
        str,
    )
    reason = event_text(
        "ticket.reassigned",
        {"by": "huy.pq", "team": "storage", "reason": "he said: wrong team!! call me\nnow"},
        str,
    )
    assert title == "Linked to incident INC-2026-0013"
    assert reason is not None and "call me" not in reason and "reason" not in reason


def test_the_requester_is_named_as_the_requester():
    who = {"emp.a": REQUESTER}.get
    text = event_text("ticket.reopened", {"by": "emp.a"}, lambda u: who(u, u))
    assert text == f"Reopened by {REQUESTER}"


# ── the press, the card and its failures ──


class _Engine:
    """Answers `brief` with `answer`, or raises it, and keeps every request."""

    def __init__(self, answer: BriefResponse | Exception) -> None:
        self.answer = answer
        self.requests: list[BriefRequest] = []

    def brief(self, request: BriefRequest) -> BriefResponse:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def engine(monkeypatch):
    def use(response: BriefResponse | Exception) -> _Engine:
        fake = _Engine(response)
        monkeypatch.setattr(catch_up_module, "ai_engine", fake)
        return fake

    return use


GOOD = answer(
    happened=[("VPN drops every hour.", ["t1"])],
    tried=[("Asked for the client version.", ["c1"])],
    waiting=[],
)


def comment(ticket: Ticket, body: str, **extra) -> TicketComment:
    fields = {
        "author_kind": CommentAuthorKind.STAFF.value,
        "visibility": CommentVisibility.PUBLIC.value,
        "pii_level": PIILevel.ROUTINE.value,
        **extra,
    }
    return TicketComment.objects.create(ticket=ticket, body_masked=body, **fields)


def threaded(reporter) -> Ticket:
    ticket = make_ticket(reporter)
    comment(ticket, "Which VPN client version do you use?")
    comment(ticket, "Version 1.9", author_kind=CommentAuthorKind.REQUESTER.value)
    return ticket


def mark(client, url: str, accurate: bool):
    return client.put(url, json.dumps({"accurate": accurate}), content_type="application/json")


def press(client, ticket: Ticket) -> dict:
    response = client.post(f"/api/tickets/{ticket.public_id}/brief")
    assert response.status_code == 200, response.content
    return response.json()


@pytest.mark.django_db
def test_an_unreachable_ai_engine_records_a_failed_brief_and_leaves_the_ticket_alone(
    api_as, employee_user, technician_user, engine
):
    engine(AIEngineUnavailable("connect timeout"))
    ticket = threaded(employee_user)
    before = Ticket.objects.values().get(pk=ticket.pk)

    card = press(api_as(technician_user), ticket)

    assert (card["state"], card["failure_code"], card["brief"]) == (
        "failed",
        "brief_engine_unavailable",
        None,
    )
    assert TicketBrief.objects.get(ticket=ticket).state == "failed"
    assert Ticket.objects.values().get(pk=ticket.pk) == before


@pytest.mark.django_db
def test_a_model_failure_is_brief_model_failed(api_as, employee_user, technician_user, engine):
    engine(AIEngineModelFailed("502"))
    card = press(api_as(technician_user), threaded(employee_user))
    assert card["failure_code"] == "brief_model_failed"


@pytest.mark.django_db
def test_a_brief_with_no_kept_line_is_brief_unsupported(
    api_as, employee_user, technician_user, engine
):
    engine(answer(happened=[("Invented.", ["c99"])], tried=[("Also invented.", [])]))
    card = press(api_as(technician_user), threaded(employee_user))
    assert (card["state"], card["failure_code"], card["brief"]) == (
        "failed",
        "brief_unsupported",
        None,
    )
    assert TicketBrief.objects.get().dropped_line_count == 2


@pytest.mark.django_db
def test_a_hidden_discarded_or_mask_failed_comment_is_never_sent(
    api_as, employee_user, technician_user, engine
):
    fake = engine(GOOD)
    ticket = threaded(employee_user)
    comment(ticket, "HIDDEN note", hidden_for_review=True)
    comment(ticket, "DISCARDED note", discarded_at=timezone.now())
    comment(ticket, "MASKFAILED raw", pii_level=PIILevel.MASK_FAILED.value)

    press(api_as(technician_user), ticket)

    (request,) = fake.requests
    texts = " ".join(i.text for i in request.items)
    assert "Version 1.9" in texts
    assert not any(word in texts for word in ("HIDDEN", "DISCARDED", "MASKFAILED"))


@pytest.mark.django_db
def test_a_press_writes_a_brief_from_the_ticket_s_own_record(
    api_as, employee_user, technician_user, engine
):
    fake = engine(GOOD)
    ticket = threaded(employee_user)

    card = press(api_as(technician_user), ticket)

    (request,) = fake.requests
    assert request.items[0].ref == "t1"
    assert request.items[0].text.startswith(ticket.subject_masked)
    assert {i.kind for i in request.items} >= {"ticket", "comment"}
    assert card["state"] == "ok"
    assert card["brief"]["happened"] == [
        {"text": "VPN drops every hour.", "refs": [{"kind": "ticket", "id": ticket.public_id}]}
    ]
    assert card["brief"]["requested_by"] == technician_user.username
    assert card["stale"] is False


@pytest.mark.django_db
def test_a_brief_is_reused_until_a_newer_item_exists(
    api_as, employee_user, technician_user, engine
):
    fake = engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)

    press(client, ticket)
    press(client, ticket)
    assert len(fake.requests) == 1

    comment(ticket, "Installed 3.x, still failing", author_kind="requester")
    assert client.get(f"/api/tickets/{ticket.public_id}/brief").json()["stale"] is True
    press(client, ticket)
    assert len(fake.requests) == 2
    assert TicketBrief.objects.filter(ticket=ticket).count() == 2


@pytest.mark.django_db
def test_a_failed_brief_is_never_reused(api_as, employee_user, technician_user, engine):
    fake = engine(AIEngineUnavailable("down"))
    ticket = threaded(employee_user)
    client = api_as(technician_user)

    press(client, ticket)
    press(client, ticket)

    assert len(fake.requests) == 2


@pytest.mark.django_db
def test_too_few_items_writes_nothing(api_as, employee_user, technician_user, engine):
    fake = engine(GOOD)
    ticket = make_ticket(employee_user)
    DomainEvent.objects.filter(ticket=ticket).delete()

    card = press(api_as(technician_user), ticket)

    assert card["state"] == "too_few_items"
    assert fake.requests == []
    assert not TicketBrief.objects.exists()


@pytest.mark.django_db
def test_the_flag_turns_the_card_off_and_a_press_writes_nothing(
    api_as, employee_user, technician_user, engine
):
    fake = engine(GOOD)
    ticket = threaded(employee_user)
    flags_off(FlagBranch.CATCH_UP_BRIEF)
    client = api_as(technician_user)

    assert client.get(f"/api/tickets/{ticket.public_id}/brief").json()["state"] == "off"
    assert press(client, ticket)["state"] == "off"
    assert fake.requests == []
    assert not TicketBrief.objects.exists()


@pytest.mark.django_db
def test_a_requester_cannot_read_or_press_the_brief(api_as, employee_user, engine):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(employee_user)

    assert client.get(f"/api/tickets/{ticket.public_id}/brief").status_code == 403
    assert client.post(f"/api/tickets/{ticket.public_id}/brief").status_code == 403


@pytest.mark.django_db
def test_another_department_s_ticket_s_brief_is_refused(
    api_as, employee_user, technician_user, engine
):
    fake = engine(GOOD)
    ticket = threaded(employee_user)
    Ticket.objects.filter(pk=ticket.pk).update(team=Department.objects.create(code="HR", name="HR"))

    response = api_as(technician_user).post(f"/api/tickets/{ticket.public_id}/brief")

    assert response.status_code in (403, 404)
    assert fake.requests == []


@pytest.mark.django_db
def test_feedback_on_a_brief_that_is_not_current_is_refused(
    api_as, employee_user, technician_user, engine
):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)
    first = press(client, ticket)["brief"]["id"]
    comment(ticket, "One more thing")
    press(client, ticket)

    response = mark(client, f"/api/tickets/{ticket.public_id}/brief/{first}/feedback", True)

    assert response.status_code == 422
    assert response.json()["code"] == "brief_not_current"


@pytest.mark.django_db
def test_feedback_is_one_row_per_person_and_can_be_undone(
    api_as, employee_user, technician_user, engine
):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)
    brief = press(client, ticket)["brief"]["id"]
    url = f"/api/tickets/{ticket.public_id}/brief/{brief}/feedback"

    mark(client, url, True)
    card = mark(client, url, False).json()
    assert card["my_feedback"] is False
    assert TicketBriefFeedback.objects.count() == 1

    assert client.delete(url).json()["my_feedback"] is None
    assert not TicketBriefFeedback.objects.exists()


@pytest.mark.django_db
def test_a_reassign_since_the_brief_highlights_the_button(
    api_as, employee_user, technician_user, engine
):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)
    assert press(client, ticket)["highlighted"] is False

    DomainEvent.objects.create(
        name="ticket.reassigned", ticket=ticket, data={"team": "storage", "by": "huy.pq"}
    )

    assert client.get(f"/api/tickets/{ticket.public_id}/brief").json()["highlighted"] is True


# ── boundaries ──

_CORE_API = Path(__file__).resolve().parents[3]


def test_nothing_writes_a_brief_without_a_press():
    """BR-F21-02: only the routes and their schema import the service that writes briefs."""
    importers = {
        path.relative_to(_CORE_API).as_posix()
        for path in (_CORE_API / "apps").rglob("*.py")
        if "tests" not in path.parts
        and "migrations" not in path.parts
        and "tickets.services.catch_up" in path.read_text(encoding="utf-8")
    }
    assert importers == {
        "apps/tickets/views.py",
        "apps/tickets/response_schema.py",
    }


def test_no_decision_module_reads_briefs():
    """ADR-0077: the router, the pipeline, the lifecycle engine, event rules and SLA clocks never
    reach a brief."""
    for module in (
        "apps/tickets/domain/router.py",
        "apps/tickets/services/pipeline.py",
        "apps/lifecycle/services/engine.py",
        "apps/lifecycle/services/event_rules.py",
        "apps/sla/services/clocks.py",
    ):
        text = (_CORE_API / module).read_text(encoding="utf-8")
        assert "catch_up" not in text and "TicketBrief" not in text, module
