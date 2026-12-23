"""The notification catalog: events, recipient kinds, channels, states and refusal codes (ADR-0033)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Channel(StrEnum):
    IN_APP = "in_app"
    EMAIL = "email"
    WEBHOOK = "webhook"


# Channels a matrix cell and a preference can name; webhooks go by subscription.
PERSON_CHANNELS = (Channel.IN_APP, Channel.EMAIL)


class RecipientKind(StrEnum):
    REQUESTER = "requester"
    ASSIGNEE = "assignee"
    TEAM_LEAD = "team_lead"
    TEAM_MEMBERS = "team_members"
    MANAGER = "manager"
    SECURITY = "security"
    WORKFLOW_ADMINS = "workflow_admins"
    KB_EDITORS = "kb_editors"
    INCIDENT_MANAGERS = "incident_managers"
    LINKED_REQUESTERS = "linked_requesters"
    PREVIOUS_ASSIGNEE = "previous_assignee"
    SUBJECT = "subject"


# Kinds whose notices open in the chat app rather than the admin console.
REQUESTER_KINDS = frozenset({RecipientKind.REQUESTER, RecipientKind.LINKED_REQUESTERS})


class MessageState(StrEnum):
    QUEUED = "queued"
    SENDING = "sending"
    DELIVERED = "delivered"
    FAILED = "failed"


class NotificationEvent(StrEnum):
    TICKET_RECEIVED = "ticket.received"
    TICKET_ASSIGNED = "ticket.assigned"
    TICKET_REASSIGNED = "ticket.reassigned"
    TICKET_UNASSIGNED = "ticket.unassigned"
    TICKET_PUBLIC_COMMENT = "ticket.public_comment"
    TICKET_REQUESTER_REPLIED = "ticket.requester_replied"
    TICKET_STATUS_CHANGED = "ticket.status_changed"
    TICKET_RESOLVED = "ticket.resolved"
    TICKET_REOPENED = "ticket.reopened"
    TICKET_RATED_LOW = "ticket.rated_low"
    SLA_WARNING = "sla.warning"
    SLA_BREACHED = "sla.breached"
    SLA_BREACHED_ESCALATED = "sla.breached_escalated"
    SLA_HOLIDAYS_MISSING = "sla.holidays_missing"
    TICKET_NO_LEAD = "ticket.no_lead"
    ASSIGNMENT_FAILED = "assignment.failed"
    SECURITY_ALERT = "security.alert"
    IDENTITY_BREAK_GLASS_USED = "identity.break_glass_used"
    INCIDENT_BROADCAST = "incident.broadcast"
    INCIDENT_PROPOSED = "incident.proposed"
    INCIDENT_SLA_BREACHED = "incident.sla_breached"
    INCIDENT_TICKET_NOT_CLOSED = "incident.ticket_not_closed"
    SECURITY_CREDENTIAL_EXPOSED = "security.credential_exposed"
    SECURITY_ACK_OVERDUE = "security.ack_overdue"
    KB_REVIEW_REQUESTED = "kb.review_requested"
    KB_AUTHORITY_NEEDED = "kb.authority_needed"
    KB_GAPS_READY = "kb.gaps_ready"
    ROLLOUT_FLAG_CHANGED = "rollout.flag_changed"
    ROLLOUT_GATE_UNMET = "rollout.gate_unmet"
    REPORT_WEEKLY = "report.weekly"
    RUNBOOK_STARTED = "runbook.started"
    RUNBOOK_FINISHED = "runbook.finished"
    PLAN_NEEDS_PERSON = "plan.needs_person"
    PLAN_PAUSED = "plan.paused"
    PLAN_PROGRESS = "plan.progress"
    ACCESS_GRANTED = "access.granted"
    ACCESS_GRANT_EXPIRING = "access.grant_expiring"
    ACCESS_REVIEW_ASSIGNED = "access.review_assigned"
    ACCESS_REVIEW_CLOSING = "access.review_closing"
    ORG_PERSON_MOVED = "org.person_moved"
    INFRA_CHANGE_ON_YOUR_RESOURCE = "infra.change_on_your_resource"
    TICKET_MOVED = "ticket.moved"
    TICKET_HANDED_OFF = "ticket.handed_off"
    TICKET_WORKFLOW_CHANGED = "ticket.workflow_changed"
    TICKET_BLOCKED = "ticket.blocked"
    TICKET_ESCALATED = "ticket.escalated"
    TICKET_PRIORITY_CHANGED = "ticket.priority_changed"
    TICKET_FIELD_CHANGED = "ticket.field_changed"
    TICKET_INTERNAL_NOTE = "ticket.internal_note"
    TICKET_IDLE = "ticket.idle"
    INCIDENT_CONFIRMED = "incident.confirmed"
    INCIDENT_RESOLVED = "incident.resolved"
    INCIDENT_TICKET_LINKED = "incident.ticket_linked"
    SECURITY_TICKET_RELEASED = "security.ticket_released"


class NotificationRefusal(StrEnum):
    MANDATORY_CELL = "mandatory_cell"
    REASON_REQUIRED = "reason_required"
    UNKNOWN_EVENT = "unknown_event"
    UNKNOWN_VARIABLE = "unknown_variable"
    WEBHOOK_HOST_REFUSED = "webhook_host_refused"
    NOTIFICATION_NOT_FOUND = "notification_not_found"
    SUBSCRIPTION_NOT_FOUND = "subscription_not_found"
    SUBSCRIBERS_ONLY_EVENT = "subscribers_only_event"


class FailureReason(StrEnum):
    """Why a message failed, at the start of its `last_error`."""

    TEMPLATE_ERROR = "template_error"
    NO_ADDRESS = "no_address"
    SEND_FAILED = "send_failed"
    SEND_REFUSED = "send_refused"
    PAYLOAD_ERROR = "payload_error"


@dataclass(frozen=True)
class Cell:
    """A default recipient and channel of an event; a mandatory one can't be turned off."""

    kind: RecipientKind
    channel: Channel
    mandatory: bool = False


@dataclass(frozen=True)
class EventSpec:
    """One catalog event: the feature that emits it, whether it emits yet, its cells, and whether
    only webhook subscribers get it."""

    owner: str
    active: bool
    label_en: str
    label_vi: str
    cells: tuple[Cell, ...]
    subscribers_only: bool = False

    def is_mandatory(self, channel: Channel) -> bool:
        return any(c.mandatory and c.channel is channel for c in self.cells)


def _cells(
    kinds: tuple[RecipientKind, ...],
    channels: tuple[Channel, ...],
    mandatory: tuple[Channel, ...] = (),
) -> tuple[Cell, ...]:
    return tuple(Cell(k, c, c in mandatory) for k in kinds for c in channels)


K = RecipientKind
BOTH = (Channel.IN_APP, Channel.EMAIL)
IN_APP = (Channel.IN_APP,)
E = NotificationEvent

# Spec F4 §f's catalog. Events of features not built yet stay inactive: nothing emits them.
CATALOG: dict[NotificationEvent, EventSpec] = {
    E.TICKET_RECEIVED: EventSpec(
        "F3", True, "Ticket received", "Đã nhận yêu cầu", _cells((K.REQUESTER,), BOTH)
    ),
    E.TICKET_ASSIGNED: EventSpec(
        "F2", True, "Ticket assigned", "Được giao yêu cầu", _cells((K.ASSIGNEE,), BOTH)
    ),
    E.TICKET_REASSIGNED: EventSpec(
        "F2",
        True,
        "Ticket reassigned",
        "Yêu cầu được giao lại",
        _cells((K.ASSIGNEE,), BOTH) + _cells((K.PREVIOUS_ASSIGNEE, K.TEAM_LEAD), IN_APP),
    ),
    E.TICKET_UNASSIGNED: EventSpec(
        "F2", True, "Ticket unassigned", "Yêu cầu chưa có người xử lý", _cells((K.TEAM_LEAD,), BOTH)
    ),
    E.TICKET_NO_LEAD: EventSpec(
        "F2",
        True,
        "Nobody has a ticket and its team has no lead",
        "Yêu cầu chưa có người xử lý và nhóm chưa có trưởng nhóm",
        _cells((K.MANAGER,), IN_APP),
    ),
    E.TICKET_PUBLIC_COMMENT: EventSpec(
        "F3",
        True,
        "Reply from support",
        "Phản hồi từ bộ phận hỗ trợ",
        _cells((K.REQUESTER,), BOTH),
    ),
    E.TICKET_REQUESTER_REPLIED: EventSpec(
        "F3", True, "Requester replied", "Người yêu cầu đã trả lời", _cells((K.ASSIGNEE,), BOTH)
    ),
    E.TICKET_STATUS_CHANGED: EventSpec(
        "F3", True, "Status changed", "Trạng thái thay đổi", _cells((K.REQUESTER,), IN_APP)
    ),
    E.TICKET_RESOLVED: EventSpec(
        "F3", True, "Ticket resolved", "Yêu cầu đã được giải quyết", _cells((K.REQUESTER,), BOTH)
    ),
    E.TICKET_REOPENED: EventSpec(
        "F3",
        True,
        "Ticket reopened",
        "Yêu cầu được mở lại",
        _cells((K.ASSIGNEE, K.TEAM_LEAD), IN_APP),
    ),
    E.TICKET_RATED_LOW: EventSpec(
        "F3", True, "Low rating", "Đánh giá thấp", _cells((K.TEAM_LEAD,), BOTH)
    ),
    E.SLA_WARNING: EventSpec(
        "F1",
        True,
        "SLA warning",
        "Cảnh báo SLA",
        _cells((K.ASSIGNEE,), BOTH) + _cells((K.TEAM_LEAD,), IN_APP),
    ),
    E.SLA_BREACHED: EventSpec(
        "F1", True, "SLA breached", "Vi phạm SLA", _cells((K.ASSIGNEE, K.TEAM_LEAD), BOTH)
    ),
    E.SLA_BREACHED_ESCALATED: EventSpec(
        "F1",
        True,
        "SLA breach escalated",
        "Vi phạm SLA được báo cấp trên",
        _cells((K.MANAGER,), BOTH),
    ),
    E.SLA_HOLIDAYS_MISSING: EventSpec(
        "F1",
        True,
        "Holiday calendar missing",
        "Thiếu lịch nghỉ lễ",
        _cells((K.WORKFLOW_ADMINS,), BOTH),
    ),
    E.ASSIGNMENT_FAILED: EventSpec(
        "F2", True, "Assignment failed", "Không giao được yêu cầu", _cells((K.TEAM_LEAD,), IN_APP)
    ),
    E.SECURITY_ALERT: EventSpec(
        "F5, F13, F8",
        True,
        "Security alert",
        "Cảnh báo bảo mật",
        _cells((K.SECURITY,), BOTH, mandatory=BOTH),
    ),
    E.IDENTITY_BREAK_GLASS_USED: EventSpec(
        "F13",
        True,
        "Break-glass sign-in",
        "Đăng nhập khẩn cấp",
        _cells((K.SECURITY,), BOTH, mandatory=BOTH),
    ),
    E.INCIDENT_BROADCAST: EventSpec(
        "F7",
        True,
        "Incident update",
        "Cập nhật sự cố",
        _cells((K.LINKED_REQUESTERS,), BOTH, mandatory=BOTH),
    ),
    E.INCIDENT_PROPOSED: EventSpec(
        "F7",
        True,
        "Incident proposed",
        "Đề xuất sự cố",
        _cells((K.INCIDENT_MANAGERS,), BOTH, mandatory=BOTH),
    ),
    E.INCIDENT_SLA_BREACHED: EventSpec(
        "F7", True, "Incident SLA breached", "Sự cố vi phạm SLA", _cells((K.MANAGER,), BOTH)
    ),
    E.INCIDENT_TICKET_NOT_CLOSED: EventSpec(
        "F7",
        True,
        "Ticket not closed with its incident",
        "Phiếu chưa đóng cùng sự cố",
        _cells((K.ASSIGNEE,), IN_APP),
    ),
    E.SECURITY_CREDENTIAL_EXPOSED: EventSpec(
        "F8",
        True,
        "Credential exposed",
        "Lộ thông tin đăng nhập",
        _cells((K.REQUESTER,), BOTH, mandatory=BOTH),
    ),
    E.SECURITY_ACK_OVERDUE: EventSpec(
        "F8",
        True,
        "Security alert unacknowledged",
        "Cảnh báo bảo mật chưa được xác nhận",
        _cells((K.SECURITY,), BOTH, mandatory=BOTH),
    ),
    E.KB_REVIEW_REQUESTED: EventSpec(
        "F6",
        True,
        "KB review requested",
        "Cần duyệt trang KB",
        _cells((K.KB_EDITORS, K.MANAGER), IN_APP),
    ),
    E.KB_AUTHORITY_NEEDED: EventSpec(
        "F6",
        True,
        "KB authority needed",
        "Cần cấp quyền trả lời tự động",
        _cells((K.MANAGER,), BOTH),
    ),
    E.KB_GAPS_READY: EventSpec(
        "F6", True, "KB gaps ready", "Danh sách thiếu KB", _cells((K.KB_EDITORS,), BOTH)
    ),
    E.ROLLOUT_FLAG_CHANGED: EventSpec(
        "F9",
        True,
        "Rollout changed",
        "Thay đổi triển khai",
        _cells((K.MANAGER, K.SECURITY), BOTH, mandatory=IN_APP),
    ),
    E.ROLLOUT_GATE_UNMET: EventSpec(
        "F9",
        True,
        "Rollout gate unmet",
        "Chưa đạt điều kiện triển khai",
        _cells((K.MANAGER,), BOTH),
    ),
    E.REPORT_WEEKLY: EventSpec(
        "F10", True, "Weekly report", "Báo cáo tuần", _cells((K.MANAGER,), (Channel.EMAIL,))
    ),
    E.RUNBOOK_FINISHED: EventSpec(
        "F12", True, "Runbook finished", "Runbook đã chạy xong", _cells((K.ASSIGNEE,), IN_APP)
    ),
    E.PLAN_NEEDS_PERSON: EventSpec(
        "F23",
        True,
        "A runbook plan needs a person",
        "Kế hoạch runbook cần người xử lý",
        _cells((K.ASSIGNEE, K.TEAM_LEAD, K.SUBJECT), IN_APP),
    ),
    E.PLAN_PAUSED: EventSpec(
        "F23",
        True,
        "A runbook plan stopped itself",
        "Kế hoạch runbook tự dừng",
        _cells((K.SUBJECT, K.MANAGER), IN_APP),
    ),
    E.PLAN_PROGRESS: EventSpec(
        "F23",
        True,
        "A watching runbook plan needs a decision",
        "Kế hoạch runbook đang theo dõi cần quyết định",
        _cells((K.SUBJECT,), IN_APP),
    ),
    E.ACCESS_GRANTED: EventSpec(
        "F14", True, "Access granted", "Được cấp quyền", _cells((K.SUBJECT,), BOTH)
    ),
    E.ACCESS_GRANT_EXPIRING: EventSpec(
        "F14", True, "Access expiring", "Quyền sắp hết hạn", _cells((K.SUBJECT,), BOTH)
    ),
    E.ACCESS_REVIEW_ASSIGNED: EventSpec(
        "F14",
        True,
        "Access review assigned",
        "Được giao rà soát quyền",
        _cells((K.SUBJECT,), BOTH),
    ),
    E.ACCESS_REVIEW_CLOSING: EventSpec(
        "F14",
        True,
        "Access review closing",
        "Đợt rà soát quyền sắp đóng",
        _cells((K.SUBJECT,), BOTH),
    ),
    E.ORG_PERSON_MOVED: EventSpec(
        "F14", True, "Moved department", "Chuyển phòng ban", _cells((K.SUBJECT,), IN_APP)
    ),
    E.INFRA_CHANGE_ON_YOUR_RESOURCE: EventSpec(
        "F17",
        True,
        "Support changed your resource",
        "Bộ phận hỗ trợ đã thay đổi tài nguyên của bạn",
        _cells((K.REQUESTER,), BOTH),
    ),
    **{
        event: EventSpec("F18", True, label_en, label_vi, (), subscribers_only=True)
        for event, label_en, label_vi in [
            (E.TICKET_MOVED, "Status changed (any)", "Trạng thái thay đổi (mọi lần)"),
            (E.TICKET_HANDED_OFF, "Handed off", "Đã chuyển cho bộ phận hỗ trợ"),
            (E.TICKET_WORKFLOW_CHANGED, "Workflow changed", "Quy trình thay đổi"),
            (E.TICKET_BLOCKED, "Ticket blocked", "Yêu cầu bị chặn"),
            (E.TICKET_ESCALATED, "Ticket escalated", "Yêu cầu được báo cấp trên"),
            (E.TICKET_PRIORITY_CHANGED, "Priority changed", "Mức ưu tiên thay đổi"),
            (E.TICKET_FIELD_CHANGED, "Custom field changed", "Trường tùy chỉnh thay đổi"),
            (E.TICKET_INTERNAL_NOTE, "Internal note added", "Thêm ghi chú nội bộ"),
            (E.TICKET_IDLE, "Idle in a status", "Nằm yên ở một trạng thái"),
            (E.INCIDENT_CONFIRMED, "Incident confirmed", "Sự cố được xác nhận"),
            (E.INCIDENT_RESOLVED, "Incident resolved", "Sự cố đã được giải quyết"),
            (E.INCIDENT_TICKET_LINKED, "Ticket linked to an incident", "Yêu cầu gắn với sự cố"),
            (E.SECURITY_TICKET_RELEASED, "Blocked ticket released", "Yêu cầu bị chặn được trả lại"),
            (E.RUNBOOK_STARTED, "Runbook started", "Runbook đã bắt đầu chạy"),
        ]
    },
}


def catalog_event(name: str) -> NotificationEvent | None:
    """The catalog event called `name`, or None."""
    try:
        return NotificationEvent(name)
    except ValueError:
        return None
