"""How loaded each team and its members are (UC-F2-04)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db.models import Count, Min, Q
from django.utils import timezone

from apps.accounts.models import Department, User
from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.teams.domain.workload import (
    MemberLoad,
    TeamLoad,
    TeamWorkload,
    average_of,
    findings_of,
)
from apps.teams.services.assignment import today
from apps.teams.services.people import people


class Workloads:
    """Team figures for whoever supervises or belongs to the team; names for its supervisors."""

    def of_all(self, actor: User) -> list[TeamLoad]:
        """The active teams `actor` may see, the hardest pressed first."""
        teams = Department.objects.live().select_related("parent").order_by("name")
        if not Access.of(actor).holds_everywhere(Permission.TEAMS_SUPERVISE):
            teams = teams.filter(
                pk__in=[t.pk for t in teams if people.supervises(actor, t) or t.has_member(actor)]
            )
        return sorted(self.loads(list(teams)), key=TeamLoad.strain, reverse=True)

    def of_team(self, team: Department, actor: User) -> TeamWorkload:
        """One team's figures; a member who doesn't lead it sees only their own row."""
        from apps.tickets.models import Ticket

        people.check_member_or_manager(actor, team)
        th = settings.THRESHOLDS.reports
        members = self.members(team)
        [load] = self.loads([team])
        findings = findings_of(load, members, th)
        shown = members
        if not people.supervises(actor, team) and not team.is_lead(actor):
            shown = [m for m in members if m.user == actor.username]
            findings = [f for f in findings if f.user in ("", actor.username)]
        return TeamWorkload(
            load=load,
            flow=Ticket.objects.daily_flow(Ticket.objects.filter(team=team), th.insight_flow_days),
            findings=findings,
            average=average_of(members),
            members=shown,
        )

    def loads(self, teams: list[Department]) -> list[TeamLoad]:
        """The figures of `teams`, in their order."""
        from apps.tickets.models import LATE, WARNED, Ticket

        first = timezone.localdate() - timedelta(
            days=settings.THRESHOLDS.reports.insight_flow_days - 1
        )
        tickets = Ticket.objects.filter(team__in=teams)
        rows = {
            row["team_id"]: row
            for row in Ticket.objects.dated(tickets)
            .order_by()
            .values("team_id")
            .annotate(
                n_open=Count("pk", filter=Q(resolved_at__isnull=True)),
                n_late=Count("pk", filter=Q(resolved_at__isnull=True) & LATE),
                n_soon=Count("pk", filter=Q(resolved_at__isnull=True) & WARNED),
                n_unowned=Count("pk", filter=Q(resolved_at__isnull=True, assigned_to__isnull=True)),
                n_opened=Count("pk", filter=Q(created_at__date__gte=first)),
                n_finished=Count("pk", filter=Q(resolved_at__date__gte=first)),
            )
        }
        loads = []
        for team in teams:
            row: Any = rows.get(team.pk, {})
            loads.append(
                TeamLoad(
                    slug=team.slug,
                    name=team.name,
                    parent=team.parent.slug if team.parent else None,
                    open=row.get("n_open", 0),
                    late=row.get("n_late", 0),
                    due_soon=row.get("n_soon", 0),
                    unowned=row.get("n_unowned", 0),
                    members=team.members().count(),
                    available=team.on_duty(today(team)).count(),
                    opened=row.get("n_opened", 0),
                    finished=row.get("n_finished", 0),
                )
            )
        return loads

    def members(self, team: Department) -> list[MemberLoad]:
        """Every member of `team`, with what they hold here and in all."""
        from apps.tickets.models import LATE, WARNED, Ticket

        rows = team.members().with_load(today(team)).order_by("username")
        held = {
            row["assigned_to"]: row
            for row in Ticket.objects.dated(
                Ticket.objects.filter(
                    assigned_to__in=[m.pk for m in rows], resolved_at__isnull=True
                )
            )
            .order_by()
            .values("assigned_to")
            .annotate(
                n_open=Count("pk"),
                n_here=Count("pk", filter=Q(team=team)),
                n_late=Count("pk", filter=Q(team=team) & LATE),
                n_soon=Count("pk", filter=Q(team=team) & WARNED),
                oldest=Min("sla_due_at"),
            )
        }
        pick = team.eligible(today(team)).values_list("pk", flat=True).first()
        loads = []
        for m in rows:
            mine: Any = held.get(m.pk, {})
            total, here = mine.get("n_open", 0), mine.get("n_here", 0)
            away = not m.is_available or m.on_leave
            loads.append(
                MemberLoad(
                    user=m.username,
                    role="lead" if team.is_lead(m) else "member",
                    available=m.is_available,
                    on_leave=m.on_leave,
                    open=total,
                    elsewhere=total - here,
                    late=mine.get("n_late", 0),
                    due_soon=mine.get("n_soon", 0),
                    cap=team.max_open_per_member,
                    oldest_due=mine.get("oldest"),
                    last_assigned_at=m.last_assigned_at,
                    next_pick=m.pk == pick,
                    flagged=total > 0 and away,
                )
            )
        return loads


workloads = Workloads()
