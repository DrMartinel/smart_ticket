"""A plan that reboots a crashed server (F23, ADR-0084)."""

from __future__ import annotations

from typing import Any

import pytest
from django.utils import timezone

from apps.itsm_mock.models import Runbook
from apps.plans.domain.beliefs import resource_beliefs
from apps.plans.domain.selection import may_act_on
from apps.plans.domain.vocabulary import Goal, IntentionState, PlanState
from apps.plans.models import Plan, PlanIntention
from apps.plans.services.history import beliefs_of, history
from apps.plans.services.intentions import intentions
from apps.plans.services.plans import plans
from apps.plans.tests.conftest import (
    handed_off,
    handoff_run,
    recheck_run,
    staff_ran,
    staff_started,
)
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.tickets.models import Ticket, TicketComment

pytestmark = pytest.mark.django_db

CODE = "RB-REBOOT-SERVER"
CRASHED = {"srv-1": "ERROR"}


@pytest.fixture
def reboots(make_plan) -> Plan:
    Runbook.objects.filter(code=CODE).update(approved_at=timezone.now())
    plan: Plan = make_plan(code="reboot_server", goal=Goal.SERVER_RECOVERED, context=[])
    return plan


def rebooted(plan: Plan, ticket: Ticket) -> PlanIntention:
    run = handoff_run(ticket, CRASHED, fault=True)
    intentions.consider(run.id)
    return PlanIntention.objects.get(ticket=ticket, plan=plan)


def test_a_live_plan_reboots_a_crashed_server_once(employee_user, reboots, cloud):
    intention = rebooted(reboots, handed_off(employee_user))

    assert intention.state == IntentionState.SENT.value
    assert cloud.changes == ["hard_reboot"]


@pytest.mark.parametrize(
    "seen",
    [
        {"servers": {"srv-1": "SHUTOFF"}},
        {"servers": {"srv-1": "ACTIVE"}},
        {"servers": CRASHED, "host_up": False},
        {"servers": CRASHED, "power": "stop"},
        {"servers": CRASHED, "source": "every_server"},
    ],
)
def test_a_server_that_is_not_a_crash_it_may_fix_is_never_rebooted(
    employee_user, reboots, cloud, seen: dict[str, Any]
):
    intentions.consider(handoff_run(handed_off(employee_user), **seen).id)

    assert cloud.changes == []
    assert not PlanIntention.objects.exists()


def test_an_unread_host_or_power_history_is_never_safe_to_reboot():
    state = ("server.state", "ok", {"status": "ERROR"})
    beliefs = resource_beliefs("srv-1", "p", "server", "named", [state], [], 1)

    assert not may_act_on(Goal.SERVER_RECOVERED, beliefs)


def test_start_and_reboot_plans_never_match_the_same_server(employee_user):
    for status in ("SHUTOFF", "ERROR", "ACTIVE"):
        run = handoff_run(handed_off(employee_user), {"srv-1": status})
        (beliefs,) = beliefs_of(run)
        assert sum(may_act_on(g, beliefs) for g in Goal) <= 1


def test_a_server_still_in_error_after_the_reboot_reaches_a_person(employee_user, reboots, cloud):
    ticket = handed_off(employee_user)
    intention = rebooted(reboots, ticket)
    check = recheck_run(intention.cue_run, "ERROR", "still")
    PlanIntention.objects.filter(pk=intention.pk).update(recheck_run=check)

    intentions.on_recheck_done(check)

    intention.refresh_from_db()
    assert intention.state == IntentionState.GOAL_NOT_REACHED.value
    note = TicketComment.objects.filter(ticket=ticket).latest("created_at").body_masked
    assert "was sent a reboot" in note
    assert "it is still not running" in note


def test_a_reboot_made_without_the_runbook_leaves_the_ticket_out(employee_user):
    by_runbook, by_hand = handed_off(employee_user), handed_off(employee_user)
    handoff_run(by_runbook, CRASHED)
    handoff_run(by_hand, {"srv-2": "ERROR"})
    staff_ran(by_runbook, "srv-1", code=CODE)
    staff_started(by_hand, "srv-2", change="hard_reboot")
    Ticket.objects.update(resolved_at=timezone.now())

    cases = history.cases(Runbook.objects.get(code=CODE))

    assert [(c.ticket, c.started) for c in cases] == [(by_runbook.public_id, frozenset({"srv-1"}))]


def test_a_plan_stops_acting_once_its_runbook_makes_another_change(employee_user, reboots, cloud):
    Runbook.objects.filter(code=CODE).update(config={"change": "start"})

    intention = rebooted(reboots, handed_off(employee_user))

    assert intention.state == IntentionState.SEND_FAILED.value
    assert cloud.changes == []


def test_a_watching_reboot_plan_sends_nothing(employee_user, reboots, cloud):
    Plan.objects.filter(pk=reboots.pk).update(state=PlanState.SHADOW.value)

    assert rebooted(reboots, handed_off(employee_user)).state == IntentionState.SHADOW.value
    assert cloud.changes == []


def test_with_automation_off_nothing_is_rebooted(employee_user, reboots, cloud):
    flags_off(FlagBranch.RUNBOOK_AUTO)

    intentions.consider(handoff_run(handed_off(employee_user), CRASHED).id)

    assert cloud.changes == []


def test_each_cloud_runbook_has_its_own_goal():
    assert {(g, r.code) for g, r in plans.automatable()} == {
        (Goal.SERVER_RUNNING, "RB-START-SERVER"),
        (Goal.SERVER_RECOVERED, CODE),
    }
