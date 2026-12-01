"""Transactional domain event log (F19, ADR-0063)."""

from __future__ import annotations

from django.db import models
from django.utils import timezone

from apps.core.models import BaseModel


class DomainEvent(BaseModel):
    """One committed business event, written in the change's transaction and dispatched after commit."""

    name = models.CharField(max_length=60, db_index=True)
    version = models.PositiveSmallIntegerField(default=1)
    ticket = models.ForeignKey(
        "tickets.Ticket",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="domain_events",
    )
    data = models.JSONField(default=dict)
    depth = models.PositiveSmallIntegerField(default=0)
    cause = models.UUIDField(null=True, blank=True)
    actor_type = models.CharField(max_length=20, default="system")
    actor_id = models.UUIDField(null=True, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        db_table = "domain_events"
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(fields=["ticket", "-occurred_at"], name="idx_domain_event_ticket"),
            models.Index(fields=["name", "-occurred_at"], name="idx_domain_event_name"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.id})"
