"""Draws High priority's `on_hold` and Human-reviewed's `waiting_on_requester` as side states of
`in_progress`, two-way, with `in_progress` → `resolved` in place of the move out of the wait
(ADR-0061)."""

from django.db import migrations

# workflow, its waiting status
SIDE_STATES = [("High priority", "on_hold"), ("Human-reviewed", "waiting_on_requester")]


def statuses(apps, name, wait):
    """The workflow and its `in_progress`, waiting and `resolved` statuses, or None if any is
    missing."""
    Workflow = apps.get_model("lifecycle", "Workflow")
    workflow = Workflow.objects.filter(name=name).first()
    if workflow is None:
        return None
    found = {s.key: s for s in workflow.statuses.filter(key__in=["in_progress", wait, "resolved"])}
    if len(found) < 3:
        return None
    return workflow, found["in_progress"], found[wait], found["resolved"]


def drop(apps, schema_editor, transitions):
    """Deletes `transitions` with their rules and actions, unlinking the transfers that name
    them."""
    ids = list(transitions.values_list("id", flat=True))
    if not ids:
        return
    alias = schema_editor.connection.alias
    for model in ("TransitionRule", "WorkflowAction"):
        apps.get_model("lifecycle", model).objects.filter(transition_id__in=ids)._raw_delete(alias)
    apps.get_model("lifecycle", "Transfer").objects.filter(transition_id__in=ids).update(
        transition=None
    )
    apps.get_model("lifecycle", "Transition").objects.filter(id__in=ids)._raw_delete(alias)


def between(Transition, a, b):
    """The transition drawn from `a` to `b` or from `b` to `a`, if there is one."""
    return (
        Transition.objects.filter(from_status_id=a.id, to_status_id=b.id).first()
        or Transition.objects.filter(from_status_id=b.id, to_status_id=a.id).first()
    )


def to_side_states(apps, schema_editor):
    Transition = apps.get_model("lifecycle", "Transition")
    for name, wait in SIDE_STATES:
        found = statuses(apps, name, wait)
        if found is None:
            continue
        workflow, working, waiting, resolved = found
        hold = between(Transition, working, waiting)
        if hold is None:
            Transition.objects.create(
                workflow=workflow,
                from_status=working,
                to_status=waiting,
                name=waiting.name,
                is_bidirectional=True,
            )
        elif not hold.is_bidirectional:
            hold.is_bidirectional = True
            hold.save(update_fields=["is_bidirectional"])
        drop(
            apps, schema_editor, Transition.objects.filter(from_status=waiting, to_status=resolved)
        )
        if between(Transition, working, resolved) is None:
            Transition.objects.create(
                workflow=workflow, from_status=working, to_status=resolved, name=resolved.name
            )


def to_a_line(apps, schema_editor):
    Transition = apps.get_model("lifecycle", "Transition")
    for name, wait in SIDE_STATES:
        found = statuses(apps, name, wait)
        if found is None:
            continue
        workflow, working, waiting, resolved = found
        Transition.objects.filter(
            from_status_id=working.id, to_status_id=waiting.id, is_bidirectional=True
        ).update(is_bidirectional=False)
        drop(
            apps,
            schema_editor,
            Transition.objects.filter(from_status_id=working.id, to_status_id=resolved.id),
        )
        if between(Transition, waiting, resolved) is None:
            Transition.objects.create(
                workflow_id=workflow.id,
                from_status_id=waiting.id,
                to_status_id=resolved.id,
                name=resolved.name,
            )


class Migration(migrations.Migration):
    dependencies = [("lifecycle", "0011_scenario_workflows")]

    operations = [migrations.RunPython(to_side_states, to_a_line)]
