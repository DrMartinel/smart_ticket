"""Runbook plans: their goals, states, intentions and refusals (F23, ADR-0079)."""

from __future__ import annotations

from enum import StrEnum

from apps.core.errors import CodedError


class Goal(StrEnum):
    """What a plan brings about; each has a success condition in `goals.py`."""

    SERVER_RUNNING = "server_running"


class PlanState(StrEnum):
    DRAFT = "draft"
    SHADOW = "shadow"
    LIVE = "live"
    RETIRED = "retired"


# The states selection reads.
SELECTABLE = frozenset({PlanState.SHADOW, PlanState.LIVE})


class IntentionMode(StrEnum):
    SHADOW = "shadow"
    LIVE = "live"


class IntentionState(StrEnum):
    SHADOW = "shadow"
    PENDING = "pending"
    SENT = "sent"
    SUCCEEDED = "succeeded"
    GOAL_NOT_REACHED = "goal_not_reached"
    SEND_FAILED = "send_failed"
    OUTCOME_UNKNOWN = "outcome_unknown"


class Skip(StrEnum):
    """Why a ticket's handoff cues started no live intention."""

    FLAG_OFF = "flag_off"
    TICKET_NOT_OPEN = "ticket_not_open"
    SECURITY_HOLD = "security_hold"
    MASS_INCIDENT = "mass_incident"
    CUES_NOT_DONE = "cues_not_done"
    NO_PLAN_APPLIES = "no_plan_applies"
    PLAN_AMBIGUOUS = "plan_ambiguous"


class Split(StrEnum):
    TRAIN = "train"
    VALIDATION = "validation"
    HOLDOUT = "holdout"


class LoopState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class LoopStop(StrEnum):
    """Why the offline loop stopped revising."""

    ROUND_CAP = "round_cap"
    NO_GAIN = "no_gain"
    PERFECT = "perfect"
    TOO_FEW_CASES = "too_few_cases"
    DRAFTER_FAILED = "drafter_failed"


class PlanRefusal(StrEnum):
    NOT_FOUND = "plan_not_found"
    EXISTS = "plan_exists"
    CONTEXT_INVALID = "plan_context_invalid"
    NOT_DRAFT = "plan_not_draft"
    NOT_SHADOW = "plan_not_shadow"
    NOT_RETIRABLE = "plan_not_retirable"
    SHADOW_TOO_SHORT = "plan_shadow_too_short"
    REPLAY_FAILED = "plan_replay_failed"
    REASON_REQUIRED = "plan_reason_required"
    RUNBOOK_INVALID = "plan_runbook_invalid"
    LOOP_RUNNING = "plan_loop_running"
    CANNOT_OPERATE = "plan_cannot_operate"


class PlanError(CodedError):
    """A plan request core-api refuses."""
