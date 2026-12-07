"""
The category classifier (ADR-0017), ClassifyCategoryNode's provider: Jev
answers one choice question per ticket, which of the categories core-api
sent it is (ADR-0049). Its choice is the ticket's category; the LLM proposes
none (propose.v8).

The state is the masked ticket and, when the ticket has one, the title of
the KB page that answers it. Never the page's text: how to fix a problem
names other categories' parts (route tables in a WorkSpaces fix), and with
the text Jev's choice followed them (evals/HISTORY.md 2026-10-04 (5)).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, NamedTuple

from ai_engine.core.prompts import CATEGORY_QUESTION
from ai_engine.core.providers import clients
from ai_engine.graph.ticket import CategoryOption

# The key the question and its answer travel under. Not sent to the model.
_QUESTION_ID = "category"
TAG_SCORE_THRESHOLD = 0.65
MAX_TAGS_PER_TICKET = 3


class CategoryChoice(NamedTuple):
    category: str
    confidence: float


class TagScore(NamedTuple):
    slug: str
    score: float


def category_question(categories: Sequence[CategoryOption]) -> dict[str, Any]:
    """The versioned question's instructions, with one option per category."""
    return {
        "type": CATEGORY_QUESTION["type"],
        "instructions": CATEGORY_QUESTION["instructions"],
        "criteria": {c.slug: {"what": c.description} for c in categories},
    }


def tag_noul_questions(tags: Sequence[CategoryOption]) -> dict[str, dict[str, Any]]:
    """One independent yes/no (`noul`) question per active tag for multi-label scoring."""
    return {
        t.slug: {
            "type": "noul",
            "instructions": (
                f"Does this support ticket require actionable work or handling specifically "
                f"within the `{t.slug}` tag? Score high (>= 0.65) only when `{t.slug}` has direct "
                f"actionable involvement; score low when `{t.slug}` is absent or mentioned only "
                f"incidentally. `page`, if present, is the title of the knowledge-base page that answers the ticket."
            ),
            "criteria": {
                "tag": t.slug,
                "what": t.description,
            },
        }
        for t in tags
    }


class JevCategoryClassifier:
    """One `POST /systemone` per ticket through `clients.jev`, no retries: a
    failed call fails the run, and core-api sends the ticket to a human as
    `ai_engine_unavailable`. Stateless."""

    def classify(
        self,
        *,
        subject: str,
        body: str,
        page_title: str | None,
        categories: Sequence[CategoryOption],
    ) -> CategoryChoice:
        """Raises on any failure, and on a choice that is not one of `categories`."""

        state: dict[str, Any] = {"ticket": {"subject": subject, "body": body}}
        if page_title is not None:
            state["page"] = {"title": page_title}
        answer = clients.jev.choose(state, _QUESTION_ID, category_question(categories))
        return CategoryChoice(answer.choice, answer.confidence)

    def classify_tags(
        self,
        *,
        subject: str,
        body: str,
        page_title: str | None,
        categories: Sequence[CategoryOption],
        threshold: float = TAG_SCORE_THRESHOLD,
        max_tags: int = MAX_TAGS_PER_TICKET,
    ) -> tuple[list[TagScore], dict[str, float]]:
        """Score every active tag independently (`noul`) in one `/systemone` request."""
        if not categories:
            return [], {}
        state: dict[str, Any] = {"ticket": {"subject": subject, "body": body}}
        if page_title is not None:
            state["page"] = {"title": page_title}
        scores = clients.jev.ask_many(state, tag_noul_questions(categories))
        ranked = sorted(
            (TagScore(slug, float(score)) for slug, score in scores.items()),
            key=lambda item: (-item.score, item.slug),
        )
        matched = [item for item in ranked if item.score >= threshold][:max_tags]
        return matched, scores


# --- The classifier, built once when this module is imported (no I/O) --------
# Tests swap in a fake, so they need no key.

classifier = JevCategoryClassifier()
