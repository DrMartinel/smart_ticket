"""The knowledge base's risk tiers."""

from __future__ import annotations

from enum import StrEnum


class RiskTier(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
