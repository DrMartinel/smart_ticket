"""Rollout flags and gates: their states and refusals (F9, ADR-0035)."""

from __future__ import annotations

from enum import StrEnum

from apps.core.errors import CodedError


class FlagBranch(StrEnum):
    """The automated branch families a flag turns live, the agent on each surface (F15), a
    ticket's cues (F17 §o), its similar resolved tickets (F20), its catch-up brief (F21), reply
    drafts (F22) and runbook plans (F23, ADR-0079)."""

    AUTO_ROUTE = "auto_route"
    AGENT_CHAT = "agent_chat"
    AGENT_CONSOLE = "agent_console"
    TICKET_CUES = "ticket_cues"
    SOLVED_BEFORE = "solved_before"
    CATCH_UP_BRIEF = "catch_up_brief"
    REPLY_DRAFTING = "reply_drafting"
    RUNBOOK_AUTO = "runbook_auto"


class FlagState(StrEnum):
    OFF = "off"
    ON = "on"


# The flag that holds back each routing branch; a branch not named here has none (ADR-0051).
BRANCH_FLAG = {
    "auto_route": FlagBranch.AUTO_ROUTE,
}


class RequestState(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class Comparator(StrEnum):
    LT = "lt"
    GTE = "gte"


class GateMetric(StrEnum):
    # Shadow auto_route decisions a reviewer rerouted ÷ those a reviewer decided.
    REROUTE_RATE = "reroute_rate"


class RolloutRefusal(StrEnum):
    NO_SUCH_BRANCH = "no_such_branch"
    ALREADY_ON = "already_on"
    ALREADY_OFF = "already_off"
    ALREADY_REQUESTED = "already_requested"
    SELF_APPROVAL = "self_approval"
    ALREADY_APPROVED_BY_YOU = "already_approved_by_you"
    OVERRIDE_REASON_REQUIRED = "override_reason_required"
    REASON_REQUIRED = "reason_required"
    NOT_PENDING = "not_pending"
    NOT_A_MANAGER = "not_a_manager"
    NOT_FOUND = "not_found"


class RolloutError(CodedError):
    """A rollout request core-api refuses."""
