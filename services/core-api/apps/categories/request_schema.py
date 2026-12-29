"""Request bodies of the category endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

from ninja import Schema
from pydantic import ConfigDict, Field, model_validator

# A `ticket_categories` slug in another endpoint's body; the service checks it is active.
CategorySlug = Annotated[str, Field(min_length=1, max_length=20)]


class CategoryCreate(Schema):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    slug: str = Field(min_length=1, max_length=20, pattern=r"^[a-z0-9][a-z0-9_-]{0,19}$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=2000)
    sort_order: int = Field(default=50, ge=0, le=32767)
    reason: str = Field("", max_length=500)


class CategoryPatch(Schema):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=100)
    sort_order: int | None = Field(None, ge=0, le=32767)
    description: str | None = Field(None, min_length=1, max_length=2000)
    is_routable: bool | None = None
    reason: str = Field("", max_length=500)


class SeedExampleIn(Schema):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class CategoryEvalRunCreate(Schema):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    mode: Literal["eval_and_improve", "eval_only", "test_wording"] = "eval_and_improve"
    wording: str = Field(default="", max_length=2000)
    dataset_source: Literal["hybrid", "synthetic_only"] = "hybrid"
    seed_examples: list[SeedExampleIn] = Field(default_factory=list, max_length=30)
    auto_generate_seeds: bool = False
    synthetic_seed_count: int = Field(default=16, ge=3, le=20)
    rounds: int = Field(default=2, ge=1, le=5)
    candidates_per_round: int = Field(default=2, ge=1, le=4)
    max_description_chars: int = Field(default=1000, ge=100, le=2000)

    @model_validator(mode="after")
    def _wording_to_test(self) -> CategoryEvalRunCreate:
        if self.mode == "test_wording" and not self.wording:
            raise ValueError("test_wording needs a wording")
        return self


class GenerateSeedsIn(Schema):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    count: int = Field(default=16, ge=3, le=20)
    max_review_rounds: int = Field(default=2, ge=0, le=3)


class ReviewDriftSweepIn(Schema):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    window_days: int = Field(default=14, ge=1, le=90)
    min_overrides: int = Field(default=5, ge=1, le=100)


class CategoryEvalRunApply(Schema):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    use_suggested: bool = True
    enable_routing: bool = False
    reason: str = Field("", max_length=500)
