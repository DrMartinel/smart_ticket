"""
Trust Scorer — spec §7. Deliberately in core-api, not ai-engine, so the
LLM has zero influence over the score used to judge its own output
(ADR-0003, ADR-0004).

`FEATURES` holds no `llm_self_confidence`, on purpose (ADR-0003).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import TypedDict

from django.conf import settings

from infrastructure.dtos import TrustSignals


class TrustScore(BaseModel):
    value: float = Field(ge=0, le=1)
    model_version: str  # e.g. "logreg-v2-2026-07"
    contributions: dict[str, float] = Field(default_factory=dict)  # UI explainability


FEATURES = [
    "rerank_top1",
    "rerank_margin",
    "rerank_total",
]
# CHÚ Ý: llm_self_confidence is NOT in this list. On purpose. See ADR-0003.

_MODEL_PATH = Path(settings.BASE_DIR) / "config" / "trust_model_v0.json"


class TrustModel(TypedDict):
    model_version: str
    intercept: float
    weights: dict[str, float]


@lru_cache(maxsize=1)
def _load_model() -> TrustModel:
    # encoding is explicit for the same reason as load_thresholds() in
    # config/settings/base.py: without it Python uses the locale default
    # (cp1252 on Windows) and JSON is UTF-8 by spec. Today this file's
    # non-ASCII sits only in its `_comment`, so the mojibake is invisible —
    # but fit_trust_score.py regenerates it, and one Vietnamese character
    # would turn a silent corruption into a boot failure.
    with open(_MODEL_PATH, encoding="utf-8") as f:
        return json.load(f)


def extract_features(signals: TrustSignals) -> dict[str, float]:
    r = signals.retrieval
    return {
        "rerank_top1": r.rerank_top1,
        "rerank_margin": r.rerank_margin,
        "rerank_total": r.rerank_total,
    }


def _sigmoid(z: float) -> float:
    if z >= 0:
        ez = math.exp(-z)
        return 1.0 / (1.0 + ez)
    ez = math.exp(z)
    return ez / (1.0 + ez)


def score(signals: TrustSignals) -> TrustScore:
    model = _load_model()
    x = extract_features(signals)

    z = model["intercept"]
    contributions: dict[str, float] = {}
    for feat in FEATURES:
        w = model["weights"][feat]
        contribution = w * x[feat]
        z += contribution
        contributions[feat] = round(contribution, 4)

    p = _sigmoid(z)

    return TrustScore(
        value=round(p, 4),
        model_version=model["model_version"],
        contributions=contributions,
    )
