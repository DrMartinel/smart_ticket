"""Which workflow a ticket enters at handoff: the most specific matching trigger, else the
default; and the tickets two workflows' triggers would tie on. No database."""

from __future__ import annotations

import uuid

from apps.lifecycle.domain.selection import select_workflow, ties
from apps.lifecycle.models import WorkflowTrigger

DEFAULT_WF = uuid.uuid4()


def trigger(
    *,
    category: str | None = None,
    branch: str | None = None,
    priority: str | None = None,
    active: bool = True,
    workflow: uuid.UUID | None = None,
) -> WorkflowTrigger:
    return WorkflowTrigger(
        id=uuid.uuid4(),
        category_id=category,
        branch=branch,
        priority=priority,
        workflow_id=workflow or uuid.uuid4(),
        is_active=active,
    )


def select(triggers, category="network", branch="auto_route", priority="P1", **kw):
    return select_workflow(triggers, category, branch, priority, default_workflow=DEFAULT_WF, **kw)


# ── selection ──


def test_a_more_specific_trigger_wins_over_a_broader_one():
    broad = trigger(category="network")
    specific = trigger(category="network", priority="P1")

    chosen = select([broad, specific])

    assert (chosen.workflow_id, chosen.selected_by, chosen.trigger) == (
        specific.workflow_id,
        str(specific.id),
        specific,
    )


def test_a_null_key_matches_any_value():
    anything = trigger()

    assert select([anything], category=None, branch=None, priority=None).trigger == anything


def test_a_trigger_needs_every_key_it_sets_to_match():
    p1_network = trigger(category="network", priority="P1")

    assert select([p1_network], priority="P2").trigger is None
    assert select([p1_network], category="software").trigger is None
    assert select([p1_network]).trigger == p1_network


def test_a_branch_trigger_does_not_match_another_branch():
    reviewed = trigger(branch="hitl")

    assert select([reviewed], branch="auto_route").trigger is None
    assert select([reviewed], branch="hitl").trigger == reviewed


def test_an_inactive_trigger_never_matches():
    off = trigger(category="network", active=False)

    chosen = select([off])

    assert (chosen.workflow_id, chosen.selected_by) == (DEFAULT_WF, "default")


def test_the_preview_can_include_inactive_triggers():
    off = trigger(category="network", active=False)

    assert select([off], include_inactive=True).trigger == off


def test_no_match_with_a_category_enters_the_default():
    chosen = select([trigger(category="software")])

    assert (chosen.workflow_id, chosen.selected_by, chosen.trigger) == (DEFAULT_WF, "default", None)


def test_no_match_without_a_category_stays_in_the_current_workflow():
    chosen = select([trigger(category="software")], category=None)

    assert (chosen.workflow_id, chosen.selected_by) == (None, "current")


def test_no_triggers_at_all_enters_the_default():
    assert select([]).workflow_id == DEFAULT_WF


def test_the_choice_does_not_depend_on_the_triggers_order():
    w = uuid.uuid4()
    a, b = trigger(category="network", workflow=w), trigger(priority="P1", workflow=w)
    first, second = select([a, b]), select([b, a])

    assert (first.workflow_id, first.selected_by, first.trigger) == (
        second.workflow_id,
        second.selected_by,
        second.trigger,
    )
    assert first.workflow_id == w

    broad = trigger(category="network")
    specific = trigger(category="network", priority="P1")
    assert (
        select([broad, specific]).selected_by
        == select([specific, broad]).selected_by
        == str(specific.id)
    )


# ── ties ──


def test_two_workflows_with_the_same_trigger_tie():
    a, b = trigger(category="network"), trigger(category="network")

    found = ties([a, b])

    assert [(t.category, t.branch, t.priority) for t in found] != []
    assert all(set(t.workflow_ids) == {a.workflow_id, b.workflow_id} for t in found)
    assert all(t.category == "network" for t in found)


def test_two_one_key_triggers_on_different_keys_tie_where_they_overlap():
    network = trigger(category="network")
    p1 = trigger(priority="P1")

    found = ties([network, p1])

    assert [(t.category, t.branch, t.priority) for t in found] == [("network", None, "P1")]


def test_a_more_specific_trigger_breaks_a_tie():
    network = trigger(category="network")
    p1 = trigger(priority="P1")
    both = trigger(category="network", priority="P1", workflow=network.workflow_id)

    assert ties([network, p1, both]) == []


def test_overlapping_triggers_on_one_workflow_are_not_a_tie():
    w = uuid.uuid4()

    assert ties([trigger(category="network", workflow=w), trigger(priority="P1", workflow=w)]) == []


def test_an_inactive_trigger_cannot_tie():
    assert ties([trigger(category="network"), trigger(category="network", active=False)]) == []


def test_a_catch_all_on_each_of_two_workflows_ties_on_every_ticket():
    found = ties([trigger(), trigger()])

    assert [(t.category, t.branch, t.priority) for t in found] == [(None, None, None)]


def test_no_triggers_have_no_ties():
    assert ties([]) == []


def test_the_preview_notes_inactive_triggers_on_two_workflows_that_tie():
    a = trigger(category="network", active=False)
    b = trigger(category="network", active=False)

    chosen = select([a, b], include_inactive=True)

    assert set(chosen.tied) == {a.workflow_id, b.workflow_id}
    assert select([a, b]).tied == ()
