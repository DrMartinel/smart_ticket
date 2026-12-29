"""Refusal codes of the category endpoints, and the error that carries them."""

from __future__ import annotations

from enum import StrEnum

from apps.core.errors import CodedError


class CategoryRefusal(StrEnum):
    CATEGORY_EXISTS = "category_exists"
    CATEGORY_NOT_FOUND = "category_not_found"
    EVAL_NOT_IMPROVED = "eval_not_improved"
    EVAL_RUN_NOT_FOUND = "eval_run_not_found"
    EVAL_RUN_NOT_READY = "eval_run_not_ready"
    INSUFFICIENT_DATA = "insufficient_data"
    NOT_ALLOWED = "not_allowed"
    NO_OWNING_TEAM = "no_owning_team"
    REASON_REQUIRED = "reason_required"
    UNKNOWN_CATEGORY = "unknown_category"
    UNKNOWN_CUE_TEMPLATE = "unknown_cue_template"


class CategoryError(CodedError):
    """A category request core-api refuses (BR-X-08)."""
