"""The reply draft: what it reads, which lines it keeps, its failures, and the reply sent from it
(F22, ADR-0078)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.utils import timezone

from apps.lifecycle.models import Workflow
from apps.lifecycle.tests.conftest import make_ticket
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.domain.reply_draft import (
    DraftInput,
    Piece,
    PieceKind,
    edit_distance,
    keep_draft,
)
from apps.tickets.models import (
    CommentAuthorKind,
    CommentVisibility,
    Ticket,
    TicketComment,
    TicketReplyDraft,
)
from apps.tickets.services import reply_drafts as reply_drafts_module
from apps.tickets.services.solved_before import (
    Outcome,
    Resolution,
    SolvedBeforeBand,
    SolvedBeforeResult,
    SolvedBeforeState,
    SolvedTicket,
)
from apps.kb.services.search import KbSearchResult
from infrastructure.ai_engine import AIEngineModelFailed, AIEngineUnavailable
from infrastructure.dtos import ReplyDraftLine, ReplyDraftRequest, ReplyDraftResponse

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

Lines = Sequence[tuple[str, list[str]]]


def piece(kind: PieceKind, n: int, text: str = "text") -> Piece:
    return Piece(kind=kind, id=f"{kind}-{n}", label="x", text=text, at=T0 + timedelta(minutes=n))


def sent(*thread: Piece, ticked: Sequence[Piece] = ()) -> DraftInput:
    return DraftInput.of(list(thread), list(ticked), max_items=40, head_items=3, max_chars=1500)


def answer(
    *, statements: Lines = (), questions: Lines = (), withheld: Sequence[str] = ()
) -> ReplyDraftResponse:
    def lines(pairs: Lines) -> list[ReplyDraftLine]:
        return [ReplyDraftLine(text=text, refs=refs) for text, refs in pairs]

    return ReplyDraftResponse(
        statements=lines(statements),
        questions=lines(questions),
        withheld_refs=list(withheld),
        prompt_version="reply_draft.v1",
        model="m",
    )


def kept(response: ReplyDraftResponse, record: DraftInput, max_chars: int = 400, cap: int = 5):
    return keep_draft(response, record, max_statements=cap, max_questions=cap, max_chars=max_chars)


# ── cite or drop (pure) ──


def test_a_statement_citing_nothing_is_dropped_but_a_question_need_not_cite():
    record = sent(piece("ticket", 0))
    result = kept(
        answer(statements=[("Reboot the router.", [])], questions=[("Which client?", [])]),
        record,
    )
    assert result.statements == []
    assert [q["text"] for q in result.questions] == ["Which client?"]
    assert result.dropped == 1


def test_a_statement_citing_an_unsent_or_withheld_ref_is_dropped():
    record = sent(piece("ticket", 0), piece("comment", 1), ticked=[piece("kb", 2)])
    result = kept(
        answer(
            statements=[("From KB.", ["K0"]), ("Invented.", ["K9"]), ("Injected.", ["C0"])],
            withheld=["C0"],
        ),
        record,
    )
    assert [s["text"] for s in result.statements] == ["From KB."]
    assert result.statements[0]["refs"] == [{"kind": "kb", "id": "kb-2"}]
    assert result.dropped == 2


def test_a_question_citing_an_unsent_ref_is_dropped():
    result = kept(answer(questions=[("Is it [K4]?", ["K4"])]), sent(piece("ticket", 0)))
    assert result.is_empty()


def test_a_line_the_regex_tier_flags_or_too_long_is_dropped():
    record = sent(piece("ticket", 0))
    result = kept(
        answer(
            statements=[
                ("Mail an@corp.vn.", ["T0"]),
                ("x" * 41, ["T0"]),
                ("Mail [EMAIL_1].", ["T0"]),
            ]
        ),
        record,
        max_chars=40,
    )
    assert [s["text"] for s in result.statements] == ["Mail [EMAIL_1]."]


def test_lines_beyond_the_caps_are_dropped():
    record = sent(piece("ticket", 0))
    result = kept(answer(questions=[("a?", []), ("b?", []), ("c?", [])]), record, cap=2)
    assert [q["text"] for q in result.questions] == ["a?", "b?"]
    assert result.dropped == 1


def test_a_long_thread_keeps_its_ticket_its_head_and_its_newest_then_the_ticked_sources():
    thread = [piece("comment", n) for n in range(1, 30)] + [piece("ticket", 0)]
    result = DraftInput.of(thread, [piece("cue", 99)], max_items=5, head_items=2, max_chars=3)
    assert result.truncated
    assert [i.ref for i in result.items] == ["T0", "C0", "C1", "C2", "C3", "Q0"]
    assert result.pieces["C3"].id == "comment-29"
    assert all(len(i.text) <= 3 for i in result.items)


def test_the_offered_text_is_the_statements_then_one_question_a_line():
    result = kept(
        answer(statements=[("A.", ["T0"]), ("B.", ["T0"])], questions=[("Q1?", []), ("Q2?", [])]),
        sent(piece("ticket", 0)),
    )
    assert result.text() == "A. B.\n\n- Q1?\n- Q2?"


def test_edit_distance_is_zero_when_sent_as_offered_and_one_when_nothing_is_kept():
    assert edit_distance("Try TLS 1.2.", "Try TLS 1.2.\n") == 0.0
    assert edit_distance("abc", "xyz") == 1.0
    assert 0 < edit_distance("Try TLS 1.2.", "Please try TLS 1.2.") < 1


# ── the press and its failures ──


class _Engine:
    """Answers `reply_draft` with `answer`, or raises it, and keeps every request."""

    def __init__(self, answer: ReplyDraftResponse | Exception) -> None:
        self.answer = answer
        self.requests: list[ReplyDraftRequest] = []

    def reply_draft(self, request: ReplyDraftRequest) -> ReplyDraftResponse:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def engine(monkeypatch):
    def use(response: ReplyDraftResponse | Exception) -> _Engine:
        fake = _Engine(response)
        monkeypatch.setattr(reply_drafts_module, "ai_engine", fake)
        return fake

    return use


@pytest.fixture
def kb(monkeypatch):
    """Replaces the KB search with `results`, counting calls."""

    def use(results: list[KbSearchResult] | Exception) -> list[str]:
        calls: list[str] = []

        def run_masked(self, query_masked, pii_level):
            calls.append(query_masked)
            if isinstance(results, Exception):
                raise results
            return results

        monkeypatch.setattr(reply_drafts_module.KbSearch, "run_masked", run_masked)
        return calls

    return use


GOOD = answer(
    statements=[("Your VPN drops every hour.", ["T0"])],
    questions=[("Which VPN client version do you use?", [])],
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
    comment(ticket, "Version 1.9", author_kind=CommentAuthorKind.REQUESTER.value)
    return ticket


def post(client, url: str, body: dict):
    return client.post(url, json.dumps(body), content_type="application/json")


def draft(client, ticket: Ticket, sources: Sequence[str] = (), target: str = "reply") -> dict:
    response = post(
        client,
        f"/api/tickets/{ticket.public_id}/reply-drafts",
        {"target": target, "sources": list(sources)},
    )
    assert response.status_code == 200, response.content
    return response.json()


def send(client, ticket: Ticket, body: str, draft_id: str | None) -> dict:
    response = post(
        client,
        f"/api/tickets/{ticket.public_id}/comments",
        {"body": body, "visibility": "public", "reply_draft_id": draft_id},
    )
    assert response.status_code == 200, response.content
    return response.json()


@pytest.mark.django_db
def test_an_unreachable_ai_engine_stores_a_failed_draft_and_leaves_the_ticket_alone(
    api_as, employee_user, technician_user, engine
):
    engine(AIEngineUnavailable("connect timeout"))
    ticket = threaded(employee_user)
    before = Ticket.objects.values().get(pk=ticket.pk)

    out = draft(api_as(technician_user), ticket)

    assert (out["state"], out["failure_code"], out["text"]) == (
        "failed",
        "reply_draft_unavailable",
        "",
    )
    assert TicketReplyDraft.objects.get(ticket=ticket).state == "failed"
    assert Ticket.objects.values().get(pk=ticket.pk) == before
    assert not TicketComment.objects.filter(ticket=ticket, author=technician_user).exists()


@pytest.mark.django_db
def test_a_model_failure_is_reply_draft_model_failed(
    api_as, employee_user, technician_user, engine
):
    engine(AIEngineModelFailed("502"))
    out = draft(api_as(technician_user), threaded(employee_user))
    assert out["failure_code"] == "reply_draft_model_failed"


@pytest.mark.django_db
def test_a_draft_with_nothing_kept_is_unsupported(api_as, employee_user, technician_user, engine):
    engine(answer(statements=[("Invented.", ["K9"])], questions=[("Bad [X]?", ["S7"])]))
    out = draft(api_as(technician_user), threaded(employee_user))
    assert (out["state"], out["failure_code"]) == ("failed", "reply_draft_unsupported")
    assert TicketReplyDraft.objects.get().dropped_count == 2


@pytest.mark.django_db
def test_an_unticked_source_is_never_read(
    api_as, employee_user, technician_user, engine, kb, monkeypatch
):
    fake = engine(GOOD)
    calls = kb([])
    monkeypatch.setattr(
        reply_drafts_module.solved_before,
        "for_ticket",
        lambda *a: pytest.fail("similar tickets read without a tick"),
    )

    draft(api_as(technician_user), threaded(employee_user))

    assert calls == []
    (request,) = fake.requests
    assert {i.kind for i in request.items} == {"ticket", "comment"}


@pytest.mark.django_db
def test_only_kb_passages_at_or_above_the_bar_are_sent(
    api_as, employee_user, technician_user, engine, kb, settings
):
    bar = settings.THRESHOLDS.retrieval.min_rerank_confidence
    fake = engine(GOOD)
    calls = kb(
        [
            KbSearchResult(
                slug="vpn-tls", title="VPN", source_url="u", passage="TLS 1.2", score=bar
            ),
            KbSearchResult(
                slug="low", title="Low", source_url="u", passage="LOW", score=bar - 0.01
            ),
        ]
    )
    ticket = threaded(employee_user)

    out = draft(api_as(technician_user), ticket, sources=["kb"])

    assert calls == [f"{ticket.subject_masked}\n\n{ticket.body_masked}"]
    (request,) = fake.requests
    kb_items = [i for i in request.items if i.kind == "kb"]
    assert [(i.ref, i.text) for i in kb_items] == [("K0", "TLS 1.2")]
    assert out["sources"] == [{"source": "kb", "read": 1, "code": ""}]


@pytest.mark.django_db
def test_a_failed_kb_search_still_drafts_from_the_rest(
    api_as, employee_user, technician_user, engine, kb
):
    from apps.kb.services.drafts import KbError, KbRefusal

    fake = engine(GOOD)
    kb(KbError(424, KbRefusal.SEARCH_UNAVAILABLE, "down"))

    out = draft(api_as(technician_user), threaded(employee_user), sources=["kb"])

    assert out["state"] == "ready"
    assert out["sources"] == [{"source": "kb", "read": 0, "code": "kb_unavailable"}]
    assert len(fake.requests) == 1


@pytest.mark.django_db
def test_similar_tickets_are_read_for_the_resolver_as_masked_resolutions_only(
    api_as, employee_user, technician_user, engine, monkeypatch
):
    fake = engine(GOOD)
    viewers = []
    found = SolvedTicket(
        public_id="TKT-OLD-1",
        subject_masked="OLD SUBJECT",
        pii_level="routine",
        category=None,
        team=None,
        resolved_at=T0,
        similarity=0.9,
        band=SolvedBeforeBand.VERY_CLOSE,
        resolution=Resolution(reply="Upgrade the client to 2.0.", note="Known TLS bug."),
        outcome=Outcome(reopened=True, rating=None, rated_low=False),
        helped_by_me=False,
    )

    def for_ticket(ticket, viewer):
        viewers.append(viewer)
        return SolvedBeforeResult(SolvedBeforeState.OK, [found])

    monkeypatch.setattr(reply_drafts_module.solved_before, "for_ticket", for_ticket)

    draft(api_as(technician_user), threaded(employee_user), sources=["similar"])

    assert viewers == [technician_user]
    (request,) = fake.requests
    (item,) = [i for i in request.items if i.kind == "similar"]
    assert "Upgrade the client to 2.0." in item.text and "reopened" in item.text
    assert "OLD SUBJECT" not in item.text


@pytest.mark.django_db
def test_no_embedding_for_similar_tickets_is_noted_and_the_draft_is_written(
    api_as, employee_user, technician_user, engine
):
    engine(GOOD)
    out = draft(api_as(technician_user), threaded(employee_user), sources=["similar"])
    assert out["state"] == "ready"
    assert out["sources"] == [{"source": "similar", "read": 0, "code": "no_embedding"}]


@pytest.mark.django_db
def test_a_hidden_discarded_mask_failed_or_system_comment_is_never_sent(
    api_as, employee_user, technician_user, engine
):
    fake = engine(GOOD)
    ticket = threaded(employee_user)
    comment(ticket, "HIDDEN note", hidden_for_review=True)
    comment(ticket, "DISCARDED note", discarded_at=timezone.now())
    comment(ticket, "MASKFAILED raw", pii_level=PIILevel.MASK_FAILED.value)
    comment(ticket, "SYSTEMLOG", author_kind=CommentAuthorKind.SYSTEM.value)

    draft(api_as(technician_user), ticket)

    (request,) = fake.requests
    texts = " ".join(i.text for i in request.items)
    assert "Version 1.9" in texts
    assert not any(w in texts for w in ("HIDDEN", "DISCARDED", "MASKFAILED", "SYSTEMLOG"))


@pytest.mark.django_db
def test_a_press_returns_the_text_that_fills_the_box(
    api_as, employee_user, technician_user, engine
):
    fake = engine(GOOD)
    ticket = threaded(employee_user)

    out = draft(api_as(technician_user), ticket, target="resolve")

    assert fake.requests[0].target == "resolve"
    assert out["state"] == "ready"
    assert out["text"] == "Your VPN drops every hour.\n\n- Which VPN client version do you use?"
    assert out["statements"][0]["refs"] == [{"kind": "ticket", "id": ticket.public_id}]


@pytest.mark.django_db
def test_the_flag_off_refuses_and_asks_nothing(api_as, employee_user, technician_user, engine):
    fake = engine(GOOD)
    flags_off(FlagBranch.REPLY_DRAFTING)
    ticket = threaded(employee_user)
    response = post(
        api_as(technician_user),
        f"/api/tickets/{ticket.public_id}/reply-drafts",
        {"target": "reply"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "reply_draft_off"
    assert fake.requests == []


@pytest.mark.django_db
def test_drafts_past_the_hourly_cap_are_refused(
    api_as, employee_user, technician_user, engine, settings
):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)
    for _ in range(settings.THRESHOLDS.reply_draft.max_per_person_per_hour):
        draft(client, ticket)
    response = post(client, f"/api/tickets/{ticket.public_id}/reply-drafts", {"target": "reply"})
    assert response.status_code == 429
    assert response.json()["code"] == "reply_draft_rate_limited"


@pytest.mark.django_db
def test_a_requester_cannot_ask_for_a_draft(api_as, employee_user, engine):
    fake = engine(GOOD)
    ticket = threaded(employee_user)
    response = post(
        api_as(employee_user), f"/api/tickets/{ticket.public_id}/reply-drafts", {"target": "reply"}
    )
    assert response.status_code in (403, 404)
    assert fake.requests == []


# ── the reply sent from a draft ──


@pytest.fixture
def ner_finds_nothing(monkeypatch):
    async def fake_ner(*a, **kw):
        return []

    monkeypatch.setattr("apps.tickets.domain.masking.llm_ner", fake_ner)


@pytest.mark.django_db
def test_a_held_reply_does_not_link_to_its_draft(api_as, employee_user, technician_user, engine):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)
    out = draft(client, ticket)

    held = send(client, ticket, out["text"], out["id"])

    assert TicketComment.objects.get(id=held["id"]).hidden_for_review
    assert TicketReplyDraft.objects.get(id=out["id"]).sent_comment_id is None


@pytest.mark.django_db
def test_a_reply_sent_as_offered_links_with_edit_distance_zero(
    api_as, ner_finds_nothing, employee_user, technician_user, engine
):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)
    out = draft(client, ticket)

    sent_comment = send(client, ticket, out["text"], out["id"])

    row = TicketReplyDraft.objects.get(id=out["id"])
    assert str(row.sent_comment_id) == sent_comment["id"]
    assert row.edit_distance == 0.0


@pytest.mark.django_db
def test_a_reply_sent_with_a_move_links_to_its_draft(
    api_as, ner_finds_nothing, employee_user, technician_user, engine
):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)
    out = draft(client, ticket)
    target = Workflow.objects.default().statuses.get(key="in_progress")

    response = post(
        client,
        f"/api/lifecycle/tickets/{ticket.public_id}/move",
        {"status_id": str(target.id), "reply": out["text"], "reply_draft_id": out["id"]},
    )

    assert response.status_code == 200, response.content
    row = TicketReplyDraft.objects.get(id=out["id"])
    assert row.sent_comment is not None and row.sent_comment.ticket_id == ticket.pk
    assert row.edit_distance == 0.0


@pytest.mark.django_db
def test_a_draft_links_once(api_as, ner_finds_nothing, employee_user, technician_user, engine):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)
    out = draft(client, ticket)
    first = send(client, ticket, out["text"], out["id"])
    send(client, ticket, "Something else entirely.", out["id"])
    assert str(TicketReplyDraft.objects.get(id=out["id"]).sent_comment_id) == first["id"]


@pytest.mark.django_db
def test_a_stale_or_unknown_draft_id_still_sends_the_comment(
    api_as, ner_finds_nothing, employee_user, technician_user, engine
):
    engine(GOOD)
    ticket = threaded(employee_user)
    client = api_as(technician_user)
    out = draft(client, ticket)
    TicketReplyDraft.objects.filter(id=out["id"]).update(
        created_at=timezone.now() - timedelta(days=2)
    )

    send(client, ticket, "Hello.", out["id"])
    send(client, ticket, "Hello again.", "00000000-0000-0000-0000-000000000000")

    assert TicketReplyDraft.objects.get(id=out["id"]).sent_comment_id is None


@pytest.mark.django_db
def test_another_person_s_comment_does_not_link_to_a_draft(
    api_as, ner_finds_nothing, employee_user, technician_user, manager_user, engine
):
    engine(GOOD)
    ticket = threaded(employee_user)
    out = draft(api_as(technician_user), ticket)

    send(api_as(manager_user), ticket, out["text"], out["id"])

    assert TicketReplyDraft.objects.get(id=out["id"]).sent_comment_id is None


@pytest.mark.django_db
def test_a_comment_without_a_draft_is_unchanged(
    api_as, ner_finds_nothing, employee_user, technician_user
):
    ticket = threaded(employee_user)
    out = send(api_as(technician_user), ticket, "Plain reply.", None)
    assert out["body_masked"] == "Plain reply."
    assert not TicketReplyDraft.objects.exists()


# ── boundaries ──

_CORE_API = Path(__file__).resolve().parents[3]


def test_only_the_routes_and_the_comment_link_import_the_draft_service():
    """BR-F22-01: a draft is written only by the route a press calls."""
    importers = {
        path.relative_to(_CORE_API).as_posix()
        for path in (_CORE_API / "apps").rglob("*.py")
        if "tests" not in path.parts
        and "migrations" not in path.parts
        and "tickets.services.reply_drafts" in path.read_text(encoding="utf-8")
    }
    assert importers == {"apps/tickets/views.py", "apps/tickets/services/comments.py"}


def test_the_draft_service_never_sends_a_comment():
    """ADR-0078: a person sends; the draft service stores no comment."""
    text = (_CORE_API / "apps/tickets/services/reply_drafts.py").read_text(encoding="utf-8")
    for call in (".by_staff(", "store_by_staff(", "comments.add(", "TicketComment.objects.create"):
        assert call not in text


def test_no_decision_module_reads_reply_drafts():
    """ADR-0078: the router, the pipeline, event rules and SLA clocks never reach a draft; the
    lifecycle engine only forwards a sent reply's draft id."""
    for module in (
        "apps/tickets/domain/router.py",
        "apps/tickets/services/pipeline.py",
        "apps/lifecycle/services/engine.py",
        "apps/lifecycle/services/event_rules.py",
        "apps/sla/services/clocks.py",
    ):
        text = (_CORE_API / module).read_text(encoding="utf-8")
        assert "TicketReplyDraft" not in text and "services.reply_drafts" not in text, module
