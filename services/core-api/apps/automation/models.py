"""Automation principals, their tokens and the writes they made (F18, ADR-0062)."""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.automation.domain.vocabulary import PrincipalState, TokenState
from apps.core.models import BaseModel


def _choices(enum: type[StrEnum]) -> list[tuple[str, str]]:
    return [(e.value, e.value) for e in enum]


class AutomationPrincipal(BaseModel):
    """An n8n flow's identity: its own staff user, whose rights are only its grants."""

    name = models.CharField(max_length=50, unique=True)
    description = models.CharField(max_length=500, blank=True, default="")
    state = models.CharField(
        max_length=10, choices=_choices(PrincipalState), default=PrincipalState.ACTIVE.value
    )
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="automation_principal"
    )
    role_urn = models.CharField(max_length=120)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    change_reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(BaseModel.Meta):
        db_table = "automation_principals"
        ordering = ["name"]

    def is_active(self) -> bool:
        return self.state == PrincipalState.ACTIVE.value


class AutomationTokenQuerySet(QuerySet["AutomationToken"]):
    def usable(self) -> AutomationTokenQuerySet:
        """Active tokens of active principals."""
        return self.filter(
            state=TokenState.ACTIVE.value, principal__state=PrincipalState.ACTIVE.value
        )


class AutomationToken(BaseModel):
    """A principal's secret; only its SHA-256 is stored, and one is active at a time."""

    principal = models.ForeignKey(
        AutomationPrincipal, on_delete=models.CASCADE, related_name="tokens"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    prefix = models.CharField(max_length=16)
    state = models.CharField(
        max_length=10, choices=_choices(TokenState), default=TokenState.ACTIVE.value
    )
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    issued_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    objects = AutomationTokenQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "automation_tokens"
        constraints = [
            models.UniqueConstraint(
                fields=["principal"],
                condition=Q(state="active"),
                name="uq_automation_one_active_token",
            )
        ]


class AutomationWriteQuerySet(QuerySet["AutomationWrite"]):
    def in_last_minute_count(self, principal_id: Any) -> int:
        """How many writes the principal sent in the last minute."""
        return self.filter(
            principal_id=principal_id, created_at__gte=timezone.now() - timedelta(minutes=1)
        ).count()

    def keyed(self, principal_id: Any, key: str) -> AutomationWrite | None:
        """The principal's admitted write under `key` within the idempotency window, if any."""
        hours = settings.THRESHOLDS.automation.idempotency_window_hours
        return (
            self.filter(
                principal_id=principal_id,
                idempotency_key=key,
                status_code=200,
                created_at__gte=timezone.now() - timedelta(hours=hours),
            )
            .order_by("created_at")
            .first()
        )


class AutomationWrite(BaseModel):
    """One write an automation principal sent, admitted or refused, and its answer."""

    principal = models.ForeignKey(
        AutomationPrincipal, on_delete=models.CASCADE, related_name="writes"
    )
    method = models.CharField(max_length=8)
    route = models.CharField(max_length=200)
    path = models.CharField(max_length=300)
    event_id = models.UUIDField(null=True, blank=True)
    hops = models.PositiveSmallIntegerField(default=1)
    idempotency_key = models.CharField(max_length=100, null=True, blank=True)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    refusal = models.CharField(max_length=40, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = AutomationWriteQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "automation_writes"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["principal", "created_at"], name="ix_automation_writes_recent")
        ]


class AutomationIdleTimerQuerySet(QuerySet["AutomationIdleTimer"]):
    def active(self) -> AutomationIdleTimerQuerySet:
        return self.filter(is_active=True)


class AutomationIdleTimer(BaseModel):
    """Raise ticket.idle once a ticket has sat this many business minutes in a workflow status
    (F18 FR-F18-004)."""

    workflow = models.ForeignKey(
        "lifecycle.Workflow", on_delete=models.CASCADE, related_name="idle_timers"
    )
    status_key = models.CharField(max_length=20)
    business_minutes = models.PositiveIntegerField()
    is_active = models.BooleanField(default=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    change_reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = AutomationIdleTimerQuerySet.as_manager()

    class Meta(BaseModel.Meta):
        db_table = "automation_idle_timers"
        ordering = ["workflow", "status_key", "business_minutes"]
        constraints = [
            models.UniqueConstraint(
                fields=["workflow", "status_key", "business_minutes"],
                name="uq_automation_idle_timer",
            )
        ]


class AutomationIdleNotice(BaseModel):
    """One ticket.idle raised for one timer and one stay in its status."""

    timer = models.ForeignKey(AutomationIdleTimer, on_delete=models.CASCADE, related_name="+")
    ticket = models.ForeignKey("tickets.Ticket", on_delete=models.CASCADE, related_name="+")
    transfer = models.ForeignKey("lifecycle.Transfer", on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "automation_idle_notices"
        constraints = [
            models.UniqueConstraint(
                fields=["timer", "ticket", "transfer"], name="uq_automation_idle_notice"
            )
        ]
