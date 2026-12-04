"""Frees the team tables' references to teams while their rows move (ADR-0067)."""

import django.db.models.deletion
from django.db import migrations, models


def unbound(on_delete, related_name, **extra):
    return models.ForeignKey(
        db_constraint=False,
        on_delete=on_delete,
        related_name=related_name,
        to="teams.team",
        **extra,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("teams", "0006_alter_teamcategory_category"),
        ("accounts", "0016_departments_are_teams"),
        ("tickets", "0024_ticket_team_unbound"),
        ("categories", "0006_cloud_categories"),
        ("lifecycle", "0016_security_replaces_owner"),
    ]

    operations = [
        migrations.AlterField(
            "teamcategory", "team", unbound(django.db.models.deletion.CASCADE, "categories")
        ),
        migrations.AlterField(
            "reassignment", "from_team", unbound(django.db.models.deletion.SET_NULL, "+", null=True)
        ),
        migrations.AlterField(
            "reassignment", "to_team", unbound(django.db.models.deletion.SET_NULL, "+", null=True)
        ),
    ]
