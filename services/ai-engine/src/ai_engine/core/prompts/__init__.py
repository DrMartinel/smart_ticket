"""
Every prompt ai-engine sends, loaded once at import (spec §12.3: versioned
and eval-gated like code). Each `*_PROMPT_VERSION` setting selects the file
that runs, and modules import the constants below. A missing or malformed
file fails the boot, not the first ticket.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ai_engine.core.config import settings

PROMPT_DIR = Path(__file__).resolve().parent


def load_system_prompt(version: str) -> str:
    """Resolve a prompt version ("classify.v3") to core/prompts/classify.v3.md,
    without the file's leading `<!-- ... -->` changelog.

    The changelog is for people reading the file. Sent with the prompt, it
    cost every classify call ~875 tokens of version history (v7) inside a
    4096-token context, where long KB chunks already push some calls over
    (evals/HISTORY.md 2026-10-04 (4)). Only a comment that opens the file is
    removed: the instructions themselves are never touched."""

    check_version(version)
    text = (PROMPT_DIR / f"{version}.md").read_text()
    if text.startswith("<!--"):
        end = text.find("-->")
        if end == -1:
            raise ValueError(f"prompt {version!r} opens a comment it never closes")
        text = text[end + len("-->") :].lstrip()
    return text


_ACTIONS = ("call_tool", "reply", "hand_off")
_SECTION = re.compile(r"^<!-- for: (call_tool|reply|hand_off) -->\n", re.MULTILINE)


def by_action(text: str) -> dict[str, str]:
    """The system prompt each decided action gets: the part before the first
    `<!-- for: ... -->` marker, then that action's section; the whole text for every action when
    it has no markers (ADR-0054 decision 8)."""
    shared, *rest = _SECTION.split(text)
    if not rest:
        return dict.fromkeys(_ACTIONS, text)
    sections = dict(zip(rest[0::2], rest[1::2], strict=True))
    if missing := [a for a in _ACTIONS if a not in sections]:
        raise ValueError(f"the writer prompt has no section for {', '.join(missing)}")
    return {a: f"{shared.rstrip()}\n\n{sections[a].strip()}\n" for a in _ACTIONS}


def load_question(version: str) -> dict[str, Any]:
    """Resolve a question version ("category.v1") to
    core/prompts/category.v1.json: a TypeSafe question object."""

    check_version(version)
    question = json.loads((PROMPT_DIR / f"{version}.json").read_text())
    if not isinstance(question, dict) or not question.get("instructions"):
        raise ValueError(f"question {version!r} has no instructions")
    return question


def check_version(version: str) -> None:
    if "/" in version or "\\" in version or ".." in version:
        # Pre-emptive: AIRunRequest.prompt_version is caller-supplied. If
        # per-request prompt selection ever lands, it must not be able to
        # read arbitrary files off disk.
        raise ValueError(f"invalid prompt version: {version!r}")


# --- The prompts --------------------------------------------------------------

# InferNode's system prompt: the LLM proposes what to do with the ticket.
PROPOSE_PROMPT = load_system_prompt(settings.prompt_version)
# Tier-2 PII NER's system prompt (ADR-0012).
PII_NER_PROMPT = load_system_prompt(settings.pii_ner_prompt_version)
# DraftAnswerNode's system prompt: the passage that steers retrieval (ADR-0021).
DRAFT_PROMPT = load_system_prompt(settings.draft_prompt_version)
# The choice question Jev answers once per ticket over the shortlist (ADR-0026).
RERANK_QUESTION = load_question(settings.rerank_prompt_version)
# The instructions of the choice question Jev answers once per ticket: its
# category (ADR-0017); the options are the categories core-api sends (ADR-0049).
CATEGORY_QUESTION = load_question(settings.category_question_version)
# The yes/no question Jev answers per category for a ticket's extra tags (ADR-0080).
CATEGORY_TAG_QUESTION = load_question(settings.category_tag_question_version)
# ChooseActionNode's system prompt: the F15 agent picks a tool or replies.
AGENT_PROMPT = load_system_prompt(settings.agent_prompt_version)
# Under AGENT_DECIDER=jev, the choice question Jev answers per step, and the agent
# model's system prompt for writing the action Jev chose (ADR-0052).
AGENT_DECIDE_QUESTION = load_question(settings.agent_decide_question_version)
AGENT_WRITE_PROMPTS = by_action(load_system_prompt(settings.agent_write_prompt_version))
# The prompt that drafts an offered ticket the turn did not draft (ADR-0073).
TICKET_DRAFT_PROMPT = load_system_prompt(settings.ticket_draft_prompt_version)

TICKET_BRIEF_PROMPT = load_system_prompt(settings.brief_prompt_version)
REPLY_DRAFT_PROMPT = load_system_prompt(settings.reply_draft_prompt_version)
PLAN_DRAFT_PROMPT = load_system_prompt(settings.plan_draft_prompt_version)
# Reflective tag-description refiner for POST /v1/optimize-category-description.
TAG_REFINE_PROMPT = load_system_prompt("tag_refine.v1")
# Synthetic seed ticket generator for POST /v1/generate-category-seeds.
TAG_SEEDS_PROMPT = load_system_prompt("tag_seeds.v1")
# Independent QA critic for reviewing generated synthetic tickets.
TAG_SEEDS_REVIEW_PROMPT = load_system_prompt("tag_seeds_review.v1")
# Backwards-compatible aliases.
CATEGORY_REFINE_PROMPT = TAG_REFINE_PROMPT
CATEGORY_SEEDS_PROMPT = TAG_SEEDS_PROMPT
CATEGORY_SEEDS_REVIEW_PROMPT = TAG_SEEDS_REVIEW_PROMPT
