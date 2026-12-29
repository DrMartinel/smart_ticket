"""Drops the tables of the deleted apps/plans and its migration records (ADR-0086)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("itsm_mock", "0008_reboot_runbook")]

    operations = [
        migrations.RunSQL(
            sql=(
                "DROP TABLE IF EXISTS plan_evaluations, plan_intentions, plan_loop_runs, "
                "runbook_plans CASCADE; "
                "DELETE FROM django_migrations WHERE app = 'plans';"
            ),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
