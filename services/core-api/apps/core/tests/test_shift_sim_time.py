"""shift_sim_time moves only what a simulated day wrote, and only on a development database."""

from datetime import UTC, date, datetime, timedelta

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from apps.core.management.commands.shift_sim_time import append_only_tables, shift_since

pytestmark = pytest.mark.django_db

SINCE = datetime(2026, 12, 4, 8, 0, tzinfo=UTC)


@pytest.fixture
def sim_rows():
    """A scratch table holding one row from before the day and rows the day wrote."""
    with connection.cursor() as cur:
        cur.execute(
            "CREATE TABLE sim_shift_probe (id int PRIMARY KEY, created_at timestamptz, "
            "resolved_at timestamptz, due_at timestamptz, on_day date)"
        )
        cur.executemany(
            "INSERT INTO sim_shift_probe VALUES (%s, %s, %s, %s, %s)",
            [
                (1, SINCE - timedelta(days=30), None, None, date(2026, 11, 4)),
                (2, SINCE + timedelta(hours=2), SINCE + timedelta(hours=5), None, None),
                (3, SINCE + timedelta(hours=1), None, SINCE + timedelta(days=3), date(2026, 12, 9)),
                (4, SINCE - timedelta(days=1), SINCE + timedelta(hours=3), None, None),
            ],
        )
    yield
    with connection.cursor() as cur:
        cur.execute("DROP TABLE sim_shift_probe")


def probe(row_id: int) -> tuple:
    with connection.cursor() as cur:
        cur.execute(
            "SELECT created_at, resolved_at, due_at, on_day FROM sim_shift_probe WHERE id = %s",
            [row_id],
        )
        return cur.fetchone()


def test_shift_refuses_outside_development_settings(settings, sim_rows):
    settings.SETTINGS_MODULE = "config.settings.production"
    with pytest.raises(CommandError, match="not a development setting"):
        call_command("shift_sim_time", since=SINCE.isoformat(), days=3, yes=True)
    assert probe(2)[0] == SINCE + timedelta(hours=2)


def test_shift_refuses_without_confirmation(sim_rows):
    with pytest.raises(CommandError, match="--yes"):
        call_command("shift_sim_time", since=SINCE.isoformat(), days=3)
    assert probe(2)[0] == SINCE + timedelta(hours=2)


def test_shift_leaves_rows_before_since_untouched(sim_rows):
    shift_since(SINCE, 3)
    assert probe(1) == (SINCE - timedelta(days=30), None, None, date(2026, 11, 4))


def test_shift_moves_every_timestamp_the_day_wrote(sim_rows):
    shift_since(SINCE, 3)
    created, resolved, _, _ = probe(2)
    assert created == SINCE + timedelta(hours=2) - timedelta(days=3)
    assert resolved == SINCE + timedelta(hours=5) - timedelta(days=3)


def test_shift_moves_future_times_set_during_the_day(sim_rows):
    shift_since(SINCE, 3)
    _, _, due, on_day = probe(3)
    assert due == SINCE + timedelta(days=3) - timedelta(days=3)
    assert on_day == date(2026, 12, 6)


def test_shift_never_moves_a_time_before_the_row_s_older_ones(sim_rows):
    shift_since(SINCE, 3)
    created, resolved, _, _ = probe(4)
    assert created == SINCE - timedelta(days=1)
    assert resolved == created


def test_shift_skips_append_only_tables():
    assert {"audit_log", "pii_access_log"} <= append_only_tables()


def test_shift_marks_the_day_s_tickets_simulated_and_no_older_one(employee_user):
    from apps.infra.tests.test_cues import opened
    from apps.tickets.models import Ticket

    old, new = opened(employee_user, "before"), opened(employee_user, "during")
    Ticket.objects.filter(pk=old.pk).update(created_at=SINCE - timedelta(days=2))
    Ticket.objects.filter(pk=new.pk).update(created_at=SINCE + timedelta(hours=1))

    call_command("shift_sim_time", since=SINCE.isoformat(), days=3, yes=True)

    old.refresh_from_db()
    new.refresh_from_db()
    assert new.is_simulated and not old.is_simulated


def test_the_last_day_is_marked_simulated_without_moving(employee_user):
    from apps.infra.tests.test_cues import opened
    from apps.tickets.models import Ticket

    ticket = opened(employee_user, "last day")
    Ticket.objects.filter(pk=ticket.pk).update(created_at=SINCE + timedelta(hours=1))

    call_command("shift_sim_time", since=SINCE.isoformat(), days=0, yes=True)

    ticket.refresh_from_db()
    assert ticket.is_simulated and ticket.created_at == SINCE + timedelta(hours=1)


def test_shift_refuses_negative_days(sim_rows):
    with pytest.raises(CommandError):
        call_command("shift_sim_time", since=SINCE.isoformat(), days=-1, yes=True)
