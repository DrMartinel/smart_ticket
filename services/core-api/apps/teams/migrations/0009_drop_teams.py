"""Points the team tables at departments and drops teams and memberships (ADR-0067)."""

import django.db.models.deletion
from django.db import migrations, models


def to_department(on_delete, related_name, **extra):
    return models.ForeignKey(
        on_delete=on_delete, related_name=related_name, to="accounts.department", **extra
    )


class Migration(migrations.Migration):
    dependencies = [
        ("teams", "0008_merge_teams"),
        ("accounts", "0017_departments_take_team_scope"),
        ("tickets", "0025_ticket_team_is_a_department"),
    ]

    operations = [
        migrations.AlterField(
            "teamcategory", "team", to_department(django.db.models.deletion.CASCADE, "categories")
        ),
        migrations.AlterField(
            "reassignment",
            "from_team",
            to_department(django.db.models.deletion.SET_NULL, "+", null=True),
        ),
        migrations.AlterField(
            "reassignment",
            "to_team",
            to_department(django.db.models.deletion.SET_NULL, "+", null=True),
        ),
        migrations.DeleteModel("TeamMembership"),
        migrations.DeleteModel("Team"),
    ]
