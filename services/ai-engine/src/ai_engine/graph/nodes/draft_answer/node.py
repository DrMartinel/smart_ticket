"""
Drafted answer — HyDE (ADR-0021): writes the documentation passage the draft
model expects would answer the ticket, for retrieval to search with.
"""

from __future__ import annotations

import json
from typing import Any

from ai_engine.core.config import settings
from ai_engine.core.prompts import DRAFT_PROMPT
from ai_engine.core.providers import clients
from ai_engine.core.providers.embeddings import embedder
from ai_engine.graph.build.node import BaseNode
from ai_engine.graph.state import TriageState

_DRAFT_SCHEMA = {
    "type": "object",
    "properties": {"draft": {"type": "string", "minLength": 1}},
    "required": ["draft"],
    "additionalProperties": False,
}


class DraftAnswerNode(BaseNode[TriageState]):
    def __call__(self, state: TriageState) -> dict[str, Any]:
        ticket = state.ticket
        earlier = ticket.earlier_turns()
        context = f"Earlier in this conversation:\n{earlier}\n\n" if earlier else ""
        result = clients.draft.complete(
            DRAFT_PROMPT,
            f"{context}Subject: {ticket.subject_masked}\n\n{ticket.body_masked}",
            schema_name="draft_answer",
            schema=_DRAFT_SCHEMA,
            temperature=settings.draft_temperature,
        )
        reply = json.loads(result.text)
        draft = str(reply.get("draft", "")).strip() if isinstance(reply, dict) else ""
        if not draft:
            raise ValueError("the drafted answer is empty")
        return {
            "draft_text": draft,
            "draft_embedding": embedder.embed(draft),
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "cost_usd": result.cost_usd,
        }


draft_answer = DraftAnswerNode()
