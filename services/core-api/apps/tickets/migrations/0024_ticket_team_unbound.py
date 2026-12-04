"""Frees a ticket's team from the teams table while its rows move (ADR-0067)."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("tickets", "0023_drop_clarifications"),
        ("teams", "0006_alter_teamcategory_category"),
    ]

    operations = [
        migrations.AlterField(
            "ticket",
            "team",
            models.ForeignKey(
                blank=True,
                db_constraint=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="tickets",
                to="teams.team",
            ),
        ),
    ]
