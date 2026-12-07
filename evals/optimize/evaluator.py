"""Cached Jev classifier evaluator and per-category F1 / confidence metrics."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict

from ai_engine.core.providers import clients
from ai_engine.core.providers.clients import JevChoice
from ai_engine.graph.nodes.classify_category.classifier import category_question
from ai_engine.graph.ticket import CategoryOption
from optimize.data import TicketCase

_QUESTION_ID = "category"
DEFAULT_CONFIDENCE_THRESHOLD = 0.65
DEFAULT_F1_FLOOR = 0.85
DEFAULT_MIN_SUPPORT = 3

JevPredictFn = Callable[[TicketCase, Sequence[CategoryOption]], JevChoice]


def jev_predict(case: TicketCase, categories: Sequence[CategoryOption]) -> JevChoice:
    """Call Jev's /systemone endpoint directly with the masked ticket and category question."""
    state: dict[str, Any] = {"ticket": {"subject": case.subject, "body": case.body}}
    if case.page_title is not None:
        state["page"] = {"title": case.page_title}
    return clients.jev.choose(state, _QUESTION_ID, category_question(categories))


def _categories_hash(categories: Sequence[CategoryOption]) -> str:
    payload = [{"slug": c.slug, "description": c.description} for c in categories]
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class CategoryMetrics(BaseModel):
    model_config = ConfigDict(frozen=True)

    precision: float
    recall: float
    f1: float
    tp: int
    fp: int
    fn: int
    support: int


class Misclassification(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    subject: str
    body: str
    truth: str
    predicted: str
    confidence: float
    target_prob: float
    truth_prob: float


class EvalSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    target_slug: str
    total_cases: int
    min_support: int
    per_category: dict[str, CategoryMetrics]
    min_f1: float
    target_f1: float
    macro_f1: float
    stolen_count: int
    missed_count: int
    mean_confidence_correct: float
    mean_confidence_wrong: float
    mean_truth_prob: float
    above_threshold_rate: float
    misclassifications: list[Misclassification]
    errors: list[str]

    def composite_score(self, *, f1_floor: float = DEFAULT_F1_FLOOR) -> float:
        """Balance min_f1 and target_f1 while heavily penalizing regressions below f1_floor."""
        penalty = 2.0 * sum(
            max(0.0, f1_floor - m.f1)
            for slug, m in self.per_category.items()
            if slug != self.target_slug and m.support >= self.min_support
        )
        return 0.5 * self.min_f1 + 0.5 * self.target_f1 - penalty

    def selection_score(
        self,
        *,
        description_len: int,
        f1_floor: float = DEFAULT_F1_FLOOR,
        soft_max_chars: int = 750,
    ) -> float:
        """Composite F1 score with continuous P(truth) tie-breaking and soft length penalty."""
        base = self.composite_score(f1_floor=f1_floor)
        prob_bonus = 0.05 * self.mean_truth_prob
        length_penalty = 0.0001 * max(0, description_len - soft_max_chars)
        return base + prob_bonus - length_penalty


class CachedJevEvaluator:
    """Concurrent evaluator with in-memory caching keyed by (case_id, categories_sha256)."""

    def __init__(
        self,
        predict_fn: JevPredictFn = jev_predict,
        *,
        max_workers: int = 8,
        min_support: int = DEFAULT_MIN_SUPPORT,
        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    ) -> None:
        self.predict_fn = predict_fn
        self.max_workers = max(1, max_workers)
        self.min_support = min_support
        self.confidence_threshold = confidence_threshold
        self._cache: dict[tuple[str, str], JevChoice] = {}
        self._lock = threading.Lock()
        self.api_calls = 0
        self.cache_hits = 0

    def _predict_cached(
        self,
        case: TicketCase,
        categories: Sequence[CategoryOption],
        cat_hash: str,
    ) -> JevChoice:
        key = (case.id, cat_hash)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self.cache_hits += 1
                return cached

        choice = self.predict_fn(case, categories)
        with self._lock:
            self._cache[key] = choice
            self.api_calls += 1
        return choice

    def evaluate(
        self,
        cases: Sequence[TicketCase],
        categories: Sequence[CategoryOption],
        *,
        target_slug: str,
    ) -> EvalSummary:
        """Evaluate `categories` over `cases` and return per-category metrics and errors."""
        if not cases:
            raise ValueError("Cannot evaluate on an empty case list")

        cat_hash = _categories_hash(categories)
        ordered_categories = list(categories)
        choices: dict[str, JevChoice] = {}
        errors: list[str] = []

        # Warm up httpx.Client once when using the default live predictor to avoid lazy-init race.
        if self.predict_fn is jev_predict:
            _ = clients.jev._http

        if self.max_workers == 1 or len(cases) <= 1:
            for case in cases:
                try:
                    choices[case.id] = self._predict_cached(case, ordered_categories, cat_hash)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code < 500:
                        raise
                    errors.append(f"{case.id}: {exc}")
                except Exception as exc:
                    errors.append(f"{case.id}: {exc}")
        else:
            with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                future_map = {
                    pool.submit(self._predict_cached, case, ordered_categories, cat_hash): case
                    for case in cases
                }
                for fut in as_completed(future_map):
                    case = future_map[fut]
                    try:
                        choices[case.id] = fut.result()
                    except httpx.HTTPStatusError as exc:
                        if exc.response.status_code < 500:
                            raise
                        errors.append(f"{case.id}: {exc}")
                    except Exception as exc:
                        errors.append(f"{case.id}: {exc}")

        if len(errors) == len(cases):
            raise RuntimeError(f"All {len(cases)} Jev predictions failed; first error: {errors[0]}")

        return self._summarize(cases, choices, errors, target_slug=target_slug)

    def _summarize(
        self,
        cases: Sequence[TicketCase],
        choices: dict[str, JevChoice],
        errors: list[str],
        *,
        target_slug: str,
    ) -> EvalSummary:
        tp: dict[str, int] = defaultdict(int)
        fp: dict[str, int] = defaultdict(int)
        fn: dict[str, int] = defaultdict(int)
        support: dict[str, int] = defaultdict(int)

        conf_correct: list[float] = []
        conf_wrong: list[float] = []
        truth_probs: list[float] = []
        above_threshold = 0
        misclassifications: list[Misclassification] = []
        stolen_count = 0
        missed_count = 0

        for case in cases:
            truth = case.category
            support[truth] += 1
            choice = choices.get(case.id)
            if choice is None:
                fn[truth] += 1
                if truth == target_slug:
                    missed_count += 1
                continue

            truth_probs.append(float(choice.probabilities.get(truth, 0.0)))
            if choice.confidence >= self.confidence_threshold:
                above_threshold += 1

            if choice.choice == truth:
                tp[truth] += 1
                conf_correct.append(choice.confidence)
            else:
                fn[truth] += 1
                fp[choice.choice] += 1
                conf_wrong.append(choice.confidence)
                if choice.choice == target_slug:
                    stolen_count += 1
                if truth == target_slug:
                    missed_count += 1
                misclassifications.append(
                    Misclassification(
                        id=case.id,
                        subject=case.subject,
                        body=case.body,
                        truth=truth,
                        predicted=choice.choice,
                        confidence=choice.confidence,
                        target_prob=float(choice.probabilities.get(target_slug, 0.0)),
                        truth_prob=float(choice.probabilities.get(truth, 0.0)),
                    )
                )

        per_category: dict[str, CategoryMetrics] = {}
        all_slugs = sorted(set(support) | set(tp) | set(fp) | set(fn))
        for slug in all_slugs:
            c_tp = tp[slug]
            c_fp = fp[slug]
            c_fn = fn[slug]
            prec = c_tp / (c_tp + c_fp) if (c_tp + c_fp) else 0.0
            rec = c_tp / (c_tp + c_fn) if (c_tp + c_fn) else 0.0
            f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
            per_category[slug] = CategoryMetrics(
                precision=prec,
                recall=rec,
                f1=f1,
                tp=c_tp,
                fp=c_fp,
                fn=c_fn,
                support=support[slug],
            )

        gated = [m.f1 for m in per_category.values() if m.support >= self.min_support]
        min_f1 = min(gated) if gated else 0.0
        macro_f1 = sum(gated) / len(gated) if gated else 0.0
        target_metrics = per_category.get(target_slug)
        target_f1 = target_metrics.f1 if target_metrics is not None else 0.0

        answered = len(choices)
        return EvalSummary(
            target_slug=target_slug,
            total_cases=len(cases),
            min_support=self.min_support,
            per_category=per_category,
            min_f1=min_f1,
            target_f1=target_f1,
            macro_f1=macro_f1,
            stolen_count=stolen_count,
            missed_count=missed_count,
            mean_confidence_correct=sum(conf_correct) / len(conf_correct) if conf_correct else 0.0,
            mean_confidence_wrong=sum(conf_wrong) / len(conf_wrong) if conf_wrong else 0.0,
            mean_truth_prob=sum(truth_probs) / len(truth_probs) if truth_probs else 0.0,
            above_threshold_rate=above_threshold / answered if answered else 0.0,
            misclassifications=misclassifications,
            errors=errors,
        )
