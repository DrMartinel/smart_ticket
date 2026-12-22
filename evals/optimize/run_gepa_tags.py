"""CLI entrypoint for offline full-taxonomy `dspy.GEPA` joint border optimization."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from optimize.data import GOLDEN_PATH, load_categories_from_json, load_cloud_categories
from optimize.gepa_tags import evaluate_taxonomy, load_multilabel_cases, optimize_taxonomy_gepa

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "runs"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Jointly calibrate all tag borders with dspy.GEPA."
    )
    parser.add_argument("--golden", type=Path, default=GOLDEN_PATH)
    parser.add_argument("--tags-json", type=Path, default=None)
    parser.add_argument("--auto", choices=["light", "medium", "heavy"], default="light")
    parser.add_argument("--max-metric-calls", type=int, default=None)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    initial_tags = (
        load_categories_from_json(args.tags_json) if args.tags_json else load_cloud_categories()
    )
    cases = load_multilabel_cases(args.golden)
    n = len(cases)
    n_train = max(1, int(n * 0.4))
    n_val = max(1, int(n * 0.3))
    train_cases = cases[:n_train]
    val_cases = cases[n_train : n_train + n_val]
    test_cases = cases[n_train + n_val :] or val_cases

    baseline_test = evaluate_taxonomy(initial_tags, test_cases)
    calibrated_tags, _ = optimize_taxonomy_gepa(
        initial_tags,
        train_cases,
        val_cases,
        auto=None if args.max_metric_calls is not None else args.auto,
        max_metric_calls=args.max_metric_calls,
        num_threads=args.threads,
    )
    calibrated_test = evaluate_taxonomy(calibrated_tags, test_cases)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_path = args.output_dir / f"gepa_tags_{stamp}.json"
    out_path.write_text(
        json.dumps(
            {
                "baseline_test": baseline_test,
                "calibrated_test": calibrated_test,
                "calibrated_tags": [
                    {"slug": t.slug, "description": t.description} for t in calibrated_tags
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Wrote GEPA calibration report to {out_path}")


if __name__ == "__main__":
    main()
