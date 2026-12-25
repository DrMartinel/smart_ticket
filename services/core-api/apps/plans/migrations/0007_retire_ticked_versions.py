"""Retires every version in shadow or live: each was approved on tickets whose reporter had let
support start the server (ADR-0083)."""

from django.db import migrations
from django.utils import timezone


def forward(apps, schema_editor):
    apps.get_model("plans", "Plan").objects.filter(state__in=["shadow", "live"]).update(
        state="retired", retired_at=timezone.now()
    )


class Migration(migrations.Migration):
    dependencies = [("plans", "0006_loop_choice")]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
