"""Migration 0006: each workflow status takes its kind from the system status it was based on.
Migration 0007: no saved action holds a move for an approver.
Migration 0009: the workflow rules and the categories' workflows become triggers.
Migration 0011: the scenario workflows are seeded, refused over a tie, and reversed.
Migration 0012: their waiting statuses become side states of in_progress."""

from __future__ import annotations

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

BEFORE = [("lifecycle", "0005_waiting_on_requester")]
AFTER = [("lifecycle", "0006_status_kind")]


def migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


SEEDED = [("lifecycle", "0011_scenario_workflows")]
BEFORE_SEED = [("lifecycle", "0010_drop_clarify_and_auto_reply_statuses")]
SCENARIOS = ("Security", "Mass incident", "High priority", "Human-reviewed")


@pytest.fixture(autouse=True)
def back_to_the_latest():
    yield
    before = migrate(BEFORE_SEED)
    before.get_model("lifecycle", "WorkflowTrigger").objects.all().delete()
    before.get_model("lifecycle", "Workflow").objects.filter(name__in=SCENARIOS)._raw_delete(
        connection.alias
    )
    executor = MigrationExecutor(connection)
    migrate(executor.loader.graph.leaf_nodes())


def test_every_status_keeps_what_its_system_status_meant():
    old = migrate(BEFORE)
    SystemStatus = old.get_model("lifecycle", "SystemStatus")
    WorkflowStatus = old.get_model("lifecycle", "WorkflowStatus")
    bases = dict(WorkflowStatus.objects.values_list("key", "base__name"))
    meant = {
        name: "completed" if done else "backlog" if backlog else "active"
        for name, backlog, done in SystemStatus.objects.values_list(
            "name", "is_backlog", "is_completed"
        )
    }

    new = migrate(AFTER)

    kinds = dict(new.get_model("lifecycle", "WorkflowStatus").objects.values_list("key", "kind"))
    assert kinds == {key: meant[base] for key, base in bases.items()}
    assert {kinds["new"], kinds["resolved"], kinds["on_hold"]} == {
        "backlog",
        "completed",
        "active",
    }


def test_a_saved_action_naming_the_system_status_names_the_kind():
    old = migrate(BEFORE)
    WorkflowStatus = old.get_model("lifecycle", "WorkflowStatus")
    WorkflowAction = old.get_model("lifecycle", "WorkflowAction")
    action = WorkflowAction.objects.create(
        status=WorkflowStatus.objects.get(key="resolved"),
        action="send_email",
        params={"to": "a@b.c", "subject": "Now {{ticket.baseStatus}}", "body": "x"},
    )

    new = migrate(AFTER)

    saved = new.get_model("lifecycle", "WorkflowAction").objects.get(pk=action.pk)
    assert saved.params["subject"] == "Now {{ticket.statusKind}}"


def test_a_saved_approval_action_is_dropped():
    old = migrate(AFTER)
    WorkflowStatus = old.get_model("lifecycle", "WorkflowStatus")
    WorkflowAction = old.get_model("lifecycle", "WorkflowAction")
    action = WorkflowAction.objects.create(
        status=WorkflowStatus.objects.get(key="resolved"),
        action="require_approval",
        params={"approvers": "manager1"},
    )

    new = migrate([("lifecycle", "0007_drop_approvals")])

    assert not new.get_model("lifecycle", "WorkflowAction").objects.filter(pk=action.pk).exists()


RULES = [("lifecycle", "0008_workflow_rules"), ("categories", "0004_category_workflow")]
TRIGGERS = [("lifecycle", "0009_workflow_triggers")]


def two_workflows(apps):
    Workflow = apps.get_model("lifecycle", "Workflow")
    return Workflow.objects.create(name="Network desk"), Workflow.objects.create(name="Major")


def test_the_rules_and_the_categories_workflows_become_triggers():
    old = migrate(RULES)
    desk, major = two_workflows(old)
    old.get_model("categories", "Category").objects.filter(slug="network").update(workflow=desk)
    old.get_model("lifecycle", "WorkflowRule").objects.create(
        order=1, category_id="network", priority="P1", workflow=major, change_reason="P1s"
    )

    new = migrate(TRIGGERS)

    triggers = new.get_model("lifecycle", "WorkflowTrigger").objects.order_by("created_at")
    assert [(t.workflow.name, t.category_id, t.priority) for t in triggers] == [
        ("Major", "network", "P1"),
        ("Network desk", "network", None),
    ]
    assert triggers[0].change_reason == "P1s"
    assert "ADR-0058" in triggers[1].change_reason


def test_a_rule_and_the_same_category_workflow_become_one_trigger():
    old = migrate(RULES)
    desk, _ = two_workflows(old)
    old.get_model("categories", "Category").objects.filter(slug="network").update(workflow=desk)
    old.get_model("lifecycle", "WorkflowRule").objects.create(
        order=1, category_id="network", workflow=desk, change_reason="network"
    )

    new = migrate(TRIGGERS)

    triggers = new.get_model("lifecycle", "WorkflowTrigger").objects.all()
    assert [(t.workflow.name, t.category_id, t.change_reason) for t in triggers] == [
        ("Network desk", "network", "network")
    ]


def p1_rule_beats_the_category(rule, pick, desk, major):
    pick("network", desk)
    rule(1, major, priority="P1")


def p1_before_a_network_p1_rule(rule, pick, desk, major):
    rule(1, major, priority="P1")
    rule(2, desk, category_id="network", priority="P1")


def catch_all_before_a_category(rule, pick, desk, major):
    pick("network", desk)
    rule(1, major)


@pytest.mark.parametrize(
    "setup",
    [p1_rule_beats_the_category, p1_before_a_network_p1_rule, catch_all_before_a_category],
)
def test_a_setup_whose_tickets_would_move_stops_the_migration(setup):
    old = migrate(RULES)
    desk, major = two_workflows(old)
    Category = old.get_model("categories", "Category")
    WorkflowRule = old.get_model("lifecycle", "WorkflowRule")

    def rule(order, workflow, **keys):
        WorkflowRule.objects.create(order=order, workflow=workflow, change_reason="x", **keys)

    def pick(slug, workflow):
        Category.objects.filter(slug=slug).update(workflow=workflow)

    setup(rule, pick, desk, major)
    try:
        with pytest.raises(RuntimeError, match="would change where these tickets go"):
            migrate(TRIGGERS)
    finally:
        WorkflowRule.objects.all().delete()
        Category.objects.update(workflow=None)


def test_a_trigger_that_would_tie_with_the_seeded_ones_stops_the_seed():
    old = migrate(BEFORE_SEED)
    Workflow = old.get_model("lifecycle", "Workflow")
    WorkflowTrigger = old.get_model("lifecycle", "WorkflowTrigger")
    desk = Workflow.objects.create(name="Network desk", transition_policy="open")
    WorkflowTrigger.objects.create(workflow=desk, category_id="network", change_reason="test")

    with pytest.raises(RuntimeError, match="tie with triggers already there"):
        migrate(SEEDED)


def test_a_workflow_already_named_like_a_seeded_one_stops_the_seed():
    old = migrate(BEFORE_SEED)
    old.get_model("lifecycle", "Workflow").objects.create(name="Security", transition_policy="open")

    with pytest.raises(RuntimeError, match="Security already exist"):
        migrate(SEEDED)


def test_the_seed_reverses():
    migrate(SEEDED)
    old = migrate(BEFORE_SEED)

    names = set(old.get_model("lifecycle", "Workflow").objects.values_list("name", flat=True))
    assert names.isdisjoint(SCENARIOS)
    assert not old.get_model("lifecycle", "WorkflowTrigger").objects.exists()


def test_the_waiting_statuses_become_side_states_and_back():
    def drawn(apps, name):
        Transition = apps.get_model("lifecycle", "Transition")
        return {
            (t.from_status.key, t.to_status.key, t.is_bidirectional)
            for t in Transition.objects.filter(workflow__name=name).select_related(
                "from_status", "to_status"
            )
        }

    line = migrate(SEEDED)
    assert ("on_hold", "resolved", False) in drawn(line, "High priority")

    sides = migrate([("lifecycle", "0012_scenario_side_states")])
    assert {("in_progress", "on_hold", True), ("in_progress", "resolved", False)} <= drawn(
        sides, "High priority"
    )
    assert ("on_hold", "resolved", False) not in drawn(sides, "High priority")

    back = migrate(SEEDED)
    assert ("on_hold", "resolved", False) in drawn(back, "High priority")
    assert ("in_progress", "resolved", False) not in drawn(back, "High priority")
