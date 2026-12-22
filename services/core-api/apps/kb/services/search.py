"""A knowledge-base search for the agent (ADR-0053): the query masked inline, the helpdesk's
retrieval run on it in ai-engine, and the passages of the pages that may answer returned."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from asgiref.sync import async_to_sync
from django.conf import settings

from apps.kb.models import KbArticle
from apps.kb.services.drafts import KbError, KbRefusal
from apps.tickets.domain.masking import mask_reply
from apps.tickets.domain.patterns import PIILevel
from infrastructure.ai_engine import AIEngineUnavailable, ai_engine
from infrastructure.dtos import KbSearchRequest


@dataclass(frozen=True)
class KbSearchResult:
    """A passage of a page that may answer, with Jev's score for it."""

    slug: str
    title: str
    source_url: str
    passage: str
    score: float


class KbSearch:
    """Searches the knowledge base the way the helpdesk does, opening no ticket."""

    def run(self, query: str) -> list[KbSearchResult]:
        """Jev's top passages for `query`, from authorized pages only, best first; none when
        Jev's total for the passages is under `retrieval.floor`, as for a ticket (ADR-0053)."""
        masked = async_to_sync(mask_reply)(query, settings.THRESHOLDS.masking.ner_max_share, [])
        if masked.pii_level in (PIILevel.MASK_FAILED, PIILevel.CRITICAL):
            raise KbError(422, KbRefusal.SEARCH_MASK_FAILED, "the query could not be masked")
        return self.run_masked(masked.text_masked, masked.pii_level)

    def run_masked(self, query_masked: str, pii_level: PIILevel) -> list[KbSearchResult]:
        """`run` for text that is already masked, such as a ticket's stored masked text."""
        request = KbSearchRequest(
            request_id=f"kb-search-{uuid.uuid4()}",
            query_masked=query_masked,
            pii_level=pii_level,
            retrieval_floor=settings.THRESHOLDS.retrieval_floor,
        )
        try:
            response = ai_engine.kb_search(request)
        except AIEngineUnavailable as e:
            raise KbError(424, KbRefusal.SEARCH_UNAVAILABLE, "the search did not answer") from e
        if response.stopped == "injection":
            raise KbError(422, KbRefusal.SEARCH_REFUSED, "the query looked like instructions")
        if response.stopped is not None:
            raise KbError(422, KbRefusal.SEARCH_MASK_FAILED, "the query could not be masked")
        if response.rerank_total < settings.THRESHOLDS.retrieval_floor:
            return []
        pages = {
            page.id: page
            for page in KbArticle.objects.authorized().filter(
                id__in=[hit.article_id for hit in response.hits]
            )
        }
        return [
            KbSearchResult(
                slug=pages[hit.article_id].slug,
                title=pages[hit.article_id].title,
                source_url=pages[hit.article_id].source_url,
                passage=hit.content,
                score=hit.rerank_score,
            )
            for hit in response.hits
            if hit.article_id in pages
        ]

    @staticmethod
    def answering(results: list[KbSearchResult]) -> int:
        """The passages Jev chose with the confidence an auto-reply needs
        (`retrieval.min_rerank_confidence`, ADR-0053)."""
        bar = settings.THRESHOLDS.retrieval.min_rerank_confidence
        return sum(1 for result in results if result.score >= bar)


kb_search = KbSearch()
