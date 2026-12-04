"""Test helpers for who works in which department."""

from __future__ import annotations

from apps.accounts.models import Department, User
from apps.accounts.services.departments import departments


def join(team: Department | str, user: User, *, lead: bool = False) -> Department:
    """Places `user` in the department, as its head when `lead`."""
    department = Department.objects.get(slug=team) if isinstance(team, str) else team
    user.department = department
    user.save(update_fields=["department"])
    if lead:
        departments.move_headship(None, department, user)
    return department
