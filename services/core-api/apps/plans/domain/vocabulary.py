"""Runbook plans: their goals, states, intentions and refusals (F23, ADR-0079)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from apps.core.errors import CodedError


class Goal(StrEnum):
    """What a plan brings about; each has a success condition in `goals.py`."""

    SERVER_RUNNING = "server_running"
    SERVER_RECOVERED = "server_recovered"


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


# The states that end with a person having to look.
FAILED_STATES = frozenset(
    {
        IntentionState.GOAL_NOT_REACHED,
        IntentionState.SEND_FAILED,
        IntentionState.OUTCOME_UNKNOWN,
    }
)


class Skip(StrEnum):
    """Why a ticket's handoff cues started no live intention."""

    FLAG_OFF = "flag_off"
    TICKET_NOT_OPEN = "ticket_not_open"
    SECURITY_HOLD = "security_hold"
    MASS_INCIDENT = "mass_incident"
    NOT_FIRST_HANDOFF = "not_first_handoff"
    CUES_NOT_DONE = "cues_not_done"
    CUES_STALE = "cues_stale"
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


class LoopChoice(StrEnum):
    """What a person did with a finished loop run's suggestion."""

    NONE = ""
    USED = "used"
    KEPT = "kept"


class LoopStop(StrEnum):
    """Why the offline loop stopped revising."""

    ROUND_CAP = "round_cap"
    NO_GAIN = "no_gain"
    PERFECT = "perfect"
    TOO_FEW_CASES = "too_few_cases"
    DRAFTER_FAILED = "drafter_failed"
    # The conditions only a person may change leave no room for another.
    NO_ROOM = "no_room"


class TestOutcome(StrEnum):
    """How a version's newest test on past tickets came out."""

    __test__ = False

    NONE = "none"
    PASSED = "passed"
    # It made no mistake; there are too few past tickets to prove it.
    MORE_TICKETS = "more_tickets"
    FAILED = "failed"


class Told(StrEnum):
    """What the people behind a watching version were last told about it."""

    READY = "ready"
    WRONG = "wrong"


class LiveBlocker(StrEnum):
    """What still keeps a shadow version from being turned live."""

    SHADOW_DAYS = "shadow_days"
    FEW_MATCHES = "few_matches"
    WRONG_PICKS = "wrong_picks"
    RUNBOOK_OFF = "runbook_off"


class StaffChoice(StrEnum):
    """What staff did about a server a watching version picked."""

    # The ticket is not resolved yet.
    WAITING = "waiting"
    SAME = "same"
    NOT_STARTED = "not_started"
    REOPENED = "reopened"
    # Started without the runbook, so the ticket doesn't count.
    ANOTHER_WAY = "another_way"


@dataclass(frozen=True)
class ShadowPick:
    """A server a watching version would have started, and what staff did about it."""

    ticket: str
    resource_id: str
    resource_name: str | None
    created_at: datetime
    staff: StaffChoice


@dataclass(frozen=True)
class ShadowRecord:
    """A shadow version's picks on resolved real tickets against what staff did."""

    right: int
    wrong_tickets: list[str]
    needed: int


@dataclass(frozen=True)
class Preview:
    """What a context would have done on past tickets, the final test's left out."""

    problems: list[str]
    tickets: int = 0
    right: int = 0
    wrong: int = 0
    missed: int = 0
    wrong_tickets: tuple[str, ...] = ()
    # Conditions, by position, that change the answer on too few tickets to be kept.
    idle: tuple[int, ...] = ()


@dataclass(frozen=True)
class Readiness:
    """What the past tickets hold to test a goal's plans on, whatever their conditions."""

    goal: Goal
    runbook: str
    # Solved tickets with their handoff cues.
    tickets: int
    # In the final test: tickets where starting the server was right, and where it was wrong.
    right: int
    right_needed: int
    wrong: int
    wrong_needed: int
    # Whether the older tickets hold a right start to learn conditions from.
    can_suggest: bool
    # Real tickets a run of the runbook was the right fix on, and how many a first draft needs.
    runs: int
    runs_needed: int
    has_plan: bool

    @property
    def can_draft(self) -> bool:
        return not self.has_plan and self.runs >= self.runs_needed

    @property
    def can_test(self) -> bool:
        return self.right >= self.right_needed and self.wrong >= self.wrong_needed


@dataclass(frozen=True)
class LiveResults:
    """How a version's live runs ended."""

    started: int
    worked: int
    needs_person: int
    running: int


class PlanRefusal(StrEnum):
    NOT_FOUND = "plan_not_found"
    EXISTS = "plan_exists"
    CONTEXT_INVALID = "plan_context_invalid"
    NOT_DRAFT = "plan_not_draft"
    NOT_SHADOW = "plan_not_shadow"
    NOT_RETIRABLE = "plan_not_retirable"
    SHADOW_TOO_SHORT = "plan_shadow_too_short"
    SHADOW_UNPROVEN = "plan_shadow_unproven"
    REPLAY_FAILED = "plan_replay_failed"
    REASON_REQUIRED = "plan_reason_required"
    RUNBOOK_INVALID = "plan_runbook_invalid"
    LOOP_RUNNING = "plan_loop_running"
    FEW_RUNS = "plan_few_runs"
    LOOP_NOT_DONE = "plan_loop_not_done"
    NO_SUGGESTION = "plan_no_suggestion"
    CHANGED = "plan_changed"
    CANNOT_OPERATE = "plan_cannot_operate"
    RIVAL_LIVE = "plan_rival_live"
    NOT_TAKEABLE = "plan_not_takeable"


class PlanError(CodedError):
    """A plan request core-api refuses."""
