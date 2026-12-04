"""Prints what merging teams into departments would do, and changes nothing (ADR-0067)."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.teams.migrations import _merge


class Command(BaseCommand):
    help = "Print which department each team becomes. Run it before migrating teams.0008."

    def handle(self, *args: Any, **options: Any) -> None:
        if "team_teams" not in connection.introspection.table_names():
            raise CommandError("there is no teams table: the merge has already run")
        with connection.cursor() as cursor:
            teams, departments, members = _merge.read(cursor)
        plan = _merge.plan(teams, departments, members)
        codes = {d.id: d.code for d in departments}
        new = {team.id: code for team, code in plan.created}
        names = {m.user_id: m.username for m in members}
        for team in sorted(teams, key=lambda t: t.slug):
            target = plan.target[team.id]
            how = f"new department {new[team.id]}" if team.id in new else codes[target]
            self.stdout.write(f"{team.slug} -> {how}")
        for user, department in plan.placed.items():
            self.stdout.write(f"{names[user]} moves to {new[department]}")
        for department, head in plan.heads.items():
            where = codes.get(department) or new[department]
            self.stdout.write(f"{names[head]} becomes head of {where}")
        for problem in plan.problems:
            self.stderr.write(f"stops the merge: {problem}")
        if plan.problems:
            raise CommandError(f"{len(plan.problems)} problem(s)")
