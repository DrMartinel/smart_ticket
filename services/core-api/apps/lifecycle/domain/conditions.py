"""Pure condition catalog and evaluator for workflow auto-transitions (F19, ADR-0063)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, TypeGuard

from apps.notifications.domain.vocabulary import NotificationEvent


class ConditionOp(StrEnum):
    EQ = "eq"
    NEQ = "neq"
    IN = "in"
    NOT_IN = "not_in"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    CONTAINS = "contains"
    IS_EMPTY = "is_empty"
    NOT_EMPTY = "not_empty"


@dataclass(frozen=True)
class ConditionPathSpec:
    path: str
    label: str
    value_type: str


# Fixed catalog of ticket & event payload paths available to auto-transition conditions (BR-F19-05).
CONDITION_PATHS: tuple[ConditionPathSpec, ...] = (
    ConditionPathSpec("ticket.status", "Ticket status key", "string"),
    ConditionPathSpec("ticket.status_kind", "Ticket status kind", "string"),
    ConditionPathSpec("ticket.category", "Ticket primary tag", "string"),
    ConditionPathSpec("ticket.tags", "Ticket tags", "list"),
    ConditionPathSpec("ticket.priority", "Ticket priority", "string"),
    ConditionPathSpec("ticket.assigned_team", "Assigned team slug", "string"),
    ConditionPathSpec("ticket.assignee", "Assignee username", "string"),
    ConditionPathSpec("ticket.customer_tier", "Customer tier", "string"),
    ConditionPathSpec("ticket.routing.branch", "Routing branch", "string"),
    ConditionPathSpec("ticket.routing.reason_code", "Routing reason code", "string"),
    ConditionPathSpec("ticket.held_by_security", "Held by security", "boolean"),
    ConditionPathSpec("ticket.text_withheld", "Text withheld", "boolean"),
    ConditionPathSpec("data.from", "Previous value / status", "string"),
    ConditionPathSpec("data.to", "New value / status", "string"),
    ConditionPathSpec("data.trigger", "Move trigger", "string"),
    ConditionPathSpec("data.by", "Actor username", "string"),
    ConditionPathSpec("data.status", "Event status key", "string"),
    ConditionPathSpec("data.business_minutes", "Idle business minutes", "number"),
    ConditionPathSpec("data.occurrence", "Repeating timer occurrence", "number"),
    ConditionPathSpec("data.timer", "Idle timer ID", "string"),
    ConditionPathSpec("data.kind", "SLA clock or alert kind", "string"),
    ConditionPathSpec("data.priority", "Event priority", "string"),
    ConditionPathSpec("data.severity", "Incident severity", "string"),
    ConditionPathSpec("data.rating", "Requester rating", "number"),
    ConditionPathSpec("data.reason", "Event reason", "string"),
)

_KNOWN_PATHS = frozenset(p.path for p in CONDITION_PATHS)
_FIELD_PATH_RE = re.compile(r"^field\.[^.\x00]+$")

# Events that carry a ticket and may drive a workflow event rule (UC-F19-04).
TICKET_EVENT_RULE_EVENTS: frozenset[NotificationEvent] = frozenset(
    {
        NotificationEvent.TICKET_RECEIVED,
        NotificationEvent.TICKET_ASSIGNED,
        NotificationEvent.TICKET_REASSIGNED,
        NotificationEvent.TICKET_UNASSIGNED,
        NotificationEvent.TICKET_PUBLIC_COMMENT,
        NotificationEvent.TICKET_REQUESTER_REPLIED,
        NotificationEvent.TICKET_STATUS_CHANGED,
        NotificationEvent.TICKET_RESOLVED,
        NotificationEvent.TICKET_REOPENED,
        NotificationEvent.TICKET_RATED_LOW,
        NotificationEvent.TICKET_MOVED,
        NotificationEvent.TICKET_HANDED_OFF,
        NotificationEvent.TICKET_WORKFLOW_CHANGED,
        NotificationEvent.TICKET_BLOCKED,
        NotificationEvent.TICKET_ESCALATED,
        NotificationEvent.TICKET_PRIORITY_CHANGED,
        NotificationEvent.TICKET_FIELD_CHANGED,
        NotificationEvent.TICKET_INTERNAL_NOTE,
        NotificationEvent.TICKET_IDLE,
        NotificationEvent.SLA_WARNING,
        NotificationEvent.SLA_BREACHED,
        NotificationEvent.SLA_BREACHED_ESCALATED,
        NotificationEvent.ASSIGNMENT_FAILED,
        NotificationEvent.INCIDENT_BROADCAST,
        NotificationEvent.INCIDENT_TICKET_LINKED,
        NotificationEvent.INCIDENT_TICKET_NOT_CLOSED,
        NotificationEvent.SECURITY_CREDENTIAL_EXPOSED,
        NotificationEvent.SECURITY_TICKET_RELEASED,
        NotificationEvent.RUNBOOK_STARTED,
        NotificationEvent.RUNBOOK_FINISHED,
        NotificationEvent.INFRA_CHANGE_ON_YOUR_RESOURCE,
    }
)

_UNARY_OPS = frozenset({ConditionOp.IS_EMPTY, ConditionOp.NOT_EMPTY})
_LIST_OPS = frozenset({ConditionOp.IN, ConditionOp.NOT_IN})
_NUMERIC_OPS = frozenset({ConditionOp.GT, ConditionOp.GTE, ConditionOp.LT, ConditionOp.LTE})


def _is_number(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_conditions(
    clauses: Sequence[Mapping[str, Any]],
    workflow_fields: set[str] | None = None,
) -> list[str]:
    """Returns validation errors for structured condition clauses; empty list means valid."""
    errors: list[str] = []
    for idx, clause in enumerate(clauses):
        if not isinstance(clause, Mapping):
            errors.append(f"condition[{idx}] must be an object")
            continue
        path = clause.get("path")
        op_raw = clause.get("op")
        value = clause.get("value")
        if not isinstance(path, str) or not path:
            errors.append(f"condition[{idx}].path is required")
        elif path not in _KNOWN_PATHS:
            if _FIELD_PATH_RE.match(path):
                fname = path.removeprefix("field.")
                if workflow_fields is not None and fname not in workflow_fields:
                    errors.append(f"condition[{idx}].path unknown custom field {fname!r}")
            else:
                errors.append(f"condition[{idx}].path {path!r} is not in the condition catalog")
        try:
            op = ConditionOp(str(op_raw))
        except ValueError:
            errors.append(f"condition[{idx}].op {op_raw!r} is not a supported operator")
            continue
        if op in _UNARY_OPS:
            continue
        if op in _LIST_OPS and not isinstance(value, list):
            errors.append(f"condition[{idx}].value must be a list for {op.value!r}")
        elif op in _NUMERIC_OPS and not _is_number(value):
            errors.append(f"condition[{idx}].value must be a number for {op.value!r}")
    return errors


def resolve_path(path: str, payload: Mapping[str, Any]) -> Any:
    """Looks up a dotted path (`ticket.priority`, `ticket.routing.branch`, `data.business_minutes`,
    `field.Severity`) in `payload`."""
    if path.startswith("field."):
        fields = payload.get("field")
        if isinstance(fields, Mapping):
            return fields.get(path.removeprefix("field."))
        return None
    current: Any = payload
    for part in path.split("."):
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        else:
            return None
    return current


def _is_empty_value(val: Any) -> bool:
    return val is None or val == "" or val == []


def evaluate_clause(clause: Mapping[str, Any], payload: Mapping[str, Any]) -> bool:
    actual = resolve_path(str(clause["path"]), payload)
    op = ConditionOp(str(clause["op"]))
    expected = clause.get("value")

    if op is ConditionOp.IS_EMPTY:
        return _is_empty_value(actual)
    if op is ConditionOp.NOT_EMPTY:
        return not _is_empty_value(actual)
    if op is ConditionOp.EQ:
        return bool(actual == expected)
    if op is ConditionOp.NEQ:
        return bool(actual != expected)
    if op is ConditionOp.IN:
        if not isinstance(expected, list):
            return False
        if isinstance(actual, list):
            return any(item in expected for item in actual)
        return actual in expected
    if op is ConditionOp.NOT_IN:
        if not isinstance(expected, list):
            return False
        if isinstance(actual, list):
            return all(item not in expected for item in actual)
        return actual not in expected
    if op is ConditionOp.CONTAINS:
        if isinstance(actual, str) and isinstance(expected, str):
            return expected.lower() in actual.lower()
        if isinstance(actual, list):
            return expected in actual
        return False
    if op in _NUMERIC_OPS:
        if not (_is_number(actual) and _is_number(expected)):
            return False
        if op is ConditionOp.GT:
            return float(actual) > float(expected)
        if op is ConditionOp.GTE:
            return float(actual) >= float(expected)
        if op is ConditionOp.LT:
            return float(actual) < float(expected)
        return float(actual) <= float(expected)
    return False


def evaluate_conditions(
    clauses: Sequence[Mapping[str, Any]],
    payload: Mapping[str, Any],
) -> bool:
    """Returns True when every clause in `clauses` holds against `payload`."""
    return all(evaluate_clause(c, payload) for c in clauses)
