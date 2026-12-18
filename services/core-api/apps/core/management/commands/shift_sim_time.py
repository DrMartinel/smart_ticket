"""Moves a simulated day's timestamps back by whole days, on a development database (ADR-0070)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection, transaction

ALLOWED_SETTINGS = ("config.settings.development", "config.settings.test")
KEPT_TABLES = frozenset({"django_migrations", "sla_holidays"})


def append_only_tables() -> set[str]:
    """The tables an append-only trigger guards."""
    with connection.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "WHERE NOT t.tgisinternal AND t.tgname LIKE %s",
            ["%append_only%"],
        )
        return {row[0] for row in cur.fetchall()}


def time_columns() -> dict[str, list[tuple[str, str]]]:
    """Each public table's timestamptz and date columns, with their type."""
    with connection.cursor() as cur:
        cur.execute(
            "SELECT c.table_name, c.column_name, c.data_type FROM information_schema.columns c "
            "JOIN information_schema.tables t ON t.table_name = c.table_name "
            "AND t.table_schema = c.table_schema "
            "WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE' "
            "AND c.data_type IN ('timestamp with time zone', 'date') "
            "ORDER BY c.table_name, c.ordinal_position"
        )
        found: dict[str, list[tuple[str, str]]] = {}
        for table, column, kind in cur.fetchall():
            found.setdefault(table, []).append((column, kind))
        return found


def shift_since(since: datetime, days: int) -> dict[str, int]:
    """Moves every timestamp at or after `since` back by `days`, never below the row's older ones."""
    skipped = KEPT_TABLES | append_only_tables()
    moved: dict[str, int] = {}
    with transaction.atomic(), connection.cursor() as cur:
        for table, columns in time_columns().items():
            if table in skipped:
                continue
            stamps = [c for c, kind in columns if kind == "timestamp with time zone"]
            floor = (
                "GREATEST("
                + ", ".join(f'CASE WHEN "{c}" < %(since)s THEN "{c}" END' for c in stamps)
                + ", '-infinity'::timestamptz)"
                if stamps
                else "'-infinity'::timestamptz"
            )
            sets = []
            for column, kind in columns:
                if kind == "date":
                    sets.append(
                        f'"{column}" = CASE WHEN "{column}" >= %(since)s::date '
                        f'THEN "{column}" - %(days)s ELSE "{column}" END'
                    )
                else:
                    sets.append(
                        f'"{column}" = CASE WHEN "{column}" >= %(since)s '
                        f"THEN GREATEST(\"{column}\" - %(days)s * interval '1 day', {floor}) "
                        f'ELSE "{column}" END'
                    )
            touched = " OR ".join(
                f'"{c}" >= %(since)s' + ("::date" if kind == "date" else "") for c, kind in columns
            )
            cur.execute(
                f'UPDATE "{table}" SET {", ".join(sets)} WHERE {touched}',
                {"since": since, "days": days},
            )
            if cur.rowcount:
                moved[table] = cur.rowcount
    return moved


class Command(BaseCommand):
    help = (
        "Move every timestamp written since a moment back by whole days (simulated history only)."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--since", required=True, help="ISO time the simulated day started")
        parser.add_argument(
            "--days", type=int, required=True, help="whole days to move back; 0 only marks"
        )
        parser.add_argument("--yes", action="store_true", help="confirm the database is disposable")

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.SETTINGS_MODULE not in ALLOWED_SETTINGS:
            raise CommandError(f"refused: {settings.SETTINGS_MODULE} is not a development setting")
        if not options["yes"]:
            raise CommandError("refused: pass --yes to rewrite this database's timestamps")
        if options["days"] < 0:
            raise CommandError("refused: --days must not be negative")
        since = datetime.fromisoformat(options["since"])
        if since.tzinfo is None:
            raise CommandError("refused: --since needs a timezone")
        with connection.cursor() as cursor:
            cursor.execute(
                'UPDATE "tickets" SET is_simulated = true WHERE created_at >= %s', [since]
            )
            self.stdout.write(f"tickets marked simulated: {cursor.rowcount}")
        if options["days"] == 0:
            return
        moved = shift_since(since, options["days"])
        for table, rows in sorted(moved.items()):
            self.stdout.write(f"{table}: {rows}")
        self.stdout.write(f"moved {sum(moved.values())} rows in {len(moved)} tables")
