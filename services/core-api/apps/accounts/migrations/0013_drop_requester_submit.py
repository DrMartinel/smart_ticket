"""Removes the requester:submit permission from custom roles (ADR-0060)."""

from django.db import migrations

URN = "urn:smart-ticket:perm:requester:submit"


def forward(apps, schema_editor):
    apps.get_model("accounts", "RolePermission").objects.filter(permission_urn=URN).delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0012_role_delegable")]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
