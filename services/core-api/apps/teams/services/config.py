"""How a department handles tickets: its categories, strategy and fallback, each change audited with
a reason (UC-F2-06, ADR-0067)."""

from __future__ import annotations

from typing import Any

from django.db import transaction

from apps.accounts.models import Department, User
from apps.audit.models import AuditLog
from apps.categories.models import Category
from apps.teams.models import TeamCategory
from apps.teams.services.assignment import TeamError
from apps.teams.domain.vocabulary import TeamRefusal

_FIELDS = ("strategy", "max_open_per_member", "is_fallback")


class TeamConfig:
    """Edits how departments handle tickets so every category keeps exactly one owner (BR-F2-01)."""

    def save(self, actor: User, slug: str, data: dict[str, Any]) -> Department:
        """Updates a department's ticket handling; `categories`, when given, is the full set it owns."""
        reason = (data.get("reason") or "").strip()
        if not reason:
            raise TeamError(422, TeamRefusal.REASON_REQUIRED, "say why the team changes")
        with transaction.atomic():
            team = self.locked(slug)
            before = self.snapshot(team)
            for name in _FIELDS:
                if data.get(name) is not None:
                    setattr(team, name, data[name])
            if data.get("is_fallback"):
                Department.objects.exclude(pk=team.pk).filter(is_fallback=True).update(
                    is_fallback=False
                )
            team.save()
            if data.get("categories") is not None:
                self.set_categories(
                    team, data["categories"], move=bool(data.get("move_categories"))
                )
            self.check_whole(team)
            AuditLog.objects.record(
                "team_changed",
                actor_type="human",
                actor_id=actor.id,
                payload={
                    "team": team.slug,
                    "reason": reason,
                    "before": before,
                    "after": self.snapshot(team),
                },
            )
        return team

    def set_categories(self, team: Department, categories: list[str], *, move: bool) -> None:
        """Makes `categories` the team's; refuses an inactive one it doesn't own yet, and one another
        team owns unless asked to move it."""
        wanted = set(categories)
        added = wanted - set(team.categories.values_list("category", flat=True))
        for category in sorted(added):
            Category.objects.require(category)
        owned_elsewhere = TeamCategory.objects.filter(category__in=wanted).exclude(team=team)
        taken = list(owned_elsewhere.select_related("team"))
        if taken and not move:
            first = taken[0]
            raise TeamError(
                409,
                TeamRefusal.CATEGORY_TAKEN,
                f"{first.category} belongs to team {first.team.slug}",
                {"category": first.category, "team": first.team.slug},
            )
        owned_elsewhere.delete()
        team.categories.exclude(category__in=wanted).delete()
        for category in added:
            TeamCategory.objects.create(team=team, category=category)

    def check_whole(self, team: Department) -> None:
        """Every category owned by a live department, and one live fallback."""
        owned = set(
            TeamCategory.objects.filter(team__archived_at__isnull=True).values_list(
                "category", flat=True
            )
        )
        active = Category.objects.active().values_list("slug", flat=True)
        missing = sorted(slug for slug in active if slug not in owned)
        if missing:
            raise TeamError(
                422,
                TeamRefusal.CATEGORY_UNOWNED,
                f"no active team would own {', '.join(missing)}",
                {"categories": missing},
            )
        if Department.objects.fallback() is None:
            raise TeamError(
                422, TeamRefusal.FALLBACK_REQUIRED, "one active team must be the fallback"
            )

    def locked(self, slug: str) -> Department:
        team = Department.objects.live().select_for_update().filter(slug=slug).first()
        if team is None:
            raise TeamError(404, TeamRefusal.TEAM_NOT_FOUND, f"no team {slug!r}")
        return team

    def snapshot(self, team: Department) -> dict[str, Any]:
        return {
            **{name: getattr(team, name) for name in _FIELDS},
            "categories": sorted(team.categories.values_list("category", flat=True)),
        }


# --- the team configuration service ---

team_config = TeamConfig()
