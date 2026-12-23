"""The default subject and body of each notice, per language, and the variables a template may name."""

from __future__ import annotations

from apps.accounts.models import Language
from apps.lifecycle.utils.templates import VARIABLES, placeholders
from apps.notifications.domain.vocabulary import CATALOG, NotificationEvent

# Notice variables on top of the lifecycle's masked ticket and transfer variables.
NOTICE_VARIABLES: dict[str, str] = {
    "notice.event": "The event's label",
    "notice.actor": "Who caused the event: a username, or 'system'",
    "notice.reason": "A reason code, e.g. a security alert's",
    "notice.detail": "Extra detail the event carries, never quarantined PII",
    "notice.message": "A message the event carries, e.g. an approval's question",
    "notice.previousAssignee": "The assignee before a reassignment",
    "notice.link": "The page the notice opens",
}

TEMPLATE_VARIABLES: dict[str, str] = {**VARIABLES, **NOTICE_VARIABLES}

E = NotificationEvent
VI, EN = Language.VI, Language.EN

# (subject, body) per event and language; in-app and email share them unless overridden.
DEFAULTS: dict[NotificationEvent, dict[Language, tuple[str, str]]] = {
    E.TICKET_RECEIVED: {
        VI: (
            "Đã nhận yêu cầu {{ticket.id}}: {{ticket.subject}}",
            "Bộ phận hỗ trợ đã nhận yêu cầu của bạn. Theo dõi tại {{notice.link}}",
        ),
        EN: (
            "We received {{ticket.id}}: {{ticket.subject}}",
            "Support has your request. Follow it at {{notice.link}}",
        ),
    },
    E.TICKET_PUBLIC_COMMENT: {
        VI: (
            "Phản hồi mới cho {{ticket.id}}: {{ticket.subject}}",
            "{{notice.actor}}: {{notice.message}}\n\nTrả lời tại {{notice.link}}",
        ),
        EN: (
            "New reply on {{ticket.id}}: {{ticket.subject}}",
            "{{notice.actor}}: {{notice.message}}\n\nAnswer at {{notice.link}}",
        ),
    },
    E.TICKET_REQUESTER_REPLIED: {
        VI: (
            "{{notice.actor}} đã trả lời {{ticket.id}}",
            "{{notice.message}}\n\n{{ticket.subject}}",
        ),
        EN: (
            "{{notice.actor}} replied on {{ticket.id}}",
            "{{notice.message}}\n\n{{ticket.subject}}",
        ),
    },
    E.TICKET_STATUS_CHANGED: {
        VI: (
            "{{ticket.id}} đang chờ bạn phản hồi",
            "Bộ phận hỗ trợ cần thêm thông tin từ bạn: {{notice.link}}",
        ),
        EN: (
            "{{ticket.id}} is waiting for you",
            "Support needs more from you: {{notice.link}}",
        ),
    },
    E.TICKET_RESOLVED: {
        VI: (
            "Đã giải quyết {{ticket.id}}: {{ticket.subject}}",
            "Yêu cầu của bạn đã được giải quyết. Đánh giá hoặc mở lại tại {{notice.link}}",
        ),
        EN: (
            "Resolved: {{ticket.id}} — {{ticket.subject}}",
            "Your request is resolved. Rate it or reopen it at {{notice.link}}",
        ),
    },
    E.TICKET_REOPENED: {
        VI: (
            "{{ticket.id}} được mở lại: {{ticket.subject}}",
            "Người yêu cầu mở lại: {{notice.message}}",
        ),
        EN: (
            "{{ticket.id}} reopened: {{ticket.subject}}",
            "The requester reopened it: {{notice.message}}",
        ),
    },
    E.TICKET_RATED_LOW: {
        VI: (
            "Đánh giá thấp ({{notice.reason}}/5): {{ticket.id}}",
            "{{notice.message}}\n\nNgười xử lý {{ticket.assignee}}. {{ticket.subject}}",
        ),
        EN: (
            "Low rating ({{notice.reason}}/5): {{ticket.id}}",
            "{{notice.message}}\n\nAssignee {{ticket.assignee}}. {{ticket.subject}}",
        ),
    },
    E.TICKET_ASSIGNED: {
        VI: ("Bạn được giao {{ticket.id}}: {{ticket.subject}}", "{{ticket.body}}"),
        EN: ("Assigned to you: {{ticket.id}} — {{ticket.subject}}", "{{ticket.body}}"),
    },
    E.TICKET_REASSIGNED: {
        VI: (
            "{{ticket.id}} được giao lại cho {{ticket.assignee}}: {{ticket.subject}}",
            "Trước đó: {{notice.previousAssignee}}. Người giao: {{notice.actor}}. "
            "Lý do: {{notice.reason}} {{notice.detail}}\n\n{{ticket.body}}",
        ),
        EN: (
            "{{ticket.id}} reassigned to {{ticket.assignee}}: {{ticket.subject}}",
            "Previously: {{notice.previousAssignee}}. By: {{notice.actor}}. "
            "Reason: {{notice.reason}} {{notice.detail}}\n\n{{ticket.body}}",
        ),
    },
    E.TICKET_UNASSIGNED: {
        VI: (
            "{{ticket.id}} chưa có người xử lý: {{ticket.subject}}",
            "Đang chờ trong hàng đợi của nhóm {{ticket.assignedTeam}}. "
            "Người nhận trước: {{notice.previousAssignee}}.",
        ),
        EN: (
            "{{ticket.id}} has no assignee: {{ticket.subject}}",
            "Waiting in team {{ticket.assignedTeam}}'s queue. "
            "Previous assignee: {{notice.previousAssignee}}.",
        ),
    },
    E.TICKET_NO_LEAD: {
        VI: (
            "{{ticket.id}} chưa có người xử lý: {{ticket.subject}}",
            "Nhóm {{ticket.assignedTeam}} chưa có trưởng nhóm để báo.",
        ),
        EN: (
            "{{ticket.id}} has no assignee: {{ticket.subject}}",
            "Team {{ticket.assignedTeam}} has no lead to tell.",
        ),
    },
    E.ASSIGNMENT_FAILED: {
        VI: (
            "Không giao được {{ticket.id}}: {{notice.reason}}",
            "{{notice.detail}}. Yêu cầu đang ở nhóm {{ticket.assignedTeam}}.",
        ),
        EN: (
            "Couldn't assign {{ticket.id}}: {{notice.reason}}",
            "{{notice.detail}}. The ticket is with team {{ticket.assignedTeam}}.",
        ),
    },
    E.SLA_WARNING: {
        VI: (
            "Sắp hết hạn SLA ({{notice.reason}}): {{ticket.id}}",
            "Hạn {{notice.detail}}. {{ticket.subject}}",
        ),
        EN: (
            "SLA due soon ({{notice.reason}}): {{ticket.id}}",
            "Due {{notice.detail}}. {{ticket.subject}}",
        ),
    },
    E.SLA_BREACHED: {
        VI: (
            "Quá hạn SLA ({{notice.reason}}): {{ticket.id}}",
            "Hạn là {{notice.detail}}. {{ticket.subject}}",
        ),
        EN: (
            "SLA breached ({{notice.reason}}): {{ticket.id}}",
            "It was due {{notice.detail}}. {{ticket.subject}}",
        ),
    },
    E.SLA_BREACHED_ESCALATED: {
        VI: (
            "Quá hạn SLA kéo dài ({{notice.reason}}): {{ticket.id}}",
            "Hạn là {{notice.detail}}. Nhóm {{ticket.assignedTeam}}, người xử lý "
            "{{ticket.assignee}}. {{ticket.subject}}",
        ),
        EN: (
            "SLA breach escalated ({{notice.reason}}): {{ticket.id}}",
            "It was due {{notice.detail}}. Team {{ticket.assignedTeam}}, assignee "
            "{{ticket.assignee}}. {{ticket.subject}}",
        ),
    },
    E.SLA_HOLIDAYS_MISSING: {
        VI: (
            "Chưa nhập ngày nghỉ lễ năm {{notice.reason}}",
            "{{notice.detail}}. Hãy nhập lịch nghỉ trước khi hết năm.",
        ),
        EN: (
            "Holidays for {{notice.reason}} not entered",
            "{{notice.detail}}. Enter them before the year ends.",
        ),
    },
    E.SECURITY_CREDENTIAL_EXPOSED: {
        VI: (
            "Hãy đổi mật khẩu ngay: {{ticket.id}}",
            "Bạn đã gửi mật khẩu trong phiếu {{ticket.id}}. Hãy đổi mật khẩu ngay. "
            "Bộ phận bảo mật đã che thông tin này; đừng gửi lại mật khẩu trong phiếu.",
        ),
        EN: (
            "Change your password now: {{ticket.id}}",
            "You sent a password in ticket {{ticket.id}}. Change it now. Security has hidden it; "
            "never send a password in a ticket.",
        ),
    },
    E.SECURITY_ACK_OVERDUE: {
        VI: (
            "Cảnh báo bảo mật chưa được xác nhận: {{notice.reason}}",
            "Quá hạn xác nhận ({{notice.detail}}). {{ticket.id}}",
        ),
        EN: (
            "Security alert not acknowledged: {{notice.reason}}",
            "Acknowledgement overdue ({{notice.detail}}). {{ticket.id}}",
        ),
    },
    E.ROLLOUT_FLAG_CHANGED: {
        VI: ("Triển khai thay đổi: {{notice.reason}}", "{{notice.actor}}: {{notice.message}}"),
        EN: ("Rollout changed: {{notice.reason}}", "{{notice.actor}}: {{notice.message}}"),
    },
    E.ROLLOUT_GATE_UNMET: {
        VI: (
            "Điều kiện triển khai không còn đạt: {{notice.reason}}",
            "Nhánh {{notice.reason}} đang bật nhưng chưa đạt: {{notice.detail}}. Cân nhắc tắt.",
        ),
        EN: (
            "Rollout gate no longer met: {{notice.reason}}",
            "{{notice.reason}} is on but no longer meets: {{notice.detail}}. Consider turning it off.",
        ),
    },
    E.SECURITY_ALERT: {
        VI: ("Cảnh báo bảo mật: {{notice.reason}}", "{{notice.detail}}"),
        EN: ("Security alert: {{notice.reason}}", "{{notice.detail}}"),
    },
    E.REPORT_WEEKLY: {
        VI: (
            "Báo cáo tuần {{notice.reason}}",
            "{{notice.message}}\n\nXem chi tiết: {{notice.link}}",
        ),
        EN: ("Weekly report {{notice.reason}}", "{{notice.message}}\n\nDetails: {{notice.link}}"),
    },
    E.IDENTITY_BREAK_GLASS_USED: {
        VI: (
            "Đăng nhập khẩn cấp: {{notice.actor}}",
            "Tài khoản khẩn cấp {{notice.actor}} vừa đăng nhập ({{notice.detail}}).",
        ),
        EN: (
            "Break-glass sign-in: {{notice.actor}}",
            "The break-glass account {{notice.actor}} just signed in ({{notice.detail}}).",
        ),
    },
}

DEFAULTS |= {
    E.ACCESS_GRANTED: {
        VI: ("Bạn được cấp quyền: {{notice.detail}}", "{{notice.actor}}: {{notice.reason}}"),
        EN: ("You were granted {{notice.detail}}", "{{notice.actor}}: {{notice.reason}}"),
    },
    E.ACCESS_GRANT_EXPIRING: {
        VI: ("Quyền sắp hết hạn: {{notice.detail}}", "{{notice.message}}"),
        EN: ("Your access is ending: {{notice.detail}}", "{{notice.message}}"),
    },
    E.ACCESS_REVIEW_ASSIGNED: {
        VI: ("Rà soát quyền: {{notice.detail}}", "{{notice.message}}\n\n{{notice.link}}"),
        EN: ("Access review: {{notice.detail}}", "{{notice.message}}\n\n{{notice.link}}"),
    },
    E.ACCESS_REVIEW_CLOSING: {
        VI: ("Đợt rà soát sắp đóng: {{notice.detail}}", "{{notice.message}}\n\n{{notice.link}}"),
        EN: ("Access review closing: {{notice.detail}}", "{{notice.message}}\n\n{{notice.link}}"),
    },
    E.ORG_PERSON_MOVED: {
        VI: ("Bạn đã chuyển sang {{notice.detail}}", "{{notice.actor}}: {{notice.reason}}"),
        EN: ("You moved to {{notice.detail}}", "{{notice.actor}}: {{notice.reason}}"),
    },
    E.PLAN_PAUSED: {
        VI: ("Kế hoạch tự động đã tự dừng", "{{notice.message}}"),
        EN: ("An automatic plan stopped itself", "{{notice.message}}"),
    },
    E.PLAN_PROGRESS: {
        VI: ("Kế hoạch tự động cần bạn quyết định", "{{notice.message}}"),
        EN: ("An automatic plan needs your decision", "{{notice.message}}"),
    },
    E.PLAN_NEEDS_PERSON: {
        VI: ("Tự động khắc phục cần người xử lý: {{ticket.id}}", "{{notice.message}}"),
        EN: ("Automatic fix needs a person: {{ticket.id}}", "{{notice.message}}"),
    },
    E.INFRA_CHANGE_ON_YOUR_RESOURCE: {
        VI: (
            "Bộ phận hỗ trợ đã thay đổi {{notice.message}} ({{ticket.id}})",
            "{{notice.actor}} đã thực hiện {{notice.detail}} trên {{notice.message}} khi xử lý "
            "{{ticket.id}}: {{ticket.subject}}",
        ),
        EN: (
            "Support changed {{notice.message}} ({{ticket.id}})",
            "{{notice.actor}} made a change ({{notice.detail}}) to {{notice.message}} while "
            "working on {{ticket.id}}: {{ticket.subject}}",
        ),
    },
}


def default_template(event: NotificationEvent, language: Language) -> tuple[str, str]:
    """The built-in subject and body; an event without one names its label and ticket."""
    if event in DEFAULTS:
        return DEFAULTS[event][language]
    spec = CATALOG[event]
    label = spec.label_vi if language is Language.VI else spec.label_en
    return f"{label}: {{{{ticket.id}}}}", "{{ticket.subject}}"


def unknown_variables(*texts: str) -> list[str]:
    """The placeholders in `texts` no notice can fill."""
    return [
        path
        for path in placeholders(list(texts))
        if path not in TEMPLATE_VARIABLES and not path.startswith("field.")
    ]
