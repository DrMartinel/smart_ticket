"""CLI entrypoint for offline DSPy category-description optimization & Jev evaluation."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from optimize.data import (
    load_categories_from_json,
    load_classification_cases,
    load_cloud_categories,
    replace_category_description,
    stratified_split,
)
from optimize.evaluator import CachedJevEvaluator, EvalSummary
from optimize.optimizer import (
    DEFAULT_MAX_DESCRIPTION_CHARS,
    DSPyDescriptionProposer,
    OptimizationResult,
    optimize_category_description,
)

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "runs"


def _summary_row(label: str, summary: EvalSummary, desc_len: int) -> str:
    return (
        f"| {label} | {summary.target_f1:.3f} | {summary.min_f1:.3f} | {summary.macro_f1:.3f} | "
        f"{summary.stolen_count} | {summary.missed_count} | {summary.mean_truth_prob:.3f} | "
        f"{summary.above_threshold_rate:.1%} | {summary.mean_confidence_correct:.2f} | "
        f"{summary.mean_confidence_wrong:.2f} | {desc_len} |"
    )


def build_markdown_report(
    *,
    target_slug: str,
    split_counts: dict[str, dict[str, int]],
    opt_result: OptimizationResult,
    test_baseline: EvalSummary,
    test_dspy: EvalSummary,
    test_handcrafted: EvalSummary | None,
    handcrafted_description: str | None,
    evaluator: CachedJevEvaluator,
) -> str:
    lines: list[str] = [
        f"# Category Description Optimization Report: `{target_slug}`",
        "",
        f"- **Generated (UTC):** {datetime.now(UTC).strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Jev API calls:** {evaluator.api_calls} (cache hits: {evaluator.cache_hits})",
        f"- **Split sizes:** train={sum(split_counts['train'].values())}, "
        f"val={sum(split_counts['val'].values())}, test={sum(split_counts['test'].values())}",
        "",
        "## Untouched `test` Set Comparison",
        "",
        "| Variant | Target F1 | Min F1 | Macro F1 | Stolen (FP) | Missed (FN) | Mean P(truth) | Conf ≥ 0.65 | Mean Conf (OK) | Mean Conf (Err) | Desc Len |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        _summary_row("Baseline (initial)", test_baseline, len(opt_result.initial_description)),
        _summary_row("DSPy-optimized", test_dspy, len(opt_result.best_description)),
    ]
    if test_handcrafted is not None:
        hc_len = len(handcrafted_description or "")
        lines.append(_summary_row("Handcrafted (prod)", test_handcrafted, hc_len))

    lines.extend(["", "## Per-Category `test` F1 Breakdown", ""])
    all_cats = sorted(
        set(test_baseline.per_category)
        | set(test_dspy.per_category)
        | (set(test_handcrafted.per_category) if test_handcrafted else set())
    )
    if test_handcrafted is not None:
        lines.append("| Category | Support | Baseline F1 | DSPy F1 | Handcrafted F1 |")
        lines.append("| --- | ---: | ---: | ---: | ---: |")
    else:
        lines.append("| Category | Support | Baseline F1 | DSPy F1 |")
        lines.append("| --- | ---: | ---: | ---: |")

    for slug in all_cats:
        b = test_baseline.per_category.get(slug)
        d = test_dspy.per_category.get(slug)
        sup = b.support if b else (d.support if d else 0)
        b_f1 = f"{b.f1:.3f}" if b else "—"
        d_f1 = f"{d.f1:.3f}" if d else "—"
        if test_handcrafted is not None:
            h = test_handcrafted.per_category.get(slug)
            h_f1 = f"{h.f1:.3f}" if h else "—"
            lines.append(f"| `{slug}` | {sup} | {b_f1} | {d_f1} | {h_f1} |")
        else:
            lines.append(f"| `{slug}` | {sup} | {b_f1} | {d_f1} |")

    lines.extend(
        [
            "",
            "## Descriptions",
            "",
            "### Initial Description",
            f"> {opt_result.initial_description}",
            "",
            "### DSPy-Optimized Description",
            f"> {opt_result.best_description}",
            "",
        ]
    )
    if handcrafted_description:
        lines.extend(
            [
                "### Handcrafted Production Description (Reference)",
                f"> {handcrafted_description}",
                "",
            ]
        )

    lines.extend(
        [
            "## Optimization Trace (`train` diagnostics → `val` selection)",
            "",
            f"- Initial `val` composite score: `{opt_result.initial_val_score:.4f}` "
            f"(target_f1={opt_result.initial_val_summary.target_f1:.3f}, "
            f"min_f1={opt_result.initial_val_summary.min_f1:.3f})",
            f"- Best `val` composite score: `{opt_result.best_val_score:.4f}` "
            f"(target_f1={opt_result.best_val_summary.target_f1:.3f}, "
            f"min_f1={opt_result.best_val_summary.min_f1:.3f})",
            "",
        ]
    )
    for rnd in opt_result.rounds:
        lines.append(f"### Round {rnd.round_index}")
        for cand in rnd.candidates:
            if cand.skipped_reason:
                lines.append(
                    f"- **Candidate {rnd.round_index}.{cand.candidate_index}** "
                    f"(`{cand.focus_hint}`): SKIPPED — {cand.skipped_reason}"
                )
            else:
                assert cand.val_summary is not None and cand.val_score is not None
                status = "ACCEPTED" if cand.accepted else "rejected"
                lines.append(
                    f"- **Candidate {rnd.round_index}.{cand.candidate_index}** [{status}] "
                    f"val_score=`{cand.val_score:.4f}` target_f1=`{cand.val_summary.target_f1:.3f}` "
                    f"min_f1=`{cand.val_summary.min_f1:.3f}` stolen=`{cand.val_summary.stolen_count}` "
                    f"missed=`{cand.val_summary.missed_count}`"
                )
                if cand.diagnosis:
                    lines.append(f"  - Diagnosis: {cand.diagnosis}")
                lines.append(f"  - Proposed: {cand.description}")
        lines.append("")

    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, help="Target category slug to optimize.")
    parser.add_argument(
        "--initial-description",
        required=True,
        help="Initial 'What it covers' description to start optimization from.",
    )
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--candidates-per-round", type=int, default=2)
    parser.add_argument("--per-category-train", type=int, default=8)
    parser.add_argument("--per-category-val", type=int, default=8)
    parser.add_argument("--per-category-test", type=int, default=12)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-workers", type=int, default=8)
    parser.add_argument(
        "--max-description-chars",
        type=int,
        default=DEFAULT_MAX_DESCRIPTION_CHARS,
        help="Maximum allowed character length for candidate descriptions.",
    )
    parser.add_argument(
        "--categories-json",
        type=Path,
        default=None,
        help="Optional JSON file with [{'slug': ..., 'description': ...}] instead of CLOUD_CATEGORIES.",
    )
    parser.add_argument(
        "--no-compare-handcrafted",
        action="store_true",
        help="Skip evaluating the existing handcrafted description on test.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write JSON and Markdown run reports.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    base_categories = (
        load_categories_from_json(args.categories_json)
        if args.categories_json
        else load_cloud_categories()
    )
    handcrafted_match = next(
        (c.description for c in base_categories if c.slug == args.target), None
    )

    cases = load_classification_cases()
    train_cases, val_cases, test_cases = stratified_split(
        cases,
        per_category_train=args.per_category_train,
        per_category_val=args.per_category_val,
        per_category_test=args.per_category_test,
        seed=args.seed,
    )
    split_counts = {
        "train": dict(sorted(Counter(c.category for c in train_cases).items())),
        "val": dict(sorted(Counter(c.category for c in val_cases).items())),
        "test": dict(sorted(Counter(c.category for c in test_cases).items())),
    }

    evaluator = CachedJevEvaluator(max_workers=args.max_workers)
    proposer = DSPyDescriptionProposer(max_description_chars=args.max_description_chars)

    print(
        f"Running DSPy optimization for target={args.target!r} "
        f"(train={len(train_cases)}, val={len(val_cases)}, test={len(test_cases)}, "
        f"rounds={args.rounds}, candidates/round={args.candidates_per_round})..."
    )
    opt_result = optimize_category_description(
        target_slug=args.target,
        initial_description=args.initial_description,
        base_categories=base_categories,
        train_cases=train_cases,
        val_cases=val_cases,
        evaluator=evaluator,
        proposer=proposer,
        rounds=args.rounds,
        candidates_per_round=args.candidates_per_round,
        max_description_chars=args.max_description_chars,
    )

    baseline_cats = replace_category_description(
        base_categories, args.target, opt_result.initial_description
    )
    dspy_cats = replace_category_description(
        base_categories, args.target, opt_result.best_description
    )

    print("Evaluating baseline and DSPy-optimized descriptions on untouched test split...")
    test_baseline = evaluator.evaluate(test_cases, baseline_cats, target_slug=args.target)
    test_dspy = evaluator.evaluate(test_cases, dspy_cats, target_slug=args.target)

    test_handcrafted: EvalSummary | None = None
    if not args.no_compare_handcrafted and handcrafted_match is not None:
        print("Evaluating handcrafted production description on untouched test split...")
        test_handcrafted = evaluator.evaluate(test_cases, base_categories, target_slug=args.target)

    markdown = build_markdown_report(
        target_slug=args.target,
        split_counts=split_counts,
        opt_result=opt_result,
        test_baseline=test_baseline,
        test_dspy=test_dspy,
        test_handcrafted=test_handcrafted,
        handcrafted_description=handcrafted_match if test_handcrafted is not None else None,
        evaluator=evaluator,
    )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    stem = f"run_{args.target}_{stamp}"
    md_path = args.output_dir / f"{stem}.md"
    json_path = args.output_dir / f"{stem}.json"

    payload: dict[str, Any] = {
        "target_slug": args.target,
        "seed": args.seed,
        "split_counts": split_counts,
        "optimization": opt_result.model_dump(mode="json"),
        "test_baseline": test_baseline.model_dump(mode="json"),
        "test_dspy": test_dspy.model_dump(mode="json"),
        "test_handcrafted": test_handcrafted.model_dump(mode="json") if test_handcrafted else None,
        "jev_api_calls": evaluator.api_calls,
        "jev_cache_hits": evaluator.cache_hits,
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")

    print("\n" + markdown)
    print(f"Saved report: {md_path}")
    print(f"Saved JSON:   {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
