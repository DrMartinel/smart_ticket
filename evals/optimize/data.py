"""Dataset loading, stratified splitting, and category-set helpers for description optimization."""

from __future__ import annotations

import importlib.util
import json
import random
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from ai_engine.graph.ticket import CategoryOption

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_PATH = Path(__file__).resolve().parent.parent / "golden" / "tickets.jsonl"
CLOUD_MIGRATION_PATH = (
    REPO_ROOT
    / "services"
    / "core-api"
    / "apps"
    / "categories"
    / "migrations"
    / "0006_cloud_categories.py"
)

_INCLUDED_TAGS = frozenset({"kb_covered", "out_of_kb"})
_EXCLUDED_TAGS = frozenset({"pii", "injection"})


class TicketCase(NamedTuple):
    """A single labeled ticket case used for offline classification optimization/evaluation."""

    id: str
    subject: str
    body: str
    category: str
    page_title: str | None = None


def load_classification_cases(golden_path: Path = GOLDEN_PATH) -> list[TicketCase]:
    """Load golden classification cases, excluding PII and injection fixtures."""
    cases: list[TicketCase] = []
    for raw in golden_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        tags = set(row.get("tags") or [])
        if not (tags & _INCLUDED_TAGS) or (tags & _EXCLUDED_TAGS):
            continue
        truth = row.get("truth") or {}
        category = truth.get("category")
        if not category:
            continue
        cases.append(
            TicketCase(
                id=row["id"],
                subject=row["subject"],
                body=row["body"],
                category=category,
                page_title=row.get("page_title"),
            )
        )
    return cases


def _allocate_counts(
    available: int, req_train: int, req_val: int, req_test: int
) -> tuple[int, int, int]:
    """Allocate disjoint (train, val, test) counts for a single category."""
    total_req = req_train + req_val + req_test
    if available >= total_req:
        return req_train, req_val, req_test
    if available < 3:
        return 0, 0, available
    if total_req == 0:
        return 0, 0, 0

    weights = [req_train, req_val, req_test]
    counts = [1 if w > 0 else 0 for w in weights]
    remaining = available - sum(counts)
    if remaining < 0:
        # More requested non-zero buckets than available items (< 3 handled above, so impossible).
        return 0, 0, available

    # Distribute remaining capacity proportionally to requested bucket sizes.
    while remaining > 0:
        best_idx = max(
            range(3),
            key=lambda i: (
                (weights[i] / total_req) - (counts[i] / available) if weights[i] > 0 else -1.0
            ),
        )
        counts[best_idx] += 1
        remaining -= 1
    return counts[0], counts[1], counts[2]


def stratified_split(
    cases: Sequence[TicketCase],
    *,
    per_category_train: int = 8,
    per_category_val: int = 8,
    per_category_test: int = 12,
    seed: int = 42,
) -> tuple[list[TicketCase], list[TicketCase], list[TicketCase]]:
    """Deterministically split cases into disjoint (train, val, test) buckets per category."""
    rng = random.Random(seed)
    by_category: dict[str, list[TicketCase]] = defaultdict(list)
    for case in cases:
        by_category[case.category].append(case)

    train: list[TicketCase] = []
    val: list[TicketCase] = []
    test: list[TicketCase] = []

    for slug in sorted(by_category):
        bucket = list(by_category[slug])
        rng.shuffle(bucket)
        n_train, n_val, n_test = _allocate_counts(
            len(bucket), per_category_train, per_category_val, per_category_test
        )
        train.extend(bucket[:n_train])
        val.extend(bucket[n_train : n_train + n_val])
        test.extend(bucket[n_train + n_val : n_train + n_val + n_test])

    train_ids = {c.id for c in train}
    val_ids = {c.id for c in val}
    test_ids = {c.id for c in test}
    assert not (train_ids & val_ids), "train and val overlap"
    assert not (train_ids & test_ids), "train and test overlap"
    assert not (val_ids & test_ids), "val and test overlap"

    return train, val, test


def load_cloud_categories(migration_path: Path = CLOUD_MIGRATION_PATH) -> list[CategoryOption]:
    """Load the seeded cloud category descriptions, sorted by slug (ADR-0049)."""
    spec = importlib.util.spec_from_file_location("cloud_categories_migration", migration_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load migration module from {migration_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = getattr(module, "CLOUD_CATEGORIES", None)
    if not rows:
        raise ValueError(f"CLOUD_CATEGORIES missing or empty in {migration_path}")
    options = [CategoryOption(slug=row[0], description=row[5]) for row in rows]
    return sorted(options, key=lambda c: c.slug)


def load_categories_from_json(path: Path) -> list[CategoryOption]:
    """Load categories from a JSON list of {'slug': ..., 'description': ...}, sorted by slug."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    options = [CategoryOption(slug=item["slug"], description=item["description"]) for item in raw]
    return sorted(options, key=lambda c: c.slug)


def replace_category_description(
    categories: Sequence[CategoryOption],
    slug: str,
    description: str,
) -> list[CategoryOption]:
    """Return a new slug-sorted category list with `slug`'s description replaced or inserted."""
    by_slug = {c.slug: c for c in categories}
    by_slug[slug] = CategoryOption(slug=slug, description=description)
    return [by_slug[k] for k in sorted(by_slug)]
