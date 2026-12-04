"""Turns every team into a department (ADR-0067). The reverse makes a team of every department; it
does not restore the teams as they were."""

from django.db import migrations

from apps.teams.migrations import _merge

REFERENCES = [
    ("tickets", "team_id"),
    ("team_categories", "team_id"),
    ("team_reassignments", "from_team_id"),
    ("team_reassignments", "to_team_id"),
    ("acc_assignments", "scope_team_id"),
]
TEAM_LEAD = "urn:smart-ticket:role:system:team-lead"
STAFF = ["technician", "manager", "security"]


def merge(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        teams, departments, members = _merge.read(cursor)
        plan = _merge.plan(teams, departments, members)
        if plan.problems:
            raise RuntimeError("teams can't become departments: " + "; ".join(plan.problems))
        apply(cursor, plan, teams, members)
    lead_grants(apps)


def apply(cursor, plan, teams, members):
    for department, slug in plan.slugs.items():
        cursor.execute("UPDATE acc_departments SET slug=%s WHERE id=%s", [slug, department])
    for team, code in plan.created:
        cursor.execute(
            "INSERT INTO acc_departments (id, code, slug, name, cost_centre, is_default, strategy,"
            " is_fallback) VALUES (%s, %s, %s, %s, '', false, %s, false)",
            [team.id, code, team.slug, team.name, team.strategy],
        )
    for team in teams:
        cursor.execute(
            "UPDATE acc_departments SET strategy=%s, max_open_per_member=%s, calendar_id=%s,"
            " is_fallback=%s WHERE id=%s",
            [
                team.strategy,
                team.max_open_per_member,
                team.calendar_id,
                team.is_fallback and team.is_active,
                plan.target[team.id],
            ],
        )
        if not team.is_active:
            cursor.execute("DELETE FROM team_categories WHERE team_id=%s", [team.id])
    for department, head in plan.heads.items():
        cursor.execute("UPDATE acc_departments SET head_id=%s WHERE id=%s", [head, department])
    for user, department in plan.placed.items():
        cursor.execute("UPDATE accounts_user SET department_id=%s WHERE id=%s", [department, user])
    for m in members:
        cursor.execute(
            "UPDATE accounts_user SET is_available=%s, last_assigned_at=%s WHERE id=%s",
            [m.is_available, m.last_assigned_at, m.user_id],
        )
    for table, column in REFERENCES:
        cases = " ".join(["WHEN %s THEN %s"] * len(plan.target))
        pairs = [str(v) for pair in plan.target.items() for v in pair]
        if pairs:
            cursor.execute(
                f"UPDATE {table} SET {column} = (CASE {column}::text {cases} END)::uuid"
                f" WHERE {column} IS NOT NULL",
                pairs,
            )
        cursor.execute(
            f"SELECT count(*) FROM {table} t WHERE t.{column} IS NOT NULL AND NOT EXISTS"
            f" (SELECT 1 FROM acc_departments d WHERE d.id = t.{column})"
        )
        [missing] = cursor.fetchone()
        if missing:
            raise RuntimeError(f"{missing} rows of {table}.{column} name no known team")


def lead_grants(apps):
    """Gives each staff head the grants a head and a team lead hold."""
    Department = apps.get_model("accounts", "Department")
    Assignment = apps.get_model("accounts", "Assignment")
    Role = apps.get_model("accounts", "Role")
    lead = Role.objects.filter(urn=TEAM_LEAD).first()
    head_role = Role.objects.filter(urn="urn:smart-ticket:role:system:department-head").first()
    if lead is None or head_role is None:
        return
    heads = Department.objects.filter(archived_at__isnull=True, head__is_active=True)
    for department in heads.select_related("head"):
        wanted = [(head_role, "department", "scope_department_id", f"heads {department.code}")]
        if department.head.role in STAFF:
            wanted.append((lead, "team", "scope_team_id", f"leads team {department.slug}"))
        for role, kind, column, reason in wanted:
            key = {
                "user_id": department.head_id,
                "role": role,
                "scope_kind": kind,
                column: department.id,
            }
            if not Assignment.objects.filter(ended_at__isnull=True, **key).exists():
                Assignment.objects.create(source="structural", reason=reason, **key)


def unmerge(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO team_teams (id, slug, name, strategy, max_open_per_member, calendar_id,"
            " is_fallback, is_active) SELECT id, slug, left(name, 100), strategy,"
            " max_open_per_member, calendar_id, is_fallback, archived_at IS NULL"
            " FROM acc_departments"
        )
        cursor.execute(
            "INSERT INTO team_memberships (id, team_id, user_id, role, is_available,"
            " last_assigned_at) SELECT gen_random_uuid(), d.id, u.id,"
            " CASE WHEN d.head_id = u.id THEN 'lead' ELSE 'member' END,"
            " u.is_available, u.last_assigned_at"
            " FROM accounts_user u JOIN acc_departments d ON d.id = u.department_id"
            " WHERE u.is_active AND u.role = ANY(%s)",
            [STAFF],
        )


class Migration(migrations.Migration):
    dependencies = [
        ("teams", "0007_teams_unbound"),
        ("accounts", "0009_seed_access"),
    ]

    operations = [migrations.RunPython(merge, unmerge)]
