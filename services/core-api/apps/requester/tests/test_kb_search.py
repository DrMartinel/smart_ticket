"""`POST /api/requester/kb/search` (ADR-0053): the query masked before it leaves core-api, the
search refused on a guard or an unreachable ai-engine, only authorized pages returned, and
nothing written."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from apps.accounts.models import User
from apps.agent.testing import as_agent
from apps.kb.models import KbArticle, text_sha256
from apps.kb.services import search as search_module
from apps.kb.services.search import KbSearchResult
from apps.review.models import ReviewItem
from apps.tickets.domain.masking import MaskedReply
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.models import RoutingDecision, Ticket
from infrastructure.ai_engine import AIEngineUnavailable
from infrastructure.dtos import KbSearchHit, KbSearchRequest, KbSearchResponse

pytestmark = pytest.mark.django_db

SEARCH = "/api/requester/kb/search"


def page(slug: str, *, authorized: bool = True, active: bool = True) -> KbArticle:
    approver = User.objects.get_or_create(username="kb-approver", defaults={"role": "manager"})[0]
    title, body = f"Page {slug}", f"How to deal with {slug}."
    return KbArticle.objects.create(
        slug=slug,
        title=title,
        body=body,
        category="other",
        risk_tier="low",
        is_active=active,
        auto_reply_allowed=authorized,
        approved_text_sha256=text_sha256(title, body) if authorized else None,
        approved_by=approver if authorized else None,
    )


class FakeSearch:
    """Answers `kb_search` with the hits given, or raises; records what it was sent."""

    def __init__(self, *pages: KbArticle, error: Exception | None = None, **extra: Any) -> None:
        self.pages, self.error = pages, error
        self.extra = {"rerank_total": 1.0, **extra}
        self.sent: list[KbSearchRequest] = []

    def __call__(self, request: KbSearchRequest) -> KbSearchResponse:
        self.sent.append(request)
        if self.error is not None:
            raise self.error
        hits = [
            KbSearchHit(
                chunk_id=uuid.uuid4(),
                article_id=p.id,
                kb_slug=p.slug,
                content=f"passage of {p.slug}",
                rerank_score=(9 - n) / 10,
            )
            for n, p in enumerate(self.pages)
        ]
        return KbSearchResponse(request_id=request.request_id, hits=hits, **self.extra)


@pytest.fixture
def masked(monkeypatch):
    def use(level: PIILevel = PIILevel.ROUTINE, text: str = "printer will not print"):
        async def mask(text_in, ner_max_share, taken):
            return MaskedReply(text_masked=text, pii_level=level, placeholder_map={})

        monkeypatch.setattr(search_module, "mask_reply", mask)

    return use


@pytest.fixture
def engine(monkeypatch):
    def use(fake: FakeSearch) -> FakeSearch:
        monkeypatch.setattr(search_module.ai_engine, "kb_search", fake)
        return fake

    return use


def test_a_query_whose_masking_failed_never_reaches_ai_engine(
    api_as, employee_user, masked, engine
):
    masked(PIILevel.MASK_FAILED)
    fake = engine(FakeSearch(page("a")))

    reply = api_as(employee_user).post(SEARCH, {"query": "printer"}, "application/json")

    assert (reply.status_code, reply.json()["code"]) == (422, "kb_search_mask_failed")
    assert fake.sent == []


def test_an_injected_query_is_refused(api_as, employee_user, masked, engine):
    masked()
    engine(FakeSearch(page("a"), stopped="injection"))

    reply = api_as(employee_user).post(SEARCH, {"query": "printer"}, "application/json")

    assert (reply.status_code, reply.json()["code"]) == (422, "kb_search_refused")


def test_an_unreachable_ai_engine_answers_424(api_as, employee_user, masked, engine):
    masked()
    engine(FakeSearch(error=AIEngineUnavailable("down")))

    reply = api_as(employee_user).post(SEARCH, {"query": "printer"}, "application/json")

    assert (reply.status_code, reply.json()["code"]) == (424, "kb_search_unavailable")


def test_only_authorized_active_pages_are_returned_in_jev_s_order(
    api_as, employee_user, masked, engine
):
    masked(text="printer [EMAIL_1]")
    fake = engine(
        FakeSearch(page("a"), page("draft", authorized=False), page("old", active=False), page("b"))
    )

    reply = api_as(employee_user).post(SEARCH, {"query": "printer"}, "application/json")

    assert reply.status_code == 200
    assert [(h["slug"], h["score"]) for h in reply.json()] == [("a", 0.9), ("b", 0.6)]
    assert fake.sent[0].query_masked == "printer [EMAIL_1]"


def test_a_search_records_no_ticket_review_item_or_routing_decision(
    api_as, employee_user, masked, engine
):
    masked()
    engine(FakeSearch(page("a")))

    api_as(employee_user).post(SEARCH, {"query": "printer"}, "application/json")

    assert (Ticket.objects.count(), ReviewItem.objects.count()) == (0, 0)
    assert RoutingDecision.objects.count() == 0


def test_the_agent_may_search_as_a_read(employee_user, masked, engine):
    masked()
    engine(FakeSearch(page("a")))
    client = as_agent(employee_user, tool="search_knowledge")

    reply = client.post(SEARCH, {"query": "printer"}, "application/json")

    assert reply.status_code == 200


def test_passages_jev_totals_under_the_retrieval_floor_are_not_returned(
    api_as, employee_user, masked, engine, settings
):
    masked()
    engine(FakeSearch(page("a"), rerank_total=settings.THRESHOLDS.retrieval_floor - 0.01))

    reply = api_as(employee_user).post(SEARCH, {"query": "printer"}, "application/json")

    assert reply.status_code == 200 and reply.json() == []


def test_only_passages_at_the_auto_reply_bar_count_as_answering(settings):
    bar = settings.THRESHOLDS.retrieval.min_rerank_confidence
    results = [
        KbSearchResult(slug=s, title=s, source_url="", passage="", score=score)
        for s, score in (("a", bar), ("b", bar - 0.01), ("c", 0.1))
    ]

    assert search_module.KbSearch.answering(results) == 1
