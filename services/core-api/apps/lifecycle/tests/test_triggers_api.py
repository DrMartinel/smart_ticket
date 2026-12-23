"""The workflow trigger endpoints: who may read and change them, every refusal, ties, the audit
rows and the preview (ADR-0058)."""

from __future__ import annotations

import json

import pytest

from apps.audit.models import AuditLog
from apps.categories.models import Category
from apps.lifecycle.domain.errors import LifecycleError, WorkflowTriggerError
from apps.lifecycle.domain.vocabulary import (
    FailureCode,
    TransitionPolicy,
    TriggerRefusal,
)
from apps.lifecycle.models import Transition, Workflow, WorkflowTrigger
from apps.lifecycle.request_schema import StatusIn, WorkflowIn
from apps.lifecycle.services.config import workflow_config
from apps.lifecycle.services.triggers import workflow_triggers
from apps.lifecycle.tests.conftest import StrictFlow, put_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_seeded_triggers")]

PREVIEW = "/api/lifecycle/triggers/preview"
MISSING = "00000000-0000-0000-0000-000000000000"


def send(client, method: str, url: str, body: dict | None = None):
    return getattr(client, method)(url, json.dumps(body or {}), content_type="application/json")


def open_workflow(name: str, actor) -> Workflow:
    """An open workflow: a handed-off ticket can always move on."""
    return workflow_config.create_workflow(
        WorkflowIn(name=name, transition_policy=TransitionPolicy.OPEN), actor=actor
    )


@pytest.fixture
def major(manager_user) -> Workflow:
    return open_workflow("Major", manager_user)


@pytest.fixture
def minor(manager_user) -> Workflow:
    return open_workflow("Minor", manager_user)


@pytest.fixture
def admin(api_as, manager_user):
    return api_as(manager_user)


def url(workflow: Workflow, trigger: dict | str | None = None) -> str:
    base = f"/api/lifecycle/workflows/{workflow.id}/triggers"
    if trigger is None:
        return base
    return f"{base}/{trigger['id'] if isinstance(trigger, dict) else trigger}"


def create(client, workflow: Workflow, **body):
    return send(client, "post", url(workflow), {"reason": "P1s", **body})


def edit(client, workflow: Workflow, trigger: dict, **body):
    return send(client, "patch", url(workflow, trigger), {"reason": "x", **body})


def delete(client, workflow: Workflow, trigger: dict, reason: str = "x"):
    return send(client, "delete", url(workflow, trigger), {"reason": reason})


def refusal(response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


def audits(event: str) -> list[dict]:
    return [a.payload for a in AuditLog.objects.filter(event=event).order_by("occurred_at")]


# ── who may ──


def test_an_employee_cannot_read_the_triggers(api_as, employee_user, major):
    client = api_as(employee_user)

    assert client.get(f"/api/lifecycle/workflows/{major.id}").status_code == 403
    assert client.get(PREVIEW).status_code == 403


def test_a_technician_reads_but_cannot_change_the_triggers(api_as, technician_user, major):
    client = api_as(technician_user)

    assert client.get(PREVIEW).status_code == 200
    assert create(client, major).status_code == 403
    assert not WorkflowTrigger.objects.exists()


# ── ties ──


def test_a_tie_between_two_workflows_is_refused(admin, major, minor):
    create(admin, major, category="network")

    response = create(admin, minor, category="network")

    assert refusal(response) == (422, TriggerRefusal.TRIGGERS_TIE)
    tickets = response.json()["details"]["tickets"]
    assert tickets and all(t["category"] == "network" for t in tickets)
    assert all(sorted(t["workflows"]) == ["Major", "Minor"] for t in tickets)
    assert WorkflowTrigger.objects.count() == 1
    assert audits("workflow_trigger_created") and len(audits("workflow_trigger_created")) == 1


def test_two_one_key_triggers_that_overlap_are_refused(admin, major, minor):
    create(admin, major, category="network")

    response = create(admin, minor, priority="P1")

    assert refusal(response) == (422, TriggerRefusal.TRIGGERS_TIE)
    assert response.json()["details"]["tickets"] == [
        {"category": "network", "branch": None, "priority": "P1", "workflows": ["Major", "Minor"]}
    ]


def test_a_more_specific_trigger_first_lets_an_overlapping_one_in(admin, major, minor):
    create(admin, major, category="network")
    create(admin, major, category="network", priority="P1")

    assert create(admin, minor, priority="P1").status_code == 201


def test_removing_the_trigger_that_broke_a_tie_is_refused(admin, major, minor):
    create(admin, major, category="network")
    breaker = create(admin, major, category="network", priority="P1").json()
    create(admin, minor, priority="P1")

    refusals = [delete(admin, major, breaker), edit(admin, major, breaker, is_active=False)]

    assert [refusal(r) for r in refusals] == [(422, TriggerRefusal.TRIGGERS_TIE)] * 2
    assert WorkflowTrigger.objects.get(pk=breaker["id"]).is_active
    assert audits("workflow_trigger_deleted") == []


def test_an_edit_that_makes_a_tie_is_refused(admin, major, minor):
    create(admin, major, category="network")
    other = create(admin, minor, category="platform").json()

    response = edit(admin, minor, other, category="network")

    assert refusal(response) == (422, TriggerRefusal.TRIGGERS_TIE)
    assert WorkflowTrigger.objects.get(pk=other["id"]).category_id == "platform"


def test_turning_on_a_trigger_that_ties_is_refused(admin, major, minor):
    create(admin, major, category="network")
    off = create(admin, minor, category="network", is_active=False).json()

    assert refusal(edit(admin, minor, off, is_active=True)) == (422, TriggerRefusal.TRIGGERS_TIE)


def test_overlapping_triggers_on_one_workflow_are_allowed(admin, major):
    create(admin, major, category="network")

    assert create(admin, major, priority="P1").status_code == 201


# ── create, list, edit, delete ──


def test_a_trigger_is_added_shown_on_its_workflow_and_audited(admin, major):
    response = create(admin, major, category="network", branch="hitl")

    assert response.status_code == 201
    body = response.json()
    assert (body["workflow_id"], body["category"], body["branch"], body["priority"]) == (
        str(major.id),
        "network",
        "hitl",
        None,
    )
    [listed] = [w for w in admin.get("/api/lifecycle/workflows").json() if w["id"] == str(major.id)]
    assert [t["id"] for t in listed["triggers"]] == [body["id"]]
    detail = admin.get(f"/api/lifecycle/workflows/{major.id}").json()
    assert [t["id"] for t in detail["triggers"]] == [body["id"]]
    [audit] = audits("workflow_trigger_created")
    assert (audit["trigger"], audit["reason"]) == (body["id"], "P1s")


def test_an_edit_sets_a_key_back_to_any_and_keeps_the_ones_left_out(admin, major):
    trigger = create(admin, major, category="network", priority="P1").json()

    response = edit(admin, major, trigger, priority=None)

    assert response.status_code == 200
    assert (response.json()["category"], response.json()["priority"]) == ("network", None)
    [audit] = audits("workflow_trigger_changed")
    assert (audit["before"]["priority"], audit["after"]["priority"]) == ("P1", None)


def test_an_edit_that_changes_nothing_writes_no_audit_row(admin, major):
    trigger = create(admin, major, priority="P1").json()

    assert edit(admin, major, trigger, priority="P1").status_code == 200
    assert audits("workflow_trigger_changed") == []


def test_a_deleted_trigger_is_gone_and_audited(admin, major):
    trigger = create(admin, major, priority="P1").json()

    assert delete(admin, major, trigger, reason="not needed").status_code == 204

    assert not WorkflowTrigger.objects.exists()
    [audit] = audits("workflow_trigger_deleted")
    assert (audit["trigger"], audit["reason"]) == (trigger["id"], "not needed")


def test_the_default_workflow_may_have_a_trigger(admin):
    assert create(admin, Workflow.objects.default(), category="network").status_code == 201


def test_a_workflow_with_a_trigger_cannot_be_deleted(admin, manager_user, major):
    trigger = create(admin, major, priority="P1").json()

    with pytest.raises(LifecycleError) as refused:
        workflow_config.delete_workflow(major, actor=manager_user)

    assert (refused.value.code, refused.value.details) == (
        FailureCode.WORKFLOW_IN_USE,
        {"triggers": [trigger["id"]]},
    )


# ── refusals ──


@pytest.mark.parametrize("reason", ["", "   "])
def test_a_change_without_a_reason_is_refused(admin, major, reason):
    trigger = create(admin, major, priority="P1").json()

    refusals = [
        create(admin, major, reason=reason),
        edit(admin, major, trigger, priority="P2", reason=reason),
        delete(admin, major, trigger, reason=reason),
    ]

    assert [refusal(r) for r in refusals] == [(422, TriggerRefusal.REASON_REQUIRED)] * 3
    assert WorkflowTrigger.objects.get().priority == "P1"


def test_an_unknown_trigger_or_one_on_another_workflow_is_refused(admin, major, minor):
    on_major = create(admin, major, priority="P1").json()

    refusals = [
        edit(admin, major, {"id": MISSING}, priority="P2"),
        delete(admin, major, {"id": MISSING}),
        edit(admin, minor, on_major, priority="P2"),
        delete(admin, minor, on_major),
    ]

    assert [refusal(r) for r in refusals] == [(404, TriggerRefusal.TRIGGER_NOT_FOUND)] * 4
    assert WorkflowTrigger.objects.get().priority == "P1"


def test_a_trigger_on_an_unknown_workflow_is_a_404(admin):
    response = send(admin, "post", f"/api/lifecycle/workflows/{MISSING}/triggers", {"reason": "x"})

    assert response.status_code == 404


def test_a_strict_workflow_with_no_way_out_of_a_handoff_status_is_refused(
    admin, strict: StrictFlow
):
    response = create(admin, strict.workflow, priority="P1")

    assert refusal(response) == (422, TriggerRefusal.WORKFLOW_HAS_NO_WAY_OUT)
    assert response.json()["details"] == {"statuses": ["auto_routed", "escalated", "reopened"]}
    assert not WorkflowTrigger.objects.exists()


def test_turning_on_a_trigger_on_a_workflow_with_no_way_out_is_refused(admin, major):
    trigger = create(admin, major, is_active=False).json()
    Workflow.objects.filter(pk=major.pk).update(transition_policy=TransitionPolicy.STRICT.value)

    response = edit(admin, major, trigger, is_active=True)

    assert refusal(response) == (422, TriggerRefusal.WORKFLOW_HAS_NO_WAY_OUT)


@pytest.mark.parametrize("slug", ["facilities", "network"])
def test_an_unknown_or_inactive_category_is_refused(admin, major, slug):
    Category.objects.filter(slug="network").update(is_active=False)

    assert refusal(create(admin, major, category=slug)) == (422, TriggerRefusal.UNKNOWN_CATEGORY)


def test_a_trigger_whose_category_was_deactivated_can_still_be_turned_off(admin, major):
    trigger = create(admin, major, category="network").json()
    Category.objects.filter(slug="network").update(is_active=False)

    response = edit(admin, major, trigger, category="network", is_active=False)

    assert response.status_code == 200
    assert response.json()["is_active"] is False


def test_a_trigger_whose_workflow_lost_its_way_out_can_still_be_turned_off(admin, major):
    trigger = create(admin, major).json()
    Workflow.objects.filter(pk=major.pk).update(transition_policy=TransitionPolicy.STRICT.value)

    response = edit(admin, major, trigger, is_active=False)

    assert response.status_code == 200
    assert response.json()["is_active"] is False


def test_a_triggered_workflow_cannot_be_made_strict_without_a_way_out(admin, major):
    create(admin, major)

    response = send(
        admin, "patch", f"/api/lifecycle/workflows/{major.id}", {"transition_policy": "strict"}
    )

    assert refusal(response) == (422, FailureCode.WORKFLOW_HAS_NO_WAY_OUT)
    major.refresh_from_db()
    assert major.transition_policy == TransitionPolicy.OPEN.value


def test_a_workflow_with_no_active_trigger_can_be_made_strict(admin, major):
    create(admin, major, is_active=False)

    response = send(
        admin, "patch", f"/api/lifecycle/workflows/{major.id}", {"transition_policy": "strict"}
    )

    assert response.status_code == 200


@pytest.fixture
def strict_with_exits(admin, major) -> Workflow:
    """A strict workflow with a trigger and one transition out of every handoff status."""
    goal = workflow_config.add_status(major, StatusIn(name="Goal", color="#336699"))
    for key in workflow_config.category_dead_ends(
        Workflow(pk=major.pk, transition_policy=TransitionPolicy.STRICT.value)
    ):
        Transition.objects.create(
            workflow=major,
            from_status=major.statuses.get(key=key),
            to_status=goal,
            name=key,
        )
    Workflow.objects.filter(pk=major.pk).update(transition_policy=TransitionPolicy.STRICT.value)
    major.refresh_from_db()
    assert create(admin, major).status_code in (200, 201)
    return major


def test_a_trigger_is_refused_when_its_workflow_was_made_strict_since_it_was_read(major):
    read = Workflow.objects.get(pk=major.pk)
    Workflow.objects.filter(pk=major.pk).update(transition_policy=TransitionPolicy.STRICT.value)

    with pytest.raises(WorkflowTriggerError) as refused:
        workflow_triggers.check_way_out(read)

    assert refused.value.code == TriggerRefusal.WORKFLOW_HAS_NO_WAY_OUT


def test_the_last_transition_out_of_a_handoff_status_cannot_be_deleted(admin, strict_with_exits):
    transition = strict_with_exits.transitions.get(name="escalated")

    response = send(admin, "delete", f"/api/lifecycle/transitions/{transition.id}")

    assert refusal(response) == (422, FailureCode.WORKFLOW_HAS_NO_WAY_OUT)
    assert response.json()["details"] == {"statuses": ["escalated"]}
    assert strict_with_exits.transitions.filter(name="escalated").exists()


def test_a_refused_status_deletion_moves_no_ticket(admin, strict_with_exits, ticket):
    status = strict_with_exits.transitions.get(name="escalated").to_status
    other = workflow_config.add_status(strict_with_exits, StatusIn(name="Other", color="#336699"))
    put_in(ticket, status)

    response = admin.delete(f"/api/lifecycle/statuses/{status.id}?migrate_to={other.id}")

    ticket.refresh_from_db()
    assert ticket.workflow_status_id == status.id
    assert refusal(response) == (422, FailureCode.WORKFLOW_HAS_NO_WAY_OUT)
    assert strict_with_exits.statuses.filter(pk=status.pk).exists()


@pytest.mark.parametrize("branch", ["auto_reply", "clarify"])
def test_a_trigger_on_a_removed_branch_is_refused(admin, major, branch):
    assert create(admin, major, branch=branch).status_code == 422


# ── preview ──


def test_the_preview_names_the_most_specific_matching_trigger(admin, major, minor):
    create(admin, major, category="network")
    specific = create(admin, minor, category="network", priority="P1").json()

    body = admin.get(PREVIEW, {"category": "network", "priority": "P1"}).json()

    assert (body["workflow_name"], body["selected_by"], body["trigger_id"]) == (
        "Minor",
        specific["id"],
        specific["id"],
    )


def test_the_preview_falls_back_to_the_default(admin, major):
    create(admin, major, category="network")

    body = admin.get(PREVIEW, {"category": "platform"}).json()

    assert (body["workflow_id"], body["selected_by"], body["trigger_id"]) == (
        str(Workflow.objects.default().id),
        "default",
        None,
    )


def test_the_preview_counts_an_inactive_trigger_only_when_asked(admin, major):
    off = create(admin, major, category="network", is_active=False).json()

    assert admin.get(PREVIEW, {"category": "network"}).json()["selected_by"] == "default"
    asked = admin.get(PREVIEW, {"category": "network", "include_inactive": True}).json()
    assert asked["trigger_id"] == off["id"]


def test_the_preview_keeps_a_ticket_with_no_category_and_no_trigger_where_it_is(admin, major):
    create(admin, major, category="network")

    body = admin.get(PREVIEW).json()

    assert (body["workflow_id"], body["selected_by"]) == (None, "current")


def test_the_preview_names_workflows_whose_inactive_triggers_tie(admin, major, minor):
    create(admin, major, category="network", is_active=False)
    create(admin, minor, category="network", is_active=False)

    asked = admin.get(PREVIEW, {"category": "network", "include_inactive": True}).json()

    assert asked["tied_workflows"] == ["Major", "Minor"]
    assert admin.get(PREVIEW, {"category": "network"}).json()["tied_workflows"] == []
