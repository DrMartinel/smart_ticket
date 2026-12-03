"""The matrix row for a ticket nobody has in a team with no lead: it goes to managers."""

from django.db import migrations

ROW = {"event": "ticket.no_lead", "recipient_kind": "manager", "channel": "in_app"}


def seed(apps, schema_editor):
    MatrixRule = apps.get_model("notifications", "MatrixRule")
    MatrixRule.objects.get_or_create(**ROW, defaults={"default_on": True, "mandatory": False})


def unseed(apps, schema_editor):
    MatrixRule = apps.get_model("notifications", "MatrixRule")
    MatrixRule.objects.filter(event=ROW["event"]).delete()


class Migration(migrations.Migration):
    dependencies = [("notifications", "0008_infra_change_event")]

    operations = [migrations.RunPython(seed, unseed)]
