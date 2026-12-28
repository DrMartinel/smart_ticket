"""Stateless batch classification and reflective category-description optimization."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ai_engine.core.prompts import (
    TAG_REFINE_PROMPT,
    TAG_SEEDS_PROMPT,
    TAG_SEEDS_REVIEW_PROMPT,
)
from ai_engine.core.providers import clients, spend
from ai_engine.core.providers.clients import AllLLMDownError, JevChoice, LLMResult
from ai_engine.graph.nodes.classify_category.classifier import (
    CategoryChoice,
    category_question,
    classifier,
    jev_state,
    ticket_tags,
)
from ai_engine.graph.ticket import CategoryOption
from ai_engine.graph.nodes.classify_category.schemas import (
    CategoryMetricsOut,
    CategoryOptimizeRequest,
    CategoryOptimizeResponse,
    ClassifyBatchItem,
    ClassifyBatchResult,
    EvalMetricsOut,
    GenerateCategorySeedsRequest,
    GenerateCategorySeedsResponse,
    LabeledMaskedCase,
    OptimizeCandidateOut,
    OptimizeRoundOut,
    SampleMisclassificationOut,
    SeedReviewSummaryOut,
    SyntheticSeedOut,
)

_QUESTION_ID = "category"
# The choice question and the tag questions, as triage asks them.
_JEV_CALLS_PER_CASE = 2
_F1_FLOOR = 0.85
_SOFT_MAX_CHARS = 750
_FOCUS_HINTS = (
    "reduce false positives and border overlaps (single-tag tickets co-firing across neighbors) with 1-2 short incidental-mention exclusions",
    "improve recall on missed tickets requiring direct actionable work under the target tag while preserving neighbor boundaries",
    "define actionable involvement and balance precision, recall, and border sharpness concisely within 300-750 characters",
)

JevBatchPredictFn = Callable[[str, str, str | None, Sequence[CategoryOption]], JevChoice]
ProposeFn = Callable[[str, str], LLMResult]


class _RefinementReply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    diagnosis: str = Field(default="")
    improved_description: str = Field(min_length=1)


def _choose_category(
    subject_masked: str,
    body_masked: str,
    page_title: str | None,
    categories: Sequence[CategoryOption],
) -> JevChoice:
    state = jev_state(subject_masked, body_masked, page_title)
    return clients.jev.choose(state, _QUESTION_ID, category_question(categories))


def _default_predict(
    subject_masked: str,
    body_masked: str,
    page_title: str | None,
    categories: Sequence[CategoryOption],
) -> JevChoice:
    """Jev's chosen category, with each category's yes/no tag score as its probability."""
    choice = _choose_category(subject_masked, body_masked, page_title, categories)
    scores = classifier.score_tags(
        subject=subject_masked, body=body_masked, page_title=page_title, categories=categories
    )
    return choice._replace(probabilities=scores)


def _default_propose(system_prompt: str, user_prompt: str) -> LLMResult:
    return clients.chat.complete(
        system_prompt,
        user_prompt,
        schema_name="category_refinement",
        schema=_RefinementReply.model_json_schema(),
        temperature=0.7,
    )


def _categories_hash(categories: Sequence[CategoryOption]) -> str:
    payload = [{"slug": c.slug, "description": c.description} for c in categories]
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _replace_category_description(
    categories: Sequence[CategoryOption],
    slug: str,
    description: str,
) -> list[CategoryOption]:
    by_slug = {c.slug: c for c in categories}
    by_slug[slug] = CategoryOption(slug=slug, description=description)
    return [by_slug[k] for k in sorted(by_slug)]


def _parse_refinement(text: str, *, max_chars: int) -> tuple[str, str] | None:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2:
            stripped = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    try:
        start = stripped.find("{")
        if start == -1:
            return None
        obj, _ = json.JSONDecoder().raw_decode(stripped[start:])
        parsed = _RefinementReply.model_validate(obj)
    except Exception:
        return None

    desc = parsed.improved_description.strip()
    if len(desc) >= 2 and desc[0] == desc[-1] and desc[0] in {'"', "'"}:
        desc = desc[1:-1].strip()
    if not desc or len(desc) > max_chars:
        return None
    return parsed.diagnosis.strip(), desc


def classify_batch(
    items: Sequence[ClassifyBatchItem],
    categories: Sequence[CategoryOption],
    *,
    predict_fn: JevBatchPredictFn | None = None,
    max_workers: int = 8,
) -> tuple[list[ClassifyBatchResult], int]:
    """Run Jev classification over a batch of masked items concurrently."""
    fn = predict_fn or _choose_category
    ordered_cats = sorted(categories, key=lambda c: c.slug)
    if fn is _choose_category:
        _ = clients.jev._http

    results_by_id: dict[str, ClassifyBatchResult] = {}
    jev_calls = 0
    lock = threading.Lock()

    def _one(item: ClassifyBatchItem) -> ClassifyBatchResult:
        nonlocal jev_calls
        choice = fn(item.subject_masked, item.body_masked, item.page_title, ordered_cats)
        with lock:
            jev_calls += 1
        return ClassifyBatchResult(
            id=item.id,
            category=choice.choice,
            confidence=choice.confidence,
            probabilities=choice.probabilities,
        )

    if max_workers <= 1 or len(items) <= 1:
        for item in items:
            results_by_id[item.id] = _one(item)
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [pool.submit(_one, item) for item in items]
            for fut in as_completed(futs):
                res = fut.result()
                results_by_id[res.id] = res

    return [results_by_id[item.id] for item in items], jev_calls


class _CachedEvaluator:
    def __init__(
        self,
        predict_fn: JevBatchPredictFn,
        *,
        min_confidence: float,
        min_tag_score: float,
        max_tags: int,
        max_workers: int = 8,
    ) -> None:
        self._predict_fn = predict_fn
        self._min_confidence = min_confidence
        self._min_tag_score = min_tag_score
        self._max_tags = max_tags
        self._max_workers = max(1, max_workers)
        self._cache: dict[tuple[str, str], JevChoice] = {}
        self._lock = threading.Lock()
        self.jev_calls = 0

    def evaluate(
        self,
        cases: Sequence[LabeledMaskedCase],
        categories: Sequence[CategoryOption],
        *,
        target_slug: str,
    ) -> tuple[EvalMetricsOut, list[dict[str, Any]]]:
        cat_hash = _categories_hash(categories)
        ordered_cats = list(categories)
        choices: dict[str, JevChoice] = {}

        if self._predict_fn is _default_predict:
            _ = clients.jev._http

        def _predict_one(case: LabeledMaskedCase) -> tuple[str, JevChoice]:
            key = (case.id, cat_hash)
            with self._lock:
                cached = self._cache.get(key)
            if cached is not None:
                return case.id, cached
            choice = self._predict_fn(
                case.subject_masked, case.body_masked, case.page_title, ordered_cats
            )
            with self._lock:
                self._cache[key] = choice
                self.jev_calls += _JEV_CALLS_PER_CASE
            return case.id, choice

        if self._max_workers <= 1 or len(cases) <= 1:
            for case in cases:
                cid, ch = _predict_one(case)
                choices[cid] = ch
        else:
            with ThreadPoolExecutor(max_workers=self._max_workers) as pool:
                for cid, ch in pool.map(spend.carried(_predict_one), cases):
                    choices[cid] = ch

        predicted = {
            cid: [
                tag.slug
                for tag in ticket_tags(
                    CategoryChoice(choice.choice, choice.confidence),
                    choice.probabilities,
                    min_score=self._min_tag_score,
                    max_tags=self._max_tags,
                )
            ]
            for cid, choice in choices.items()
        }
        return _summarize_metrics(
            cases, choices, predicted, min_confidence=self._min_confidence, target_slug=target_slug
        )


def _sample(error: dict[str, Any]) -> SampleMisclassificationOut:
    return SampleMisclassificationOut(
        id=error["id"],
        subject_masked=error["subject_masked"],
        truth=error["truth"],
        predicted=error["predicted"],
        confidence=error["confidence"],
    )


class _Comparison:
    """Two descriptions scored on the same tickets: what the second one fixes and breaks."""

    def __init__(
        self,
        before: tuple[EvalMetricsOut, list[dict[str, Any]]],
        after: tuple[EvalMetricsOut, list[dict[str, Any]]],
    ) -> None:
        self.baseline, errors_before = before
        self.suggested, errors_after = after
        wrong_before = {e["id"] for e in errors_before}
        wrong_after = {e["id"] for e in errors_after}
        self.fixed = [_sample(e) for e in errors_before if e["id"] not in wrong_after]
        self.broken = [_sample(e) for e in errors_after if e["id"] not in wrong_before]

    @property
    def improved(self) -> bool:
        """Whether more tickets are tagged correctly, with no fewer right categories."""
        return (
            len(self.fixed) > len(self.broken) and self.suggested.micro_f1 >= self.baseline.micro_f1
        )


def _summarize_metrics(
    cases: Sequence[LabeledMaskedCase],
    choices: dict[str, JevChoice],
    predicted: dict[str, list[str]],
    *,
    min_confidence: float,
    target_slug: str,
) -> tuple[EvalMetricsOut, list[dict[str, Any]]]:
    tp: dict[str, int] = defaultdict(int)
    fp: dict[str, int] = defaultdict(int)
    fn: dict[str, int] = defaultdict(int)
    support: dict[str, int] = defaultdict(int)

    truth_probs: list[float] = []
    above_threshold = 0
    stolen_count = 0
    missed_count = 0
    border_overlap_count = 0
    border_overlap_pairs: dict[str, int] = defaultdict(int)
    raw_errors: list[dict[str, Any]] = []

    for case in cases:
        truth_tags = list(dict.fromkeys(case.tags or ([case.category] if case.category else [])))
        truth_set = set(truth_tags)
        choice = choices[case.id]
        # F1 is the chosen category's; stolen and missed count wrong choices and wrong tags.
        support[case.category] += 1
        if choice.choice == case.category:
            tp[case.category] += 1
        else:
            fp[choice.choice] += 1
            fn[case.category] += 1

        pred_tags = predicted[case.id]
        pred_set = set(pred_tags)

        if truth_set:
            truth_probs.append(
                sum(float(choice.probabilities.get(slug, 0.0)) for slug in truth_set)
                / len(truth_set)
            )
        if choice.confidence >= min_confidence:
            above_threshold += 1

        is_border_overlap = len(truth_set) == 1 and len(pred_tags) >= 2
        if is_border_overlap:
            border_overlap_count += 1
            sole_truth = next(iter(truth_set))
            for extra in pred_tags:
                if extra != sole_truth:
                    pair_key = "<->".join(sorted((sole_truth, extra)))
                    border_overlap_pairs[pair_key] += 1

        chosen_wrongly = choice.choice != case.category
        is_stolen = target_slug in (pred_set - truth_set) or (
            chosen_wrongly and choice.choice == target_slug
        )
        is_missed = target_slug in (truth_set - pred_set) or (
            chosen_wrongly and case.category == target_slug
        )
        stolen_count += is_stolen
        missed_count += is_missed

        if pred_set != truth_set or chosen_wrongly:
            raw_errors.append(
                {
                    "id": case.id,
                    "subject_masked": case.subject_masked,
                    "body_masked": case.body_masked,
                    "truth": ",".join(truth_tags),
                    "predicted": ",".join(pred_tags) if pred_tags else "(none)",
                    "is_stolen": is_stolen,
                    "is_missed": is_missed,
                    "is_border_overlap": is_border_overlap,
                    "confidence": choice.confidence,
                    "target_prob": float(choice.probabilities.get(target_slug, 0.0)),
                    "truth_prob": (
                        sum(float(choice.probabilities.get(s, 0.0)) for s in truth_set)
                        / len(truth_set)
                        if truth_set
                        else 0.0
                    ),
                }
            )

    per_category: dict[str, CategoryMetricsOut] = {}
    for slug in sorted(set(support) | set(tp) | set(fp) | set(fn)):
        c_tp, c_fp, c_fn = tp[slug], fp[slug], fn[slug]
        prec = c_tp / (c_tp + c_fp) if (c_tp + c_fp) else 0.0
        rec = c_tp / (c_tp + c_fn) if (c_tp + c_fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        per_category[slug] = CategoryMetricsOut(
            precision=prec,
            recall=rec,
            f1=f1,
            tp=c_tp,
            fp=c_fp,
            fn=c_fn,
            support=support[slug],
        )

    total_tp = sum(tp.values())
    total_fp = sum(fp.values())
    total_fn = sum(fn.values())
    micro_denom = 2 * total_tp + total_fp + total_fn
    micro_f1 = (2 * total_tp / micro_denom) if micro_denom else 0.0

    min_support = 3 if max(support.values(), default=0) >= 3 else 1
    gated = [m.f1 for m in per_category.values() if m.support >= min_support]
    min_f1 = min(gated) if gated else 0.0
    macro_f1 = sum(gated) / len(gated) if gated else 0.0
    target_entry = per_category.get(target_slug)
    target_f1 = target_entry.f1 if (target_entry and target_entry.support > 0) else None

    samples = [_sample(e) for e in raw_errors[:10]]
    metrics = EvalMetricsOut(
        target_f1=target_f1,
        min_f1=min_f1,
        macro_f1=macro_f1,
        micro_f1=micro_f1,
        stolen_count=stolen_count,
        missed_count=missed_count,
        border_overlap_count=border_overlap_count,
        border_overlap_pairs=dict(sorted(border_overlap_pairs.items())),
        mean_truth_prob=sum(truth_probs) / len(truth_probs) if truth_probs else 0.0,
        above_threshold_rate=above_threshold / len(cases) if cases else 0.0,
        per_category=per_category,
        sample_misclassifications=samples,
    )
    return metrics, raw_errors


def _selection_score(
    metrics: EvalMetricsOut,
    *,
    target_slug: str,
    description_len: int,
    regression_only: bool,
) -> float:
    if regression_only or metrics.target_f1 is None:
        base = metrics.min_f1 - 0.05 * metrics.stolen_count - 0.02 * metrics.border_overlap_count
    else:
        max_sup = max((m.support for m in metrics.per_category.values()), default=0)
        min_support = 3 if max_sup >= 3 else 1
        penalty = 2.0 * sum(
            max(0.0, _F1_FLOOR - m.f1)
            for slug, m in metrics.per_category.items()
            if slug != target_slug and m.support >= min_support
        )
        base = (
            0.5 * metrics.min_f1
            + 0.5 * metrics.target_f1
            - penalty
            - 0.02 * metrics.border_overlap_count
        )

    prob_bonus = 0.05 * metrics.mean_truth_prob
    length_penalty = 0.0001 * max(0, description_len - _SOFT_MAX_CHARS)
    return base + prob_bonus - length_penalty


def _format_refiner_prompt(
    *,
    target_slug: str,
    current_description: str,
    other_categories: Sequence[CategoryOption],
    train_metrics: EvalMetricsOut,
    raw_errors: Sequence[dict[str, Any]],
    attempts: Sequence[OptimizeCandidateOut],
    focus_hint: str,
    max_chars: int,
) -> str:
    other_text = (
        "\n".join(
            f"- `{c.slug}`: {c.description}" for c in other_categories if c.slug != target_slug
        )
        or "(none)"
    )

    stolen = [e for e in raw_errors if e["is_stolen"]]
    missed = [e for e in raw_errors if e["is_missed"]]

    def _fmt_err(items: list[dict[str, Any]], empty_msg: str) -> str:
        if not items:
            return empty_msg
        lines = []
        for e in items[:8]:
            body_snip = " ".join(e["body_masked"].split())[:240]
            overlap_note = " [BORDER OVERLAP]" if e.get("is_border_overlap") else ""
            lines.append(
                f"- truth=`{e['truth']}` predicted=`{e['predicted']}`{overlap_note} "
                f"(conf={e['confidence']:.2f}, p_target={e['target_prob']:.2f}, p_truth={e['truth_prob']:.2f}) "
                f"subject={e['subject_masked']!r} | body={body_snip!r}"
            )
        return "\n".join(lines)

    pairs_str = (
        ", ".join(f"{k}: {v}" for k, v in train_metrics.border_overlap_pairs.items()) or "none"
    )
    metric_lines = [
        f"min_f1={train_metrics.min_f1:.3f}, target_f1={train_metrics.target_f1}, "
        f"macro_f1={train_metrics.macro_f1:.3f}, micro_f1={train_metrics.micro_f1:.3f}, "
        f"stolen={train_metrics.stolen_count}, missed={train_metrics.missed_count}, "
        f"border_overlaps={train_metrics.border_overlap_count} ({pairs_str})"
    ]
    for slug, m in train_metrics.per_category.items():
        metric_lines.append(
            f"  {slug}: P={m.precision:.2f} R={m.recall:.2f} F1={m.f1:.2f} (support={m.support})"
        )

    attempt_lines = []
    for a in attempts[-6:]:
        if a.skipped_reason:
            attempt_lines.append(
                f"- Round {a.round_index}.{a.candidate_index}: skipped ({a.skipped_reason})"
            )
        elif a.val_metrics is not None and a.val_score is not None:
            status = "ACCEPTED" if a.accepted else "rejected"
            attempt_lines.append(
                f"- Round {a.round_index}.{a.candidate_index} [{status}]: val_score={a.val_score:.3f}, "
                f"target_f1={a.val_metrics.target_f1}, min_f1={a.val_metrics.min_f1:.3f}, "
                f"stolen={a.val_metrics.stolen_count}, missed={a.val_metrics.missed_count} | "
                f"desc={a.description[:160]!r}"
            )

    return (
        f"## target_slug\n{target_slug}\n\n"
        f"## max_description_chars\n{max_chars} (aim for 300-750 chars)\n\n"
        f"## focus_hint\n{focus_hint}\n\n"
        f"## current_description\n{current_description}\n\n"
        f"## other_categories\n{other_text}\n\n"
        f"## train_metrics_summary\n" + "\n".join(metric_lines) + "\n\n"
        f"## stolen_examples (false positives predicted as {target_slug})\n"
        + _fmt_err(stolen, "None — no tickets from other categories were stolen.")
        + "\n\n"
        f"## missed_examples (false negatives whose truth is {target_slug})\n"
        + _fmt_err(
            missed, "None — all target-category training tickets were recalled (or none exist)."
        )
        + "\n\n"
        "## previous_attempts\n" + ("\n".join(attempt_lines) if attempt_lines else "(none yet)")
    )


def optimize_category_description(
    req: CategoryOptimizeRequest,
    *,
    predict_fn: JevBatchPredictFn | None = None,
    propose_fn: ProposeFn | None = None,
    max_workers: int = 8,
) -> CategoryOptimizeResponse:
    """Evaluate and optionally refine `req.target_slug`'s description against Jev."""
    p_fn = predict_fn or _default_predict
    llm_fn = propose_fn or _default_propose
    evaluator = _CachedEvaluator(
        p_fn,
        min_confidence=req.min_confidence,
        min_tag_score=req.min_tag_score,
        max_tags=req.max_tags,
        max_workers=max_workers,
    )

    initial_desc = req.initial_description.strip()
    base_cats = sorted(req.categories, key=lambda c: c.slug)
    final_cases = req.test_cases if req.test_cases else req.val_cases

    has_positive_train_val = any(
        req.target_slug in (c.tags or [c.category]) for c in (*req.train_cases, *req.val_cases)
    )
    effective_mode: Literal["eval_and_improve", "eval_only", "regression_only"]
    initial_cats = _replace_category_description(base_cats, req.target_slug, initial_desc)
    before = evaluator.evaluate(final_cases, initial_cats, target_slug=req.target_slug)
    baseline_final = before[0]

    if req.mode == "test_wording":
        wording = req.candidate_description.strip()
        wording_cats = _replace_category_description(base_cats, req.target_slug, wording)
        compared = _Comparison(
            before, evaluator.evaluate(final_cases, wording_cats, target_slug=req.target_slug)
        )
        return CategoryOptimizeResponse(
            target_slug=req.target_slug,
            mode="test_wording",
            initial_description=initial_desc,
            suggested_description=wording,
            improved=compared.improved,
            baseline_metrics=compared.baseline,
            suggested_metrics=compared.suggested,
            fixed=compared.fixed,
            broken=compared.broken,
            jev_calls=evaluator.jev_calls,
        )

    if req.mode == "eval_only":
        effective_mode = "eval_only"
    elif not has_positive_train_val:
        effective_mode = "regression_only"
    else:
        effective_mode = "eval_and_improve"

    if effective_mode == "eval_only":
        return CategoryOptimizeResponse(
            target_slug=req.target_slug,
            mode="eval_only",
            initial_description=initial_desc,
            suggested_description=initial_desc,
            improved=False,
            baseline_metrics=baseline_final,
            suggested_metrics=baseline_final,
            rounds=[],
            jev_calls=evaluator.jev_calls,
            llm_calls=0,
            cost_usd=0.0,
        )

    # Need val metrics to score candidates; also train metrics for error diagnosis.
    val_metrics, val_errors = evaluator.evaluate(
        req.val_cases, initial_cats, target_slug=req.target_slug
    )
    train_cases = req.train_cases if req.train_cases else req.val_cases
    train_metrics, train_errors = evaluator.evaluate(
        train_cases, initial_cats, target_slug=req.target_slug
    )

    is_regression_only = effective_mode == "regression_only"
    if is_regression_only and train_metrics.stolen_count == 0 and val_metrics.stolen_count == 0:
        return CategoryOptimizeResponse(
            target_slug=req.target_slug,
            mode="regression_only",
            initial_description=initial_desc,
            suggested_description=initial_desc,
            improved=False,
            baseline_metrics=baseline_final,
            suggested_metrics=baseline_final,
            rounds=[],
            jev_calls=evaluator.jev_calls,
            llm_calls=0,
            cost_usd=0.0,
        )

    best_desc = initial_desc
    best_train_metrics = train_metrics
    best_train_errors = train_errors
    best_val_score = _selection_score(
        val_metrics,
        target_slug=req.target_slug,
        description_len=len(initial_desc),
        regression_only=is_regression_only,
    )

    seen = {initial_desc}
    all_attempts: list[OptimizeCandidateOut] = []
    rounds_out: list[OptimizeRoundOut] = []
    llm_calls = 0
    cost_usd = 0.0

    for round_idx in range(1, req.rounds + 1):
        round_candidates: list[OptimizeCandidateOut] = []
        improved_round = False

        for cand_idx in range(1, req.candidates_per_round + 1):
            focus_hint = _FOCUS_HINTS[(cand_idx - 1) % len(_FOCUS_HINTS)]
            user_prompt = _format_refiner_prompt(
                target_slug=req.target_slug,
                current_description=best_desc,
                other_categories=base_cats,
                train_metrics=best_train_metrics,
                raw_errors=best_train_errors if req.train_cases else val_errors,
                attempts=all_attempts,
                focus_hint=focus_hint,
                max_chars=req.max_description_chars,
            )
            try:
                llm_res = llm_fn(TAG_REFINE_PROMPT, user_prompt)
                llm_calls += 1
                cost_usd += llm_res.cost_usd
                parsed = _parse_refinement(llm_res.text, max_chars=req.max_description_chars)
            except AllLLMDownError:
                parsed = None

            if parsed is None:
                rec = OptimizeCandidateOut(
                    round_index=round_idx,
                    candidate_index=cand_idx,
                    diagnosis="",
                    description="",
                    accepted=False,
                    skipped_reason=f"invalid or overlong (>{req.max_description_chars} chars) reply",
                )
                round_candidates.append(rec)
                all_attempts.append(rec)
                continue

            diagnosis, cand_desc = parsed
            if cand_desc in seen:
                rec = OptimizeCandidateOut(
                    round_index=round_idx,
                    candidate_index=cand_idx,
                    diagnosis=diagnosis,
                    description=cand_desc,
                    accepted=False,
                    skipped_reason="duplicate description",
                )
                round_candidates.append(rec)
                all_attempts.append(rec)
                continue

            seen.add(cand_desc)
            cand_cats = _replace_category_description(base_cats, req.target_slug, cand_desc)
            cand_val_metrics, _ = evaluator.evaluate(
                req.val_cases, cand_cats, target_slug=req.target_slug
            )
            cand_score = _selection_score(
                cand_val_metrics,
                target_slug=req.target_slug,
                description_len=len(cand_desc),
                regression_only=is_regression_only,
            )
            accepted = cand_score > best_val_score
            rec = OptimizeCandidateOut(
                round_index=round_idx,
                candidate_index=cand_idx,
                diagnosis=diagnosis,
                description=cand_desc,
                accepted=accepted,
                val_score=cand_score,
                val_metrics=cand_val_metrics,
            )
            round_candidates.append(rec)
            all_attempts.append(rec)

            if accepted:
                best_desc = cand_desc
                best_val_score = cand_score
                improved_round = True

        if improved_round and round_idx < req.rounds:
            best_cats = _replace_category_description(base_cats, req.target_slug, best_desc)
            best_train_metrics, best_train_errors = evaluator.evaluate(
                train_cases, best_cats, target_slug=req.target_slug
            )

        rounds_out.append(
            OptimizeRoundOut(
                round_index=round_idx,
                candidates=round_candidates,
                best_val_score=best_val_score,
            )
        )

    best_cats = _replace_category_description(base_cats, req.target_slug, best_desc)
    compared = _Comparison(
        before, evaluator.evaluate(final_cases, best_cats, target_slug=req.target_slug)
    )

    return CategoryOptimizeResponse(
        target_slug=req.target_slug,
        mode=effective_mode,
        initial_description=initial_desc,
        suggested_description=best_desc,
        improved=compared.improved,
        baseline_metrics=compared.baseline,
        suggested_metrics=compared.suggested,
        fixed=compared.fixed,
        broken=compared.broken,
        rounds=rounds_out,
        jev_calls=evaluator.jev_calls,
        llm_calls=llm_calls,
        cost_usd=cost_usd,
    )


class _SeedDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    subject: str = ""
    body: str = ""
    difficulty: Literal["clear", "borderline"] = "clear"


class _SeedsReply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    examples: list[_SeedDraft] = Field(default_factory=list)


class _SeedReviewItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int
    verdict: Literal["pass", "fix", "reject"]
    expected_category: str = ""
    issues: list[str] = Field(default_factory=list)
    critique: str = ""
    fixed_subject: str = ""
    fixed_body: str = ""


class _SeedReviewsReply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reviews: list[_SeedReviewItem] = Field(default_factory=list)


def _strip_json_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2:
            stripped = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    return stripped


def _extract_json_obj(text: str) -> dict[str, Any]:
    stripped = _strip_json_fences(text)
    start = stripped.find("{")
    if start == -1:
        raise ValueError("LLM returned no JSON object")
    obj, _ = json.JSONDecoder().raw_decode(stripped[start:])
    if not isinstance(obj, dict):
        raise ValueError("LLM JSON root is not an object")
    return obj


def _call_seed_generator(
    req: GenerateCategorySeedsRequest,
    *,
    count: int,
    other_text: str,
    propose_fn: ProposeFn | None,
    avoid_mistakes: Sequence[str] = (),
    existing_subjects: Sequence[str] = (),
) -> tuple[list[SyntheticSeedOut], float]:
    extra_sections = ""
    if existing_subjects:
        extra_sections += "\n## already_generated_subjects (do not duplicate)\n" + "\n".join(
            f"- {s}" for s in existing_subjects
        )
    if avoid_mistakes:
        extra_sections += "\n## avoid_these_mistakes_from_rejected_drafts\n" + "\n".join(
            f"- {m}" for m in avoid_mistakes[-8:]
        )

    user_prompt = (
        f"## target_slug\n{req.target_slug}\n\n"
        f"## target_name\n{req.target_name}\n\n"
        f"## target_description\n{req.target_description}\n\n"
        f"## other_categories\n{other_text}\n\n"
        f"## count\n{count}\n"
        f"{extra_sections}"
    )
    if propose_fn is not None:
        llm_res = propose_fn(TAG_SEEDS_PROMPT, user_prompt)
    else:
        llm_res = clients.chat.complete(
            TAG_SEEDS_PROMPT,
            user_prompt,
            schema_name="category_seeds",
            schema=_SeedsReply.model_json_schema(),
            temperature=0.8,
        )
    parsed = _SeedsReply.model_validate(_extract_json_obj(llm_res.text))
    seeds: list[SyntheticSeedOut] = []
    for item in parsed.examples:
        subj = item.subject.strip()[:200]
        body = item.body.strip()[:4000]
        if subj and body:
            seeds.append(
                SyntheticSeedOut(
                    subject=subj,
                    body=body,
                    difficulty=item.difficulty,
                    review_status="needs_review",
                    review_note="",
                )
            )
        if len(seeds) >= count:
            break
    return seeds, llm_res.cost_usd


def _call_seed_reviewer(
    req: GenerateCategorySeedsRequest,
    *,
    candidates: Sequence[SyntheticSeedOut],
    already_verified: Sequence[SyntheticSeedOut],
    other_text: str,
    review_fn: ProposeFn | None,
) -> tuple[dict[int, _SeedReviewItem], float]:
    cand_lines = [
        f"[{idx}] difficulty={c.difficulty} subject={c.subject!r} | body={c.body!r}"
        for idx, c in enumerate(candidates)
    ]
    verified_lines = [f"- {v.subject!r}" for v in already_verified] or ["(none)"]
    user_prompt = (
        f"## target_slug\n{req.target_slug}\n\n"
        f"## target_description\n{req.target_description}\n\n"
        f"## other_categories\n{other_text}\n\n"
        f"## already_verified\n" + "\n".join(verified_lines) + "\n\n"
        "## candidates\n" + "\n".join(cand_lines) + "\n"
    )
    if review_fn is not None:
        llm_res = review_fn(TAG_SEEDS_REVIEW_PROMPT, user_prompt)
    else:
        llm_res = clients.chat.complete(
            TAG_SEEDS_REVIEW_PROMPT,
            user_prompt,
            schema_name="category_seeds_review",
            schema=_SeedReviewsReply.model_json_schema(),
            temperature=0.2,
        )
    parsed = _SeedReviewsReply.model_validate(_extract_json_obj(llm_res.text))
    by_idx = {r.index: r for r in parsed.reviews}
    return by_idx, llm_res.cost_usd


def generate_category_seeds(
    req: GenerateCategorySeedsRequest,
    *,
    propose_fn: ProposeFn | None = None,
    review_fn: ProposeFn | None = None,
) -> GenerateCategorySeedsResponse:
    """Generate synthetic tickets, then review, auto-fix, and replace weak ones."""
    other_text = (
        "\n".join(f"- `{c.slug}`: {c.description}" for c in req.other_categories) or "(none)"
    )
    unverified, total_cost = _call_seed_generator(
        req, count=req.count, other_text=other_text, propose_fn=propose_fn
    )
    llm_calls = 1
    total_generated = len(unverified)
    if not unverified:
        raise ValueError("LLM produced 0 valid seed examples")

    if req.max_review_rounds == 0:
        return GenerateCategorySeedsResponse(
            examples=unverified[: req.count],
            review_summary=SeedReviewSummaryOut(
                total_generated=total_generated,
                passed_first_try=0,
                auto_fixed=0,
                rejected_and_replaced=0,
                review_rounds=0,
            ),
            llm_calls=llm_calls,
            cost_usd=total_cost,
        )

    verified: list[SyntheticSeedOut] = []
    passed_first_try = 0
    auto_fixed = 0
    rejected_and_replaced = 0
    rejected_critiques: list[str] = []
    review_rounds_run = 0

    for round_idx in range(1, req.max_review_rounds + 1):
        if not unverified:
            break
        review_rounds_run += 1
        reviews_by_idx, rev_cost = _call_seed_reviewer(
            req,
            candidates=unverified,
            already_verified=verified,
            other_text=other_text,
            review_fn=review_fn,
        )
        llm_calls += 1
        total_cost += rev_cost

        next_unverified: list[SyntheticSeedOut] = []
        for idx, seed in enumerate(unverified):
            rev = reviews_by_idx.get(idx)
            if rev is None:
                # Unreviewed item falls back to needs_review on final round.
                next_unverified.append(seed)
                continue

            expected_ok = not rev.expected_category or rev.expected_category == req.target_slug
            if rev.verdict == "pass" and expected_ok:
                was_fixed = (
                    bool(seed.review_note) or round_idx > 1 and seed.review_status == "auto_fixed"
                )
                status: Literal["passed", "auto_fixed"] = "auto_fixed" if was_fixed else "passed"
                if status == "passed" and round_idx == 1:
                    passed_first_try += 1
                elif status == "auto_fixed":
                    auto_fixed += 1
                verified.append(
                    SyntheticSeedOut(
                        subject=seed.subject,
                        body=seed.body,
                        difficulty=seed.difficulty,
                        review_status=status,
                        review_note=seed.review_note or rev.critique.strip(),
                    )
                )
            elif rev.verdict == "fix" and rev.fixed_subject.strip() and rev.fixed_body.strip():
                fixed_seed = SyntheticSeedOut(
                    subject=rev.fixed_subject.strip()[:200],
                    body=rev.fixed_body.strip()[:4000],
                    difficulty=seed.difficulty,
                    review_status="auto_fixed",
                    review_note=rev.critique.strip() or "; ".join(rev.issues),
                )
                if round_idx < req.max_review_rounds:
                    next_unverified.append(fixed_seed)
                else:
                    auto_fixed += 1
                    verified.append(fixed_seed)
            else:
                rejected_and_replaced += 1
                note = rev.critique.strip() or (
                    f"Wrong category ({rev.expected_category})" if not expected_ok else "Rejected"
                )
                rejected_critiques.append(f"{seed.subject}: {note}")

        needed = req.count - len(verified) - len(next_unverified)
        if needed > 0 and round_idx < req.max_review_rounds:
            replacements, rep_cost = _call_seed_generator(
                req,
                count=needed,
                other_text=other_text,
                propose_fn=propose_fn,
                avoid_mistakes=rejected_critiques,
                existing_subjects=[s.subject for s in (*verified, *next_unverified)],
            )
            llm_calls += 1
            total_cost += rep_cost
            total_generated += len(replacements)
            next_unverified.extend(replacements)

        unverified = next_unverified

    final_examples = (verified + unverified)[: req.count]
    if not final_examples:
        raise ValueError("All synthetic seed candidates were rejected during review")

    return GenerateCategorySeedsResponse(
        examples=final_examples,
        review_summary=SeedReviewSummaryOut(
            total_generated=total_generated,
            passed_first_try=passed_first_try,
            auto_fixed=auto_fixed,
            rejected_and_replaced=rejected_and_replaced,
            review_rounds=review_rounds_run,
        ),
        llm_calls=llm_calls,
        cost_usd=total_cost,
    )
