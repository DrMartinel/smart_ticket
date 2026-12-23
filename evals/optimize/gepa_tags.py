"""Offline full-taxonomy `dspy.GEPA` joint border-tuning for multi-label tag descriptions."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import dspy
import yaml
from pydantic import BaseModel, ConfigDict, Field

from ai_engine.core.providers import clients
from ai_engine.graph.nodes.classify_category.classifier import (
    tag_questions,
)
from ai_engine.graph.ticket import CategoryOption
from optimize.optimizer import build_proposer_lm

_CLASSIFICATION = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "services/core-api/config/thresholds.yaml").read_text()
)["classification"]
TAG_SCORE_THRESHOLD: float = _CLASSIFICATION["min_tag_score"]
MAX_TAGS_PER_TICKET: int = _CLASSIFICATION["max_tags"]

TagScoreFn = Callable[[str, str, str | None, Sequence[CategoryOption]], dict[str, float]]


class MultiLabelTagCase(BaseModel):
    """One labeled ticket case for offline joint multi-label border optimization."""

    model_config = ConfigDict(frozen=True)

    id: str
    subject: str
    body: str
    tags: list[str] = Field(min_length=1)
    page_title: str | None = None

    @property
    def primary_tag(self) -> str:
        return self.tags[0]


def load_multilabel_cases(path: Path) -> list[MultiLabelTagCase]:
    """Load golden cases (supports either `truth.tags` list or legacy `truth.category`)."""
    cases: list[MultiLabelTagCase] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        truth = row.get("truth") or {}
        tags_raw = row.get("tags_truth") or truth.get("tags")
        if isinstance(tags_raw, list) and tags_raw:
            tags = [str(t).strip() for t in tags_raw if str(t).strip()]
        elif truth.get("category"):
            tags = [str(truth["category"]).strip()]
        else:
            continue
        if not tags:
            continue
        cases.append(
            MultiLabelTagCase(
                id=str(row["id"]),
                subject=str(row["subject"]),
                body=str(row["body"]),
                tags=list(dict.fromkeys(tags)),
                page_title=row.get("page_title"),
            )
        )
    return cases


def default_tag_score_fn(
    subject: str,
    body: str,
    page_title: str | None,
    tags: Sequence[CategoryOption],
) -> dict[str, float]:
    """Score every active tag independently in a single Jev `/systemone` `noul` request."""
    state: dict[str, Any] = {"ticket": {"subject": subject, "body": body}}
    if page_title is not None:
        state["page"] = {"title": page_title}
    return clients.jev.ask_many(state, tag_questions(tags))


class _TagRuleSignature(dspy.Signature):
    """Placeholder signature whose `instructions` stores one tag's 'What it covers' description."""

    ticket_text: str = dspy.InputField(desc="Masked ticket subject and body.")
    decision: str = dspy.OutputField(desc="Tag relevance note.")


class TaxonomyTagger(dspy.Module):
    """DSPy Module holding one named `dspy.Predict` per tag so `dspy.GEPA` can co-edit all tag
    descriptions simultaneously while scoring tickets with Jev `noul`."""

    def __init__(
        self,
        initial_tags: Sequence[CategoryOption],
        *,
        score_fn: TagScoreFn = default_tag_score_fn,
        threshold: float = TAG_SCORE_THRESHOLD,
        max_tags: int = MAX_TAGS_PER_TICKET,
    ) -> None:
        super().__init__()
        self._score_fn = score_fn
        self._threshold = threshold
        self._max_tags = max_tags
        self._slugs = [t.slug for t in sorted(initial_tags, key=lambda c: c.slug)]
        for opt in sorted(initial_tags, key=lambda c: c.slug):
            sig = _TagRuleSignature.with_instructions(opt.description)
            setattr(self, f"tag_{opt.slug}", dspy.Predict(sig))

    def current_options(self) -> list[CategoryOption]:
        return [
            CategoryOption(
                slug=slug,
                description=getattr(self, f"tag_{slug}").signature.instructions.strip(),
            )
            for slug in self._slugs
        ]

    def forward(
        self,
        subject: str,
        body: str,
        page_title: str | None = None,
    ) -> dspy.Prediction:
        options = self.current_options()
        scores = self._score_fn(subject, body, page_title, options)
        ranked = sorted(
            ((slug, float(scores.get(slug, 0.0))) for slug in self._slugs),
            key=lambda item: (-item[1], item[0]),
        )
        matched = [slug for slug, score in ranked if score >= self._threshold][: self._max_tags]
        return dspy.Prediction(
            scores=scores,
            predicted_tags=matched,
            primary_tag=matched[0] if matched else None,
        )


def make_gepa_border_metric(
    *,
    max_description_chars: int = 1000,
    border_overlap_penalty: float = 0.25,
    primary_bonus: float = 0.10,
):
    """Build a `GEPAFeedbackMetric` combining multi-label F1, primary-tag ranking, and a
    sharp-border penalty when single-tag tickets fire multiple tags."""

    def metric(
        gold: dspy.Example,
        pred: dspy.Prediction,
        trace: Any = None,
        pred_name: str | None = None,
        pred_trace: Any = None,
        program_trace: Any = None,
    ) -> dspy.Prediction:
        truth_tags: list[str] = list(gold.tags)
        truth_set = set(truth_tags)
        pred_tags: list[str] = list(getattr(pred, "predicted_tags", []) or [])
        pred_set = set(pred_tags)
        scores: dict[str, float] = dict(getattr(pred, "scores", {}) or {})

        tp = len(truth_set & pred_set)
        fp = len(pred_set - truth_set)
        fn = len(truth_set - pred_set)
        denom = 2 * tp + fp + fn
        f1 = (2 * tp / denom) if denom else 1.0

        primary_ok = 1.0 if (pred_tags and pred_tags[0] == truth_tags[0]) else 0.0
        border_overlap = len(truth_set) == 1 and len(pred_tags) >= 2
        score = max(
            0.0,
            min(
                1.0,
                (1.0 - primary_bonus) * f1
                + primary_bonus * primary_ok
                - (border_overlap_penalty if border_overlap else 0.0),
            ),
        )

        target_slug = (
            pred_name.removeprefix("tag_") if pred_name and pred_name.startswith("tag_") else None
        )
        feedback_parts = [
            f"truth={truth_tags}, predicted={pred_tags}, f1={f1:.2f}, primary_ok={bool(primary_ok)}"
        ]
        if border_overlap:
            feedback_parts.append(
                f"BORDER_OVERLAP: single-tag ticket {truth_tags[0]!r} fired multiple tags {pred_tags}."
            )
        if target_slug:
            p_val = float(scores.get(target_slug, 0.0))
            if target_slug in (pred_set - truth_set):
                feedback_parts.append(
                    f"`{target_slug}` FALSE POSITIVE (score={p_val:.2f}) on ticket belonging to {truth_tags}; "
                    f"add an incidental-mention exclusion or tighten actionable involvement."
                )
            elif target_slug in (truth_set - pred_set):
                feedback_parts.append(
                    f"`{target_slug}` FALSE NEGATIVE (score={p_val:.2f}) on ticket requiring `{target_slug}`; "
                    f"clarify actionable symptoms/services."
                )
            elif target_slug == truth_tags[0] and pred_tags and pred_tags[0] != target_slug:
                feedback_parts.append(
                    f"`{target_slug}` ranked behind {pred_tags[0]!r} ({p_val:.2f} vs {scores.get(pred_tags[0], 0.0):.2f}) as primary tag."
                )
            else:
                feedback_parts.append(
                    f"`{target_slug}` behaved accurately (score={p_val:.2f}); keep <= {max_description_chars} chars, plain prose."
                )

        return dspy.Prediction(score=score, feedback=" ".join(feedback_parts))

    return metric


def evaluate_taxonomy(
    options: Sequence[CategoryOption],
    cases: Sequence[MultiLabelTagCase],
    *,
    score_fn: TagScoreFn = default_tag_score_fn,
    threshold: float = TAG_SCORE_THRESHOLD,
    max_tags: int = MAX_TAGS_PER_TICKET,
) -> dict[str, Any]:
    """Evaluate a full taxonomy on `cases` and return micro/macro F1, primary accuracy, and border overlaps."""
    tp: dict[str, int] = defaultdict(int)
    fp: dict[str, int] = defaultdict(int)
    fn: dict[str, int] = defaultdict(int)
    support: dict[str, int] = defaultdict(int)
    border_overlap_count = 0
    border_pairs: dict[str, int] = defaultdict(int)
    primary_hits = 0

    for case in cases:
        scores = score_fn(case.subject, case.body, case.page_title, options)
        ranked = sorted(scores.items(), key=lambda x: (-float(x[1]), x[0]))
        pred_tags = [slug for slug, s in ranked if float(s) >= threshold][:max_tags]
        truth_set = set(case.tags)
        pred_set = set(pred_tags)

        for s in truth_set:
            support[s] += 1
        for s in truth_set & pred_set:
            tp[s] += 1
        for s in pred_set - truth_set:
            fp[s] += 1
        for s in truth_set - pred_set:
            fn[s] += 1
        if pred_tags and pred_tags[0] == case.primary_tag:
            primary_hits += 1
        if len(truth_set) == 1 and len(pred_tags) >= 2:
            border_overlap_count += 1
            sole = next(iter(truth_set))
            for extra in pred_tags:
                if extra != sole:
                    border_pairs["<->".join(sorted((sole, extra)))] += 1

    per_tag = {}
    for slug in sorted(set(support) | set(tp) | set(fp) | set(fn)):
        p = tp[slug] / (tp[slug] + fp[slug]) if (tp[slug] + fp[slug]) else 0.0
        r = tp[slug] / (tp[slug] + fn[slug]) if (tp[slug] + fn[slug]) else 0.0
        f1 = 2 * p * r / (p + r) if (p + r) else 0.0
        per_tag[slug] = {"precision": p, "recall": r, "f1": f1, "support": support[slug]}

    total_tp, total_fp, total_fn = sum(tp.values()), sum(fp.values()), sum(fn.values())
    micro_f1 = (
        (2 * total_tp / (2 * total_tp + total_fp + total_fn))
        if (2 * total_tp + total_fp + total_fn)
        else 0.0
    )
    macro_f1 = sum(v["f1"] for v in per_tag.values()) / len(per_tag) if per_tag else 0.0
    return {
        "cases": len(cases),
        "micro_f1": micro_f1,
        "macro_f1": macro_f1,
        "primary_accuracy": primary_hits / len(cases) if cases else 0.0,
        "border_overlap_count": border_overlap_count,
        "border_overlap_pairs": dict(sorted(border_pairs.items())),
        "per_tag": per_tag,
    }


def optimize_taxonomy_gepa(
    initial_tags: Sequence[CategoryOption],
    train_cases: Sequence[MultiLabelTagCase],
    val_cases: Sequence[MultiLabelTagCase],
    *,
    score_fn: TagScoreFn = default_tag_score_fn,
    reflection_lm: dspy.LM | None = None,
    max_metric_calls: int | None = None,
    auto: str | None = "light",
    num_threads: int = 4,
    max_description_chars: int = 1000,
) -> tuple[list[CategoryOption], TaxonomyTagger]:
    """Jointly optimize all tag descriptions with `dspy.GEPA`."""
    lm = reflection_lm or build_proposer_lm(temperature=0.7)
    student = TaxonomyTagger(initial_tags, score_fn=score_fn)

    def _to_example(c: MultiLabelTagCase) -> dspy.Example:
        return dspy.Example(
            subject=c.subject,
            body=c.body,
            page_title=c.page_title,
            tags=c.tags,
        ).with_inputs("subject", "body", "page_title")

    trainset = [_to_example(c) for c in train_cases]
    valset = [_to_example(c) for c in val_cases]

    gepa_kwargs: dict[str, Any] = {
        "metric": make_gepa_border_metric(max_description_chars=max_description_chars),
        "reflection_lm": lm,
        "num_threads": num_threads,
        "track_stats": True,
    }
    if max_metric_calls is not None:
        gepa_kwargs["max_metric_calls"] = max_metric_calls
    elif auto is not None:
        gepa_kwargs["auto"] = auto

    optimizer = dspy.GEPA(**gepa_kwargs)
    compiled = optimizer.compile(student, trainset=trainset, valset=valset)
    return compiled.current_options(), compiled
