"""Adds what teams held to departments and people (ADR-0067)."""

import django.db.models.deletion
from django.db import migrations, models

STRATEGIES = [("round_robin", "round_robin"), ("least_loaded", "least_loaded")]


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0015_alter_user_role"),
        ("sla", "0003_alter_policy_category"),
        ("teams", "0006_alter_teamcategory_category"),
    ]

    operations = [
        migrations.AddField("department", "slug", models.SlugField(max_length=50, null=True)),
        migrations.AddField(
            "department",
            "strategy",
            models.CharField(choices=STRATEGIES, default="least_loaded", max_length=20),
        ),
        migrations.AddField(
            "department",
            "max_open_per_member",
            models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            "department",
            "calendar",
            models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="teams",
                to="sla.calendar",
            ),
        ),
        migrations.AddField("department", "is_fallback", models.BooleanField(default=False)),
        migrations.AddField("user", "is_available", models.BooleanField(default=True)),
        migrations.AddField(
            "user", "last_assigned_at", models.DateTimeField(blank=True, null=True)
        ),
        migrations.AlterField(
            "assignment",
            "scope_team",
            models.ForeignKey(
                blank=True,
                db_constraint=False,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="teams.team",
            ),
        ),
    ]
