"""The error an automation request or a principal change is refused with."""

from __future__ import annotations

from typing import Any

from apps.automation.domain.vocabulary import AutomationRefusal
from apps.core.errors import CodedError


class AutomationError(CodedError):
    """An automation request or principal change core-api refuses (BR-X-08)."""

    code: AutomationRefusal

    def __init__(
        self, status: int, code: AutomationRefusal, message: str = "", details: Any = None
    ) -> None:
        super().__init__(status, code, message, details)
