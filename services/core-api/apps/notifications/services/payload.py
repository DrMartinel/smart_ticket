"""The v1 JSON a webhook subscriber gets for an event: the event, its data and a masked snapshot of
its ticket (BR-F4-06, F18 FR-F18-002)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from apps.notifications.domain.vocabulary import NotificationEvent

if TYPE_CHECKING:
    from apps.tickets.models import Ticket

VERSION = 1


@dataclass(frozen=True)
class WebhookPayload:
    """One event as its subscribers read it."""

    event: NotificationEvent
    event_id: uuid.UUID
    occurred_at: datetime
    ticket: Ticket | None
    data: dict[str, Any]

    def body(self) -> str:
        """The payload as JSON."""
        return json.dumps(
            {
                "event": self.event.value,
                "version": VERSION,
                "event_id": str(self.event_id),
                "occurred_at": self.occurred_at.isoformat().replace("+00:00", "Z"),
                "hops": 0,
                "ticket": None if self.ticket is None else self.snapshot(self.ticket),
                "data": self.data,
            },
            ensure_ascii=False,
        )

    def snapshot(self, ticket: Ticket) -> dict[str, Any]:
        """The ticket's masked state; no subject while security holds it, no proposed field."""
        from apps.lifecycle.models import WorkflowStatus
        from apps.lifecycle.services.fields import field_values

        held = self.held_by_security(ticket)
        status = WorkflowStatus.objects.of_ticket(ticket)
        decision = ticket.routing_decisions.order_by("-decided_at").first()
        customer = ticket.customer
        return {
            "id": ticket.public_id,
            "subject": None if held else ticket.subject_masked,
            "status": ticket.status,
            "status_kind": status.kind if status else None,
            "workflow": status.workflow.name if status else None,
            "category": ticket.category,
            "priority": ticket.priority,
            "assigned_team": ticket.assigned_team,
            "assignee": ticket.assigned_to.username if ticket.assigned_to else None,
            "customer_tier": customer.tier if customer is not None else None,
            "routing": None
            if decision is None
            else {"branch": decision.branch, "reason_code": decision.reason_code},
            "sla_due_at": ticket.sla_due_at.isoformat().replace("+00:00", "Z")
            if ticket.sla_due_at
            else None,
            "fields": field_values.by_name(ticket),
            "updated_version": ticket.version,
            "held_by_security": held,
        }

    def held_by_security(self, ticket: Ticket) -> bool:
        """Whether the ticket is blocked or has an open item in a security queue (F8)."""
        from apps.lifecycle.domain.vocabulary import PipelineStatus
        from apps.review.models import SECURITY_QUEUES, ReviewItem

        return (
            ticket.status == PipelineStatus.BLOCKED.value
            or ReviewItem.objects.filter(
                ticket=ticket, queue__in=SECURITY_QUEUES, state__in=ReviewItem.OPEN_STATES
            ).exists()
        )
