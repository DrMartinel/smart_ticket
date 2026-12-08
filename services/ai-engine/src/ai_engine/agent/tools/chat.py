"""The employee's tools, on the chat surface (spec F15 §h.1)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from ai_engine.agent.tools.projection import MASKED_LEVELS, WITHHELD, handle, ref, untrusted
from ai_engine.agent.tools.tool import Context, PublicIdIn, Tier, Tool, ToolInput

_ROW_FIELDS = (
    "public_id",
    "subject_masked",
    "source",
    "status_label",
    "team",
    "resolution_due_at",
    "sla_paused",
    "unread_comments",
    "created_at",
    "resolved_at",
    "can_reopen_until",
    "rating",
)


def own_text(text: str | None, pii_level: str | None) -> str | None:
    """The employee's own ticket text, withheld unless its masking succeeded."""
    return text if pii_level in MASKED_LEVELS else WITHHELD


def my_ticket_row(row: Any, context: Context) -> dict[str, Any]:
    """One of the employee's tickets, as a list row, with its ref labelled by its id and the
    employee's own subject."""
    projected = {name: row.get(name) for name in _ROW_FIELDS}
    subject = own_text(row.get("subject_masked"), row.get("pii_level"))
    projected["subject_masked"] = subject
    public_id = row.get("public_id")
    if not public_id:
        return projected
    label = f"{public_id} · {subject}" if subject and subject != WITHHELD else public_id
    return {"ref": ref(context, "ticket", public_id, label), **projected}


def my_tickets(body: Any, context: Context) -> dict[str, Any]:
    """The employee's tickets, open and recent."""
    return {
        "open": [my_ticket_row(r, context) for r in body.get("open", [])],
        "recent": [my_ticket_row(r, context) for r in body.get("recent", [])],
        "more_before": body.get("more_before"),
    }


def my_ticket(body: Any, context: Context) -> dict[str, Any]:
    """One of the employee's tickets with its thread."""
    thread = []
    for comment in body.get("thread", []):
        text = comment.get("body_masked")
        if comment.get("state") != "shown":
            shown: Any = WITHHELD
        elif comment.get("mine"):
            shown = text
        else:
            shown = untrusted(text)
        thread.append(
            {
                "author_kind": comment.get("author_kind"),
                "mine": comment.get("mine", False),
                "state": comment.get("state"),
                "body_masked": shown,
                "created_at": comment.get("created_at"),
            }
        )
    return {
        **my_ticket_row(body, context),
        "body_masked": own_text(body.get("body_masked"), body.get("pii_level")),
        "thread": thread,
        "can_reply": body.get("can_reply"),
        "can_rate": body.get("can_rate"),
        "reopened_count": body.get("reopened_count"),
        "reopened_from": body.get("reopened_from"),
    }


def nothing(body: Any, context: Context) -> dict[str, Any]:
    """A write's answer: the UI shows what changed."""
    return {}


class SearchIn(ToolInput):
    query: str = Field(min_length=1, max_length=500)


def kb_passages(body: Any, context: Context) -> list[dict[str, Any]]:
    """The passages of authorized pages that best answer the query, best first, their text
    untrusted."""
    return [
        {
            "page": hit.get("title"),
            "slug": hit.get("slug"),
            "score": hit.get("score"),
            "passage": untrusted(hit.get("passage")),
        }
        for hit in body
    ]


class MyTicketsIn(ToolInput):
    before: datetime | None = None


class ReplyIn(PublicIdIn):
    body: str = Field(min_length=1, max_length=10_000)


class ReopenIn(PublicIdIn):
    reason: str = Field(max_length=2_000)


class NotificationsIn(ToolInput):
    unread: bool = True
    limit: int = Field(default=20, ge=1, le=20)
    before: datetime | None = None


class NotificationIdIn(ToolInput):
    notification_id: UUID


class EmptyIn(ToolInput):
    pass


class DepartmentTicketsIn(ToolInput):
    open_only: bool = True
    limit: int = Field(default=20, ge=1, le=50)


def my_notifications(body: Any, context: Context) -> dict[str, Any]:
    """The user's notifications without raw body/link, subject wrapped as untrusted."""
    return {
        "unread": body.get("unread"),
        "items": [
            {
                "id": item.get("id"),
                "event": item.get("event"),
                "subject": untrusted(item.get("subject")),
                "ticket": item.get("ticket"),
                "created_at": item.get("created_at"),
                "read_at": item.get("read_at"),
            }
            for item in body.get("items", [])
        ],
    }


def department_tickets(body: Any, context: Context) -> list[dict[str, Any]]:
    """Tickets in the department head's scope with requester replaced by a turn handle."""
    return [
        {
            "public_id": row.get("public_id"),
            "subject_masked": untrusted(row.get("subject_masked")),
            "requester": handle(row.get("requester"), context),
            "status_label": row.get("status_label"),
            "team": row.get("team"),
            "created_at": row.get("created_at"),
        }
        for row in body
    ]


TOOLS = (
    Tool(
        name="search_knowledge",
        surface="chat",
        tier=Tier.READ,
        method="POST",
        path="/api/requester/kb/search",
        Input=SearchIn,
        description="Search the knowledge base's approved pages for how to deal with a problem or do something, as the helpdesk would. Opens no ticket and the person sees nothing of it.",
        project=kb_passages,
    ),
    Tool(
        name="list_my_tickets",
        surface="chat",
        tier=Tier.READ,
        method="GET",
        path="/api/requester/tickets",
        Input=MyTicketsIn,
        description="List the employee's own tickets, open and recent.",
        project=my_tickets,
        query=("before",),
    ),
    Tool(
        name="get_my_ticket",
        surface="chat",
        tier=Tier.READ,
        method="GET",
        path="/api/requester/tickets/{public_id}",
        Input=PublicIdIn,
        description="Read one of the employee's tickets: its status, team, due time and thread.",
        project=my_ticket,
    ),
    Tool(
        name="reply_to_my_ticket",
        surface="chat",
        tier=Tier.CONFIRM,
        method="POST",
        path="/api/requester/tickets/{public_id}/replies",
        Input=ReplyIn,
        description="Prepare a reply on the employee's ticket. The employee confirms it before it is sent.",
        project=nothing,
    ),
    Tool(
        name="reopen_my_ticket",
        surface="chat",
        tier=Tier.CONFIRM,
        method="POST",
        path="/api/requester/tickets/{public_id}/reopen",
        Input=ReopenIn,
        description="Prepare reopening the employee's resolved ticket. The employee confirms it first.",
        project=nothing,
    ),
    Tool(
        name="list_my_notifications",
        surface="chat",
        tier=Tier.READ,
        method="GET",
        path="/api/notifications",
        Input=NotificationsIn,
        description="List the employee's notifications (unread by default).",
        project=my_notifications,
        query=("unread", "limit", "before"),
    ),
    Tool(
        name="mark_notification_read",
        surface="chat",
        tier=Tier.SELF,
        method="POST",
        path="/api/notifications/{notification_id}/read",
        Input=NotificationIdIn,
        description="Mark one of the employee's notifications as read.",
        project=nothing,
    ),
    Tool(
        name="mark_all_notifications_read",
        surface="chat",
        tier=Tier.SELF,
        method="POST",
        path="/api/notifications/read-all",
        Input=EmptyIn,
        description="Mark all of the employee's notifications as read.",
        project=nothing,
    ),
    Tool(
        name="list_department_tickets",
        surface="chat",
        tier=Tier.READ,
        method="GET",
        path="/api/requester/department-tickets",
        Input=DepartmentTicketsIn,
        description="List tickets raised in the departments the caller heads.",
        project=department_tickets,
        query=("open_only", "limit"),
    ),
)
