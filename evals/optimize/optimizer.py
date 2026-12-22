"""DSPy-based offline optimizer for category 'What it covers' descriptions."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import dspy
from dspy.utils.exceptions import AdapterParseError
from pydantic import BaseModel, ConfigDict

from ai_engine.core.config import settings
from ai_engine.graph.ticket import CategoryOption
from optimize.data import TicketCase, replace_category_description
from optimize.evaluator import (
    DEFAULT_F1_FLOOR,
    CachedJevEvaluator,
    EvalSummary,
    Misclassification,
)

MAX_DESCRIPTION_CHARS = 2000
DEFAULT_MAX_DESCRIPTION_CHARS = 1000
DEFAULT_FOCUS_HINTS = (
    "reduce false positives (tickets stolen from other categories) by adding crisp boundary rules",
    "improve recall on missed tickets of the target category while preserving boundaries with neighbors",
    "balance precision and recall across all neighboring categories with concise, unambiguous phrasing",
)


class RefineCategoryDescription(dspy.Signature):
    """You are a cloud helpdesk taxonomy designer writing the "What it covers" description for a
    single ticket category. A zero-shot choice classifier (Jev) reads every category's description
    side by side and assigns each incoming ticket to one category.

    Your job is to rewrite ONLY `target_slug`'s description so Jev classifies `target_slug` tickets
    accurately WITHOUT stealing tickets that belong to other categories.

    Strict constraints on `improved_description`:
    - Plain, concise human-readable prose in English: target 300-750 characters (hard cap 1000).
    - Do NOT use markdown headings, bullet lists, JSON, or XML.
    - Do NOT summarize every other category. Name only the concrete services, components, failure
      modes, and user needs that belong in `target_slug`, plus 1-2 short boundary exclusions ONLY
      for the specific categories actually confused in `stolen_examples` (e.g. "Requests for X
      belong to `other_slug`, not `target_slug`.").
    - Never mention ticket IDs or quote specific golden tickets verbatim."""

    target_slug: str = dspy.InputField(
        desc="Slug of the category whose description is being refined."
    )
    current_description: str = dspy.InputField(desc="Current description for target_slug.")
    other_categories: str = dspy.InputField(
        desc="Fixed descriptions of all other active categories that Jev sees alongside target_slug."
    )
    metrics_summary: str = dspy.InputField(
        desc="Current training-split per-category precision, recall, F1, stolen and missed counts."
    )
    stolen_examples: str = dspy.InputField(
        desc="Training tickets incorrectly predicted as target_slug (false positives)."
    )
    missed_examples: str = dspy.InputField(
        desc="Training tickets whose true category is target_slug but Jev picked another category."
    )
    previous_attempts: str = dspy.InputField(
        desc="Previous candidate descriptions and whether they improved validation score."
    )
    focus_hint: str = dspy.InputField(desc="Optimization focus for this candidate.")

    diagnosis: str = dspy.OutputField(
        desc="Brief root-cause diagnosis of boundary confusion from the training errors."
    )
    improved_description: str = dspy.OutputField(
        desc="Refined plain-prose 'What it covers' description (target 300-750 chars, max 1000, no markdown bullets)."
    )


class DescriptionProposer(Protocol):
    """Interface for proposing a refined category description from training diagnostics."""

    def propose(
        self,
        *,
        target_slug: str,
        current_description: str,
        other_categories: str,
        metrics_summary: str,
        stolen_examples: str,
        missed_examples: str,
        previous_attempts: str,
        focus_hint: str,
    ) -> tuple[str, str] | None: ...


def build_proposer_lm(*, temperature: float = 0.7) -> dspy.LM:
    """Build the proposer LM from ai-engine's CLOUD_* settings (.env)."""
    if not settings.cloud_model or not settings.cloud_api_key:
        raise RuntimeError(
            "CLOUD_MODEL and CLOUD_API_KEY must be set in .env to run the DSPy proposer"
        )
    model_name = settings.cloud_model
    if "/" not in model_name:
        model_name = f"openai/{model_name}"
    kwargs: dict[str, object] = {
        "api_key": settings.cloud_api_key,
        "temperature": temperature,
        "max_tokens": max(settings.cloud_max_output_tokens, 8192),
    }
    if settings.cloud_base_url:
        kwargs["api_base"] = settings.cloud_base_url
    return dspy.LM(model_name, **kwargs)


def _clean_description(raw: str, *, max_chars: int = MAX_DESCRIPTION_CHARS) -> str | None:
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()
    if not text or len(text) > max_chars:
        return None
    return text


class DSPyDescriptionProposer:
    """Wraps `dspy.ChainOfThought(RefineCategoryDescription)` with validation."""

    def __init__(
        self,
        lm: dspy.LM | None = None,
        *,
        temperature: float = 0.7,
        max_description_chars: int = DEFAULT_MAX_DESCRIPTION_CHARS,
    ) -> None:
        self.lm = lm if lm is not None else build_proposer_lm(temperature=temperature)
        self.max_description_chars = max_description_chars
        self._module = dspy.ChainOfThought(RefineCategoryDescription)

    def propose(
        self,
        *,
        target_slug: str,
        current_description: str,
        other_categories: str,
        metrics_summary: str,
        stolen_examples: str,
        missed_examples: str,
        previous_attempts: str,
        focus_hint: str,
    ) -> tuple[str, str] | None:
        try:
            with dspy.context(lm=self.lm):
                pred = self._module(
                    target_slug=target_slug,
                    current_description=current_description,
                    other_categories=other_categories,
                    metrics_summary=metrics_summary,
                    stolen_examples=stolen_examples,
                    missed_examples=missed_examples,
                    previous_attempts=previous_attempts,
                    focus_hint=focus_hint,
                )
        except AdapterParseError:
            return None
        cleaned = _clean_description(
            str(getattr(pred, "improved_description", "") or ""),
            max_chars=self.max_description_chars,
        )
        if cleaned is None:
            return None
        diagnosis = str(getattr(pred, "diagnosis", "") or "").strip()
        return diagnosis, cleaned


class CandidateRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    round_index: int
    candidate_index: int
    focus_hint: str
    diagnosis: str
    description: str
    accepted: bool
    skipped_reason: str | None = None
    val_score: float | None = None
    val_summary: EvalSummary | None = None


class RoundRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    round_index: int
    candidates: list[CandidateRecord]
    best_description_after_round: str
    best_val_score_after_round: float


class OptimizationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    target_slug: str
    initial_description: str
    best_description: str
    initial_train_summary: EvalSummary
    initial_val_summary: EvalSummary
    best_val_summary: EvalSummary
    initial_val_score: float
    best_val_score: float
    rounds: list[RoundRecord]
    jev_api_calls: int
    jev_cache_hits: int


def _format_other_categories(categories: Sequence[CategoryOption], target_slug: str) -> str:
    lines = [f"- `{c.slug}`: {c.description}" for c in categories if c.slug != target_slug]
    return "\n".join(lines) if lines else "(none)"


def _format_metrics(summary: EvalSummary) -> str:
    lines = [
        f"min_f1={summary.min_f1:.3f}, target_f1={summary.target_f1:.3f}, "
        f"stolen_into_target={summary.stolen_count}, missed_from_target={summary.missed_count}"
    ]
    for slug, m in summary.per_category.items():
        lines.append(
            f"  {slug}: P={m.precision:.2f} R={m.recall:.2f} F1={m.f1:.2f} "
            f"(tp={m.tp}, fp={m.fp}, fn={m.fn}, support={m.support})"
        )
    return "\n".join(lines)


def _format_examples(
    items: Sequence[Misclassification],
    *,
    limit: int = 8,
    empty_msg: str,
) -> str:
    if not items:
        return empty_msg
    lines: list[str] = []
    for m in items[:limit]:
        body_snippet = " ".join(m.body.split())[:240]
        lines.append(
            f"- truth=`{m.truth}` predicted=`{m.predicted}` "
            f"(conf={m.confidence:.2f}, p_target={m.target_prob:.2f}, p_truth={m.truth_prob:.2f}) "
            f"subject={m.subject!r} | body={body_snippet!r}"
        )
    return "\n".join(lines)


def _format_previous_attempts(attempts: Sequence[CandidateRecord]) -> str:
    if not attempts:
        return "(none yet)"
    lines: list[str] = []
    for a in attempts[-6:]:
        if a.skipped_reason:
            lines.append(
                f"- Round {a.round_index}.{a.candidate_index}: skipped ({a.skipped_reason})"
            )
            continue
        assert a.val_summary is not None and a.val_score is not None
        status = "ACCEPTED" if a.accepted else "rejected"
        lines.append(
            f"- Round {a.round_index}.{a.candidate_index} [{status}]: "
            f"val_score={a.val_score:.3f}, target_f1={a.val_summary.target_f1:.3f}, "
            f"min_f1={a.val_summary.min_f1:.3f}, stolen={a.val_summary.stolen_count}, "
            f"missed={a.val_summary.missed_count} | desc={a.description[:180]!r}"
        )
    return "\n".join(lines)


def optimize_category_description(
    *,
    target_slug: str,
    initial_description: str,
    base_categories: Sequence[CategoryOption],
    train_cases: Sequence[TicketCase],
    val_cases: Sequence[TicketCase],
    evaluator: CachedJevEvaluator,
    proposer: DescriptionProposer,
    rounds: int = 2,
    candidates_per_round: int = 2,
    f1_floor: float = DEFAULT_F1_FLOOR,
    max_description_chars: int = DEFAULT_MAX_DESCRIPTION_CHARS,
) -> OptimizationResult:
    """Iteratively refine `target_slug`'s description using `train_cases` errors and `val_cases` selection."""
    initial_clean = initial_description.strip()
    if not initial_clean:
        raise ValueError("initial_description must be non-empty")

    initial_cats = replace_category_description(base_categories, target_slug, initial_clean)
    initial_train = evaluator.evaluate(train_cases, initial_cats, target_slug=target_slug)
    initial_val = evaluator.evaluate(val_cases, initial_cats, target_slug=target_slug)
    initial_val_score = initial_val.selection_score(
        description_len=len(initial_clean), f1_floor=f1_floor
    )

    best_description = initial_clean
    best_train = initial_train
    best_val = initial_val
    best_val_score = initial_val_score

    other_cats_text = _format_other_categories(base_categories, target_slug)
    seen_descriptions = {initial_clean}
    all_attempts: list[CandidateRecord] = []
    round_records: list[RoundRecord] = []

    for round_idx in range(1, rounds + 1):
        stolen = [
            m
            for m in best_train.misclassifications
            if m.predicted == target_slug and m.truth != target_slug
        ]
        missed = [
            m
            for m in best_train.misclassifications
            if m.truth == target_slug and m.predicted != target_slug
        ]
        metrics_text = _format_metrics(best_train)
        stolen_text = _format_examples(
            stolen,
            empty_msg="None — no tickets from other categories were stolen.",
        )
        missed_text = _format_examples(
            missed,
            empty_msg="None — all target-category training tickets were recalled.",
        )

        round_candidates: list[CandidateRecord] = []
        improved_this_round = False

        for cand_idx in range(1, candidates_per_round + 1):
            focus_hint = DEFAULT_FOCUS_HINTS[(cand_idx - 1) % len(DEFAULT_FOCUS_HINTS)]
            proposed = proposer.propose(
                target_slug=target_slug,
                current_description=best_description,
                other_categories=other_cats_text,
                metrics_summary=metrics_text,
                stolen_examples=stolen_text,
                missed_examples=missed_text,
                previous_attempts=_format_previous_attempts(all_attempts),
                focus_hint=focus_hint,
            )

            if proposed is None:
                rec = CandidateRecord(
                    round_index=round_idx,
                    candidate_index=cand_idx,
                    focus_hint=focus_hint,
                    diagnosis="",
                    description="",
                    accepted=False,
                    skipped_reason=f"invalid or overlong (>{max_description_chars} chars) description",
                )
                round_candidates.append(rec)
                all_attempts.append(rec)
                continue

            diagnosis, raw_desc = proposed
            candidate_desc = _clean_description(raw_desc, max_chars=max_description_chars)
            if candidate_desc is None:
                rec = CandidateRecord(
                    round_index=round_idx,
                    candidate_index=cand_idx,
                    focus_hint=focus_hint,
                    diagnosis=diagnosis,
                    description="",
                    accepted=False,
                    skipped_reason=f"invalid or overlong (>{max_description_chars} chars) description",
                )
                round_candidates.append(rec)
                all_attempts.append(rec)
                continue
            if candidate_desc in seen_descriptions:
                rec = CandidateRecord(
                    round_index=round_idx,
                    candidate_index=cand_idx,
                    focus_hint=focus_hint,
                    diagnosis=diagnosis,
                    description=candidate_desc,
                    accepted=False,
                    skipped_reason="duplicate description",
                )
                round_candidates.append(rec)
                all_attempts.append(rec)
                continue

            seen_descriptions.add(candidate_desc)
            cand_cats = replace_category_description(base_categories, target_slug, candidate_desc)
            val_summary = evaluator.evaluate(val_cases, cand_cats, target_slug=target_slug)
            val_score = val_summary.selection_score(
                description_len=len(candidate_desc), f1_floor=f1_floor
            )
            accepted = val_score > best_val_score

            rec = CandidateRecord(
                round_index=round_idx,
                candidate_index=cand_idx,
                focus_hint=focus_hint,
                diagnosis=diagnosis,
                description=candidate_desc,
                accepted=accepted,
                val_score=val_score,
                val_summary=val_summary,
            )
            round_candidates.append(rec)
            all_attempts.append(rec)

            if accepted:
                best_description = candidate_desc
                best_val = val_summary
                best_val_score = val_score
                improved_this_round = True

        if improved_this_round and round_idx < rounds:
            best_cats = replace_category_description(base_categories, target_slug, best_description)
            best_train = evaluator.evaluate(train_cases, best_cats, target_slug=target_slug)

        round_records.append(
            RoundRecord(
                round_index=round_idx,
                candidates=round_candidates,
                best_description_after_round=best_description,
                best_val_score_after_round=best_val_score,
            )
        )

    return OptimizationResult(
        target_slug=target_slug,
        initial_description=initial_clean,
        best_description=best_description,
        initial_train_summary=initial_train,
        initial_val_summary=initial_val,
        best_val_summary=best_val,
        initial_val_score=initial_val_score,
        best_val_score=best_val_score,
        rounds=round_records,
        jev_api_calls=evaluator.api_calls,
        jev_cache_hits=evaluator.cache_hits,
    )
