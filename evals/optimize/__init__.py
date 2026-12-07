"""Offline DSPy category-description optimizer prototype (evaluates against Jev)."""

from optimize.data import (
    TicketCase,
    load_categories_from_json,
    load_classification_cases,
    load_cloud_categories,
    replace_category_description,
    stratified_split,
)
from optimize.evaluator import (
    CachedJevEvaluator,
    CategoryMetrics,
    EvalSummary,
    JevPredictFn,
    Misclassification,
    jev_predict,
)
from optimize.optimizer import (
    CandidateRecord,
    DSPyDescriptionProposer,
    OptimizationResult,
    RoundRecord,
    optimize_category_description,
)

__all__ = [
    "CachedJevEvaluator",
    "CategoryMetrics",
    "CandidateRecord",
    "DSPyDescriptionProposer",
    "EvalSummary",
    "JevPredictFn",
    "Misclassification",
    "OptimizationResult",
    "RoundRecord",
    "TicketCase",
    "jev_predict",
    "load_categories_from_json",
    "load_classification_cases",
    "load_cloud_categories",
    "optimize_category_description",
    "replace_category_description",
    "stratified_split",
]
