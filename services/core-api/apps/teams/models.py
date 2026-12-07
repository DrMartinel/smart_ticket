"""The categories departments own, who is away, and manual reassignments (F2, ADR-0067)."""

from __future__ import annotations

from datetime import date
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Count, OuterRef, Q, Subquery

from apps.accounts.models import Department
from apps.core.models import BaseModel
from apps.lifecycle.domain.vocabulary import StatusKind


class TeamCategory(BaseModel):
    """A ticket category a department owns; each category has exactly one owner (BR-F2-01)."""

    team = models.ForeignKey(Department, on_delete=models.CASCADE, related_name="categories")
    category = models.CharField(max_length=20, unique=True)

    class Meta(BaseModel.Meta):
        db_table = "team_categories"


TeamTag = TeamCategory


def open_tickets_of(user: Any) -> Subquery:
    """How many unfinished tickets the outer row's user holds, for annotations."""
    from apps.tickets.models import Ticket

    return Subquery(
        Ticket.objects.filter(assigned_to=OuterRef(user), resolved_at__isnull=True)
        .exclude(workflow_status__kind=StatusKind.COMPLETED.value)
        .order_by()
        .values("assigned_to")
        .annotate(n=Count("id"))
        .values("n")
    )


class Leave(BaseModel):
    """Whole days a person is away; the strategy skips them (BR-F2-03)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="leaves"
    )
    starts_on = models.DateField()
    ends_on = models.DateField()
    note = models.CharField(max_length=500, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "team_leaves"
        ordering = ["starts_on"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_on__gte=models.F("starts_on")), name="team_leave_dates_ordered"
            )
        ]

    def covers(self, day: date) -> bool:
        return self.starts_on <= day <= self.ends_on


class Reassignment(BaseModel):
    """One manual reassignment, with its reason (BR-F2-05)."""

    ticket = models.ForeignKey(
        "tickets.Ticket", on_delete=models.CASCADE, related_name="reassignments"
    )
    from_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    from_team = models.ForeignKey(
        Department, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    to_team = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, related_name="+")
    from_category = models.CharField(max_length=20, null=True)
    to_category = models.CharField(max_length=20, null=True)
    from_tags = models.JSONField(default=list, blank=True)
    to_tags = models.JSONField(default=list, blank=True)
    reason_code = models.CharField(max_length=30)
    note_masked = models.TextField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        db_table = "team_reassignments"
        ordering = ["-created_at"]
