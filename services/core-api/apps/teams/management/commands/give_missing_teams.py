"""Gives open, triaged tickets without a team one (ADR-0064)."""

from django.core.management.base import BaseCommand, CommandParser

from apps.teams.services.assignment import assignment


class Command(BaseCommand):
    help = "Give every open, triaged ticket without a team one, with an audit record and no notice."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--dry-run", action="store_true", help="only list what would change")

    def handle(self, *args: object, **options: object) -> None:
        given = assignment.give_missing_teams(dry_run=bool(options["dry_run"]))
        for public_id, team in given:
            self.stdout.write(f"{public_id}: {team or 'no team to give'}")
        self.stdout.write(f"{len(given)} tickets")
