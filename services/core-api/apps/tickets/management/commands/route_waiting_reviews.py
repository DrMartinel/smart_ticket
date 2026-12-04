"""Routes tickets already waiting for a review to the team of the AI's category (ADR-0066)."""

from django.core.management.base import BaseCommand, CommandParser

from apps.tickets.services.pipeline import route_waiting


class Command(BaseCommand):
    help = (
        "Route every unowned ticket waiting in the low-confidence review, while auto-route is on."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--dry-run", action="store_true", help="only list what would change")

    def handle(self, *args: object, **options: object) -> None:
        routed = route_waiting(dry_run=bool(options["dry_run"]))
        for public_id, outcome in routed:
            self.stdout.write(f"{public_id}: {outcome}")
        self.stdout.write(f"{len(routed)} tickets")
