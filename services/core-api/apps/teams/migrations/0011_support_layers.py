"""Turns the per-category support departments into support layers L1, L2 and L3, with security
apart (ADR-0067 amendment). The reverse does nothing."""

from django.db import migrations
from django.utils import timezone

# code, slug, name
L1 = ("L1", "l1", "Service desk (L1)")
L2 = ("L2", "l2", "Specialists (L2)")
L3 = ("L3", "l3", "Engineering (L3)")
L3_CATEGORY = "platform"
STAFF = ["technician", "manager", "security"]
HEAD_ROLE = "urn:smart-ticket:role:system:department-head"
LEAD_ROLE = "urn:smart-ticket:role:system:team-lead"


def adopt(apps, schema_editor):
    Category = apps.get_model("categories", "Category")
    Department = apps.get_model("accounts", "Department")
    TeamCategory = apps.get_model("teams", "TeamCategory")
    live = Department.objects.filter(archived_at__isnull=True)
    fallback = live.filter(is_fallback=True).first()
    if fallback is None or fallback.code == L1[0]:
        return
    security_slugs = set(Category.objects.filter(is_security=True).values_list("slug", flat=True))
    security_ids = set(
        TeamCategory.objects.filter(category__in=security_slugs).values_list("team_id", flat=True)
    )
    owners = set(TeamCategory.objects.values_list("team_id", flat=True)) | {fallback.pk}
    old = list(
        live.filter(pk__in=owners - security_ids, is_default=False)
        .exclude(code__in=[L1[0], L2[0], L3[0]])
        .order_by("code")
    )
    l3_owner_id = (
        TeamCategory.objects.filter(category=L3_CATEGORY).values_list("team_id", flat=True).first()
    )
    layers = {code: layer(apps, fallback, code, slug, name) for code, slug, name in (L1, L2, L3)}

    TeamCategory.objects.exclude(category__in=security_slugs).update(team=layers["L1"])
    live.filter(is_fallback=True).update(is_fallback=False)
    Department.objects.filter(pk=layers["L1"].pk).update(is_fallback=True)

    for department in old:
        if department.pk == fallback.pk:
            target = layers["L1"]
        elif department.pk == l3_owner_id:
            target = layers["L3"]
        else:
            target = layers["L2"]
        merge(apps, department, target)


def layer(apps, fallback, code, slug, name):
    """The live layer department `code`, created beside the fallback when missing."""
    Department = apps.get_model("accounts", "Department")
    found = Department.objects.filter(archived_at__isnull=True, code=code).first()
    if found is not None:
        return found
    return Department.objects.create(
        code=code,
        slug=slug,
        name=name,
        parent_id=fallback.parent_id,
        strategy=fallback.strategy,
        max_open_per_member=fallback.max_open_per_member,
        calendar_id=fallback.calendar_id,
    )


def merge(apps, department, target):
    """Moves a department's open tickets, people, head and sub-departments to `target`, points
    workflow actions naming it there, and archives it."""
    Assignment = apps.get_model("accounts", "Assignment")
    Department = apps.get_model("accounts", "Department")
    Ticket = apps.get_model("tickets", "Ticket")
    User = apps.get_model("accounts", "User")
    WorkflowAction = apps.get_model("lifecycle", "WorkflowAction")
    now = timezone.now()

    Ticket.objects.filter(team=department, resolved_at__isnull=True).update(
        team=target, assigned_team=target.slug
    )
    User.objects.filter(department=department, is_active=True).update(
        department=target, last_assigned_at=None
    )
    Department.objects.filter(parent=department, archived_at__isnull=True).update(parent=target)
    for action in WorkflowAction.objects.filter(action="assign_team"):
        if action.params.get("team") == department.slug:
            action.params = {**action.params, "team": target.slug}
            action.save(update_fields=["params"])

    head = User.objects.filter(pk=department.head_id, is_active=True).first()
    for scope in ("scope_department", "scope_team"):
        Assignment.objects.filter(ended_at__isnull=True, **{scope: department}).update(
            ended_at=now, ended_reason="department_archived"
        )
    Department.objects.filter(pk=department.pk).update(head=None, archived_at=now)
    target.refresh_from_db(fields=["head"])
    if head is not None and target.head_id is None:
        Department.objects.filter(pk=target.pk).update(head=head)
        target.head_id = head.pk
        grant_head(apps, target, head)


def grant_head(apps, department, head):
    """Gives a new head the grants a head and, for support staff, a team lead hold."""
    Assignment = apps.get_model("accounts", "Assignment")
    Role = apps.get_model("accounts", "Role")
    wanted = [(HEAD_ROLE, "department", "scope_department_id", f"heads {department.code}")]
    if head.role in STAFF:
        wanted.append((LEAD_ROLE, "team", "scope_team_id", f"leads team {department.slug}"))
    for urn, kind, column, reason in wanted:
        role = Role.objects.filter(urn=urn).first()
        if role is None:
            continue
        key = {"user_id": head.pk, "role": role, "scope_kind": kind, column: department.pk}
        if not Assignment.objects.filter(ended_at__isnull=True, **key).exists():
            Assignment.objects.create(source="structural", reason=reason, **key)


class Migration(migrations.Migration):
    dependencies = [
        ("teams", "0010_reassignment_from_tags_reassignment_to_tags"),
        ("accounts", "0017_departments_take_team_scope"),
        ("categories", "0009_categoryevalrun_auto_applied_and_more"),
        ("lifecycle", "0016_security_replaces_owner"),
        ("tickets", "0034_ticket_reply_drafts"),
    ]

    operations = [migrations.RunPython(adopt, migrations.RunPython.noop)]
