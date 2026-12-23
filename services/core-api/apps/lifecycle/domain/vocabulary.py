"""The ticket lifecycle's states, triggers and failure codes (ADR-0028)."""

from __future__ import annotations

from enum import StrEnum


class PipelineStatus(StrEnum):
    """The statuses the triage pipeline moves a ticket into, reserved in every workflow."""

    NEW = "new"
    PENDING_REVIEW = "pending_review"
    BLOCKED = "blocked"
    ESCALATED = "escalated"
    AUTO_ROUTED = "auto_routed"
    REOPENED = "reopened"


# Statuses where the pipeline or the requester owns the ticket: no person moves it out.
TRIAGE_STATUSES = frozenset({PipelineStatus.NEW})

# Pipeline statuses a ticket is handed off at, the only ones it moves into the workflow its
# triggers choose from (ADR-0058, ADR-0061).
HANDOFF_STATUSES = frozenset(
    {
        PipelineStatus.AUTO_ROUTED,
        PipelineStatus.PENDING_REVIEW,
        PipelineStatus.ESCALATED,
        PipelineStatus.BLOCKED,
    }
)

# Pipeline statuses a person moves a handed-off ticket on from in the workflow it entered
# (ADR-0058, ADR-0061).
CATEGORY_WORKFLOW_STATUSES = (HANDOFF_STATUSES - {PipelineStatus.BLOCKED}) | {
    PipelineStatus.REOPENED
}


class CategoryWorkflowSkip(StrEnum):
    """Why a ticket stayed out of the workflow chosen at handoff, in `category_workflow_skipped`
    rows."""

    ALREADY_MOVED_ON = "already_moved_on"
    A_MOVE_IS_RUNNING = "a_move_is_running"
    ERROR = "error"


class Fallback(StrEnum):
    """What chose a ticket's workflow when no trigger matched (ADR-0058); `current` leaves it in
    the workflow it is in."""

    DEFAULT = "default"
    CURRENT = "current"


class TriggerRefusal(StrEnum):
    """Why a workflow trigger request is refused (ADR-0058)."""

    REASON_REQUIRED = "reason_required"
    TRIGGER_NOT_FOUND = "trigger_not_found"
    WORKFLOW_HAS_NO_WAY_OUT = "workflow_has_no_way_out"
    UNKNOWN_CATEGORY = "unknown_category"
    TRIGGERS_TIE = "triggers_tie"


class StatusKind(StrEnum):
    """What a workflow status means to the SLA, workload and resolution."""

    BACKLOG = "backlog"
    ACTIVE = "active"
    COMPLETED = "completed"


class Stage(StrEnum):
    """What a person does with a ticket now, and so what its page shows."""

    REVIEW = "review"
    WORK = "work"
    RESOLVE = "resolve"


# A new status's colour when none is given.
KIND_COLORS = {
    StatusKind.BACKLOG: "#6B7280",
    StatusKind.ACTIVE: "#3B82F6",
    StatusKind.COMPLETED: "#22C55E",
}

# The kind each pipeline status is seeded with.
PIPELINE_STATUS_KINDS = {
    PipelineStatus.NEW: StatusKind.BACKLOG,
    PipelineStatus.PENDING_REVIEW: StatusKind.ACTIVE,
    PipelineStatus.BLOCKED: StatusKind.ACTIVE,
    PipelineStatus.ESCALATED: StatusKind.ACTIVE,
    PipelineStatus.AUTO_ROUTED: StatusKind.ACTIVE,
    PipelineStatus.REOPENED: StatusKind.ACTIVE,
}


class TransitionPolicy(StrEnum):
    STRICT = "strict"
    OPEN = "open"


class Trigger(StrEnum):
    """Who or what asked for a status change."""

    CREATE = "create"
    MANUAL = "manual"
    ACTION = "action"
    SYSTEM = "system"
    FORCE = "force"
    EVENT = "event"


# Triggers whose moves are a person's, an action's or an event's, held to the workflow.
GOVERNED_TRIGGERS = frozenset({Trigger.MANUAL, Trigger.ACTION, Trigger.FORCE, Trigger.EVENT})


class EventRuleOutcome(StrEnum):
    """Outcome of running a workflow event rule for one domain event (F19)."""

    QUEUED = "queued"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    STALE = "stale"


class EventRuleRefusal(StrEnum):
    """Why a workflow event rule configuration request is refused (F19 §h.2)."""

    TRIAGE_STATUS = "event_rule_triage_status"
    EVENT_HAS_NO_TICKET = "event_rule_event_has_no_ticket"
    CONDITION_INVALID = "event_rule_condition_invalid"
    STATUS_UNKNOWN = "event_rule_status_unknown"
    ACTIONS_INVALID = "event_rule_actions_invalid"
    NOT_FOUND = "event_rule_not_found"
    REASON_REQUIRED = "reason_required"


class IdleTimerRefusal(StrEnum):
    """Why an idle timer configuration request is refused."""

    STATUS_UNKNOWN = "idle_timer_status_unknown"
    EXISTS = "idle_timer_exists"
    NOT_FOUND = "idle_timer_not_found"
    REASON_REQUIRED = "reason_required"


class TransferState(StrEnum):
    PENDING = "pending"
    COMMITTED = "committed"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


OPEN_TRANSFER_STATES = (TransferState.PENDING, TransferState.COMMITTED)


class Direction(StrEnum):
    FORWARD = "forward"
    REVERSE = "reverse"


class Position(StrEnum):
    """When a transition's action runs relative to the status change."""

    BEFORE = "before"
    AFTER = "after"
    BOTH = "both"


class Phase(StrEnum):
    """The stage of a transfer or field event an action run belongs to, in run order."""

    BEFORE = "before"
    ENTER = "enter"
    AFTER = "after"
    EVENT = "event"


TRANSFER_PHASES = (Phase.BEFORE, Phase.ENTER, Phase.AFTER)


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


DONE_RUN_STATES = (RunState.SUCCEEDED, RunState.SKIPPED)


class FailureCode(StrEnum):
    """Why a transfer, action run or request failed: the failed-transfer queue groups by it."""

    STATUS_NOT_IN_WORKFLOW = "status_not_in_workflow"
    PIPELINE_STATUS_TARGET = "pipeline_status_target"
    PIPELINE_STATUS_LOCKED = "pipeline_status_locked"
    TICKET_IN_TRIAGE = "ticket_in_triage"
    TICKET_IN_REVIEW = "ticket_in_review"
    TRANSITION_NOT_ALLOWED = "transition_not_allowed"
    TRANSITION_EXISTS = "transition_exists"
    RULE_VIOLATION = "rule_violation"
    TICKET_TRANSFORMING = "ticket_transforming"
    VERSION_CONFLICT = "version_conflict"
    STATUS_IN_USE = "status_in_use"
    WORKFLOW_IN_USE = "workflow_in_use"
    WORKFLOW_HAS_NO_WAY_OUT = "workflow_has_no_way_out"
    FIELD_IN_USE = "field_in_use"
    UNMAPPED_STATUSES = "unmapped_statuses"
    INVALID_CONFIG = "invalid_config"
    NAME_TAKEN = "name_taken"
    CONFLICT = "conflict"
    INVALID_FIELD_VALUE = "invalid_field_value"
    NOTHING_TO_RETRY = "nothing_to_retry"
    TRANSFER_IN_PROGRESS = "transfer_in_progress"
    NOT_FOUND = "not_found"
    SAME_WORKFLOW = "same_workflow"
    STALE_TRANSFER = "stale_transfer"
    NOT_AWAITING = "not_awaiting"
    BAD_CALLBACK_TOKEN = "bad_callback_token"
    INVALID_PARAM = "invalid_param"
    ACTION_FAILED = "action_failed"
    ACTION_CRASHED = "action_crashed"
    ACTION_ABORTED = "action_aborted"
    APPROVAL_REJECTED = "approval_rejected"
    APPROVAL_EXPIRED = "approval_expired"
    CALLBACK_FAILED = "callback_failed"
    CALLBACK_TIMEOUT = "callback_timeout"
    RUN_TIMEOUT = "run_timeout"
    AUTOMATION_DEPTH_EXCEEDED = "automation_depth_exceeded"
    SUPERSEDED_BY_PIPELINE = "superseded_by_pipeline"
    WEBHOOK_HOST_REFUSED = "webhook_host_refused"


class ActionCode(StrEnum):
    """The actions a status, transition or field event can run."""

    SET_FIELD = "set_field"
    CLEAR_FIELD = "clear_field"
    ASSIGN_USER = "assign_user"
    ASSIGN_TEAM = "assign_team"
    SET_SLA = "set_sla"
    SET_PRIORITY = "set_priority"
    ADD_COMMENT = "add_comment"
    MOVE_STATUS = "move_status"
    CHANGE_WORKFLOW = "change_workflow"
    SEND_EMAIL = "send_email"
    CALL_WEBHOOK = "call_webhook"
    TRIGGER_N8N = "trigger_n8n"
