"""
What ai-engine found about one ticket, assembled by EmitSignalsNode: no
Branch, ReasonCode or trust score, since ai-engine decides and scores
nothing (ADR-0001, ADR-0003). Part of `AIRunResponse` (schemas.py); core-api
adds its own policy to make the `TrustSignals` its router reads.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class RetrievalSignals(BaseModel):
    rerank_top1: float = Field(ge=0, le=1)
    rerank_margin: float = Field(ge=0, le=1)
    docs_above_floor: int = Field(ge=0)
    # Chunks the cross-encoder scored: fused candidates plus link expansion (ADR-0018).
    pool_size: int = Field(default=0, ge=0)
    # Jev's confidence in its rerank choice (ADR-0026); 0.0: not asked.
    rerank_confidence: float = Field(default=0.0, ge=0, le=1)
    # Jev chose `none` over the shortlist: refused before the LLM (ADR-0026).
    rerank_chose_none: bool = False
    # Jev's probability that some passage fixes the ticket; the floor reads it (ADR-0026).
    rerank_total: float = Field(default=0.0, ge=0, le=1)


class TagScoreOut(BaseModel):
    slug: str
    score: float = Field(ge=0, le=1)


class ClassificationSignals(BaseModel):
    """Jev's answer to the tag scoring questions (ADR-0017 / multi-label tags).
    `category_choice` and `category_confidence` stay populated from `tags[0]`
    for backwards compatibility."""

    category_choice: str | None
    category_confidence: float = Field(ge=0, le=1)
    tags: list[TagScoreOut] = Field(default_factory=list)


class EngineSignals(BaseModel):
    """What ai-engine found about one ticket. core-api adds what it knows
    itself (the PII level, mass incidents, the agent's hand-off) to build the
    `TrustSignals` its router reads."""

    retrieval: RetrievalSignals
    classification: ClassificationSignals
    injection_detected: bool
