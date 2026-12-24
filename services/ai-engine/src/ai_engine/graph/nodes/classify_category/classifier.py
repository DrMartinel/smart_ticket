"""
The category classifier (ADR-0017), ClassifyCategoryNode's provider: Jev
answers one choice question per ticket, which of the categories core-api
sent it is (ADR-0049). Its choice is the ticket's category; the LLM proposes
none (propose.v8). One yes/no question per category then scores the extra
tags a ticket may carry beside it (ADR-0080).

The state is the masked ticket and, when the ticket has one, the title of
the KB page that answers it. Never the page's text: how to fix a problem
names other categories' parts (route tables in a WorkSpaces fix), and with
the text Jev's choice followed them (evals/HISTORY.md 2026-10-04 (5)).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

from ai_engine.core.prompts import CATEGORY_QUESTION, CATEGORY_TAG_QUESTION
from ai_engine.core.providers import clients
from ai_engine.graph.ticket import CategoryOption

# The key the question and its answer travel under. Not sent to the model.
_QUESTION_ID = "category"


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


def tag_questions(categories: Sequence[CategoryOption]) -> dict[str, dict[str, Any]]:
    """The versioned yes/no question, once per category."""
    return {
        c.slug: {
            "type": CATEGORY_TAG_QUESTION["type"],
            "instructions": CATEGORY_TAG_QUESTION["instructions"].format(tag=c.slug),
            "criteria": {"tag": c.slug, "what": c.description},
        }
        for c in categories
    }


def ticket_tags(
    choice: CategoryChoice, scores: Mapping[str, float], *, min_score: float, max_tags: int
) -> list[TagScore]:
    """The chosen category, then the other categories scored at least `min_score`, best first,
    `max_tags` in all."""
    extras = sorted(
        (TagScore(s, score) for s, score in scores.items() if s != choice.category),
        key=lambda t: (-t.score, t.slug),
    )
    kept = [t for t in extras if t.score >= min_score]
    return [TagScore(choice.category, choice.confidence), *kept][:max_tags]


def jev_state(subject: str, body: str, page_title: str | None) -> dict[str, Any]:
    """What Jev reads about a ticket."""
    state: dict[str, Any] = {"ticket": {"subject": subject, "body": body}}
    if page_title is not None:
        state["page"] = {"title": page_title}
    return state


class JevCategoryClassifier:
    """Asks Jev through `clients.jev`, no retries: a failed call fails the run,
    and core-api sends the ticket to a human as `ai_engine_unavailable`. Stateless."""

    def classify(
        self,
        *,
        subject: str,
        body: str,
        page_title: str | None,
        categories: Sequence[CategoryOption],
    ) -> CategoryChoice:
        """Raises on any failure, and on a choice that is not one of `categories`."""

        answer = clients.jev.choose(
            jev_state(subject, body, page_title), _QUESTION_ID, category_question(categories)
        )
        return CategoryChoice(answer.choice, answer.confidence)

    def score_tags(
        self,
        *,
        subject: str,
        body: str,
        page_title: str | None,
        categories: Sequence[CategoryOption],
    ) -> dict[str, float]:
        """Each category's yes/no score, from one request. Raises on any failure."""

        return clients.jev.ask_many(jev_state(subject, body, page_title), tag_questions(categories))


# --- The classifier, built once when this module is imported (no I/O) --------
# Tests swap in a fake, so they need no key.

classifier = JevCategoryClassifier()
