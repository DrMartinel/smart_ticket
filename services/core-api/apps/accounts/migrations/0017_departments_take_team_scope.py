"""Points team-scoped grants at departments and adds the departments' constraints (ADR-0067)."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0016_departments_are_teams"),
        ("teams", "0008_merge_teams"),
    ]

    operations = [
        migrations.AlterField("department", "slug", models.SlugField(max_length=50, unique=True)),
        migrations.AlterField(
            "assignment",
            "scope_team",
            models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="accounts.department",
            ),
        ),
        migrations.AddConstraint(
            "department",
            models.UniqueConstraint(
                condition=models.Q(("is_fallback", True)),
                fields=("is_fallback",),
                name="acc_departments_one_fallback",
            ),
        ),
        migrations.AddConstraint(
            "department",
            models.CheckConstraint(
                condition=models.Q(
                    ("is_fallback", False), ("archived_at__isnull", True), _connector="OR"
                ),
                name="acc_departments_fallback_is_live",
            ),
        ),
    ]
