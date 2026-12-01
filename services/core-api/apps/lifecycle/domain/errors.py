"""The lifecycle's refusals, carried to the API as `{code, message, details}`."""

from __future__ import annotations

from typing import Any

from apps.core.errors import CodedError
from apps.lifecycle.domain.vocabulary import (
    EventRuleRefusal,
    FailureCode,
    IdleTimerRefusal,
    TriggerRefusal,
)


class LifecycleError(CodedError):
    """A request the lifecycle refuses; callers return it to the client as `status`, never retry it."""

    code: FailureCode

    def __init__(
        self, status: int, code: FailureCode, message: str = "", details: Any = None
    ) -> None:
        super().__init__(status, code, message, details)


class WorkflowTriggerError(CodedError):
    """A workflow trigger request core-api refuses (ADR-0058)."""

    code: TriggerRefusal

    def __init__(
        self, status: int, code: TriggerRefusal, message: str = "", details: Any = None
    ) -> None:
        super().__init__(status, code, message, details)


class EventRuleError(CodedError):
    """A workflow event rule configuration request core-api refuses (F19)."""

    code: EventRuleRefusal

    def __init__(
        self, status: int, code: EventRuleRefusal, message: str = "", details: Any = None
    ) -> None:
        super().__init__(status, code, message, details)


class IdleTimerError(CodedError):
    """An idle timer configuration request core-api refuses."""

    code: IdleTimerRefusal

    def __init__(
        self, status: int, code: IdleTimerRefusal, message: str = "", details: Any = None
    ) -> None:
        super().__init__(status, code, message, details)
