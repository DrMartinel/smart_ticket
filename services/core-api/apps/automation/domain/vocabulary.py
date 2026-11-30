"""The automation principals' states, refusal codes and the permissions they may hold (F18,
ADR-0062)."""

from __future__ import annotations

from enum import StrEnum

from apps.accounts.domain.catalog import Permission

# Headers an automation's call carries: its token's scheme, the event it reacts to, and the key
# that makes it safe to send twice.
AUTOMATION_SCHEME = "Automation"
EVENT_HEADER = "X-Automation-Event"
IDEMPOTENCY_HEADER = "Idempotency-Key"


class PrincipalState(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REVOKED = "revoked"


class TokenState(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


class AutomationRefusal(StrEnum):
    """Why an automation request is refused (F18 §h.4)."""

    AUTOMATION_TIER_NONE = "automation_tier_none"
    AUTOMATION_OFF = "automation_off"
    AUTOMATION_LOOP = "automation_loop"
    AUTOMATION_SECURITY_HOLD = "automation_security_hold"
    AUTOMATION_TOKEN_REVOKED = "automation_token_revoked"
    AUTOMATION_RATE_LIMITED = "automation_rate_limited"
    AUTOMATION_UNKNOWN_EVENT = "automation_unknown_event"
    PERMISSION_NOT_GRANTABLE = "permission_not_grantable"
    IDEMPOTENCY_CONFLICT = "idempotency_conflict"
    REASON_REQUIRED = "reason_required"
    PRINCIPAL_NOT_FOUND = "principal_not_found"
    PRINCIPAL_NAME_INVALID = "principal_name_invalid"
    PRINCIPAL_NAME_TAKEN = "principal_name_taken"
    PRINCIPAL_REVOKED = "principal_revoked"
    TIMER_NOT_FOUND = "timer_not_found"
    TIMER_STATUS_UNKNOWN = "timer_status_unknown"
    TIMER_EXISTS = "timer_exists"


# What the services behind those routes check beyond the route's permission: team supervision
# (`change_priority`, `reassign`) and working every category (`check_category_scope`).
SERVICE_CHECKS = frozenset({Permission.TEAMS_SUPERVISE, Permission.TICKETS_ALL_CATEGORIES})

# Every permission an automation principal may hold: what the routes with an automation tier
# need, and SERVICE_CHECKS (BR-F18-04).
GRANTABLE = frozenset(
    {
        Permission.TICKETS_READ,
        Permission.TICKETS_MOVE,
        Permission.TICKETS_FIELDS_WRITE,
        Permission.TICKETS_COMMENT,
        Permission.TICKETS_REASSIGN,
        Permission.TICKETS_PRIORITY,
        Permission.WORKFLOWS_READ,
    }
    | SERVICE_CHECKS
)
