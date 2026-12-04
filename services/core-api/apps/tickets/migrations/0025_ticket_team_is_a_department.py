"""Points a ticket's team at departments (ADR-0067)."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("tickets", "0024_ticket_team_unbound"),
        ("teams", "0008_merge_teams"),
    ]

    operations = [
        migrations.AlterField(
            "ticket",
            "team",
            models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="tickets",
                to="accounts.department",
            ),
        ),
    ]
