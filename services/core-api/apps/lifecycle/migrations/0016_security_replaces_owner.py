"""Keeps `assign_team` actions that name a security team replacing a ticket's owner, now that the
action leaves an owned ticket alone unless told otherwise (ADR-0064)."""

from django.db import migrations


def keep_replacing(apps, schema_editor):
    Category = apps.get_model("categories", "Category")
    TeamCategory = apps.get_model("teams", "TeamCategory")
    WorkflowAction = apps.get_model("lifecycle", "WorkflowAction")
    security = Category.objects.filter(is_security=True).values("slug")
    teams = set(
        TeamCategory.objects.filter(category__in=security).values_list("team__slug", flat=True)
    )
    for action in WorkflowAction.objects.filter(action="assign_team"):
        if action.params.get("team") in teams:
            action.params = {**action.params, "replace_owner": True}
            action.save(update_fields=["params"])


def forget(apps, schema_editor):
    WorkflowAction = apps.get_model("lifecycle", "WorkflowAction")
    for action in WorkflowAction.objects.filter(action="assign_team"):
        if "replace_owner" in action.params:
            action.params = {k: v for k, v in action.params.items() if k != "replace_owner"}
            action.save(update_fields=["params"])


class Migration(migrations.Migration):
    dependencies = [
        ("lifecycle", "0015_review_refusal"),
        ("categories", "0006_cloud_categories"),
        ("teams", "0006_alter_teamcategory_category"),
    ]

    operations = [migrations.RunPython(keep_replacing, forget)]
