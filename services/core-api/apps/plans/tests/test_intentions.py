"""What a ticket's handoff cues start: guards, shadow and live intentions, the single send, and
the goal check (F23)."""

from __future__ import annotations

import pytest

from apps.audit.models import AuditLog
from apps.infra.domain.changes import AUTOMATIC_FIX
from apps.infra.domain.vocabulary import InfraError, InfraOutcomeUnknown, InfraRefusal
from apps.infra.models import CueRun
from apps.plans.domain.vocabulary import IntentionMode, IntentionState, PlanState
from apps.plans.models import PlanIntention
from apps.plans.services.intentions import intentions
from apps.plans.tests.conftest import handed_off, handoff_run, recheck_run
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.tickets.domain.router import ReasonCode
from apps.tickets.models import Incident, TicketComment

pytestmark = pytest.mark.django_db


def consider(run: CueRun) -> None:
    intentions.consider(run.id)


def test_a_shadow_plan_sends_nothing(employee_user, make_plan, cloud):
    make_plan(PlanState.SHADOW)
    run = handoff_run(handed_off(employee_user))

    consider(run)

    assert cloud.started == []
    intention = PlanIntention.objects.get()
    assert intention.mode == IntentionMode.SHADOW and intention.state == IntentionState.SHADOW


def test_a_draft_plan_is_never_selected(employee_user, make_plan, cloud):
    make_plan(PlanState.DRAFT)

    consider(handoff_run(handed_off(employee_user)))

    assert cloud.started == [] and not PlanIntention.objects.exists()


def test_the_flag_off_starts_nothing(employee_user, make_plan, cloud):
    make_plan()
    flags_off(FlagBranch.RUNBOOK_AUTO)

    consider(handoff_run(handed_off(employee_user)))

    assert cloud.started == [] and not PlanIntention.objects.exists()


def test_the_flag_off_still_watches_shadow_plans(employee_user, make_plan, cloud):
    make_plan(PlanState.SHADOW)
    flags_off(FlagBranch.RUNBOOK_AUTO)

    consider(handoff_run(handed_off(employee_user)))

    assert cloud.started == []
    assert PlanIntention.objects.get().mode == IntentionMode.SHADOW


def test_a_mass_incident_ticket_gets_no_intention(employee_user, make_plan, cloud):
    make_plan()
    ticket = handed_off(employee_user)
    ticket.incident = Incident.objects.create(
        public_id="INC-1", title="outage", severity="major", detected_by="human"
    )
    ticket.save(update_fields=["incident"])

    consider(handoff_run(ticket))

    assert cloud.started == [] and not PlanIntention.objects.exists()


def test_a_ticket_still_in_triage_gets_no_intention(employee_user, make_plan, cloud):
    from apps.infra.tests.test_cues import opened

    make_plan()
    ticket = opened(employee_user, "srv-1 down")

    consider(handoff_run(ticket))

    assert cloud.started == []


def test_two_stopped_servers_start_neither(employee_user, make_plan, cloud):
    make_plan()

    consider(handoff_run(handed_off(employee_user), {"a": "SHUTOFF", "b": "SHUTOFF"}))

    assert cloud.started == []
    assert AuditLog.objects.filter(event="plan_skipped").exists()
    assert TicketComment.objects.filter(
        body_masked__contains=ReasonCode.PLAN_AMBIGUOUS.value
    ).exists()


def test_an_ambiguous_run_considered_twice_tells_people_once(employee_user, make_plan, cloud):
    make_plan()
    run = handoff_run(handed_off(employee_user), {"a": "SHUTOFF", "b": "SHUTOFF"})

    consider(run)
    consider(run)

    assert (
        TicketComment.objects.filter(body_masked__contains=ReasonCode.PLAN_AMBIGUOUS.value).count()
        == 1
    )


def test_a_faulted_server_is_not_started(employee_user, make_plan, cloud):
    make_plan()

    consider(handoff_run(handed_off(employee_user), fault=True))

    assert cloud.started == []


def test_an_unread_health_cue_starts_nothing(employee_user, make_plan, cloud):
    make_plan()

    consider(handoff_run(handed_off(employee_user), health="unavailable"))

    assert cloud.started == []


def test_a_live_plan_starts_the_server_as_the_person_who_turned_it_live(
    employee_user, manager_user, make_plan, cloud
):
    make_plan()

    consider(handoff_run(handed_off(employee_user)))

    assert cloud.started == [("srv-1", manager_user.username, "start_stopped_server v2")]
    intention = PlanIntention.objects.get()
    assert intention.state == IntentionState.SENT and intention.sent_at is not None


def test_the_same_run_considered_twice_sends_once(employee_user, make_plan, cloud):
    make_plan()
    run = handoff_run(handed_off(employee_user))

    consider(run)
    consider(run)

    assert len(cloud.started) == 1


def test_a_server_started_recently_is_not_started_again(employee_user, make_plan, cloud):
    make_plan()
    consider(handoff_run(handed_off(employee_user)))

    consider(handoff_run(handed_off(employee_user, "srv-1 down again")))

    assert len(cloud.started) == 1


@pytest.mark.parametrize(
    ("answer", "state", "reason"),
    [
        (
            InfraOutcomeUnknown("lost", {}),
            IntentionState.OUTCOME_UNKNOWN,
            ReasonCode.RUNBOOK_OUTCOME_UNKNOWN,
        ),
        (
            InfraError(InfraRefusal.STATE_CHANGED, "state changed"),
            IntentionState.SEND_FAILED,
            ReasonCode.RUNBOOK_SEND_FAILED,
        ),
        (RuntimeError("boom"), IntentionState.SEND_FAILED, ReasonCode.RUNBOOK_SEND_FAILED),
    ],
)
def test_a_failed_send_reaches_the_ticket_s_people(
    employee_user, make_plan, cloud, answer, state, reason
):
    make_plan()
    cloud.answer = answer
    ticket = handed_off(employee_user)

    consider(handoff_run(ticket))

    intention = PlanIntention.objects.get()
    assert intention.state == state and intention.reason_code == reason
    assert TicketComment.objects.filter(ticket=ticket, body_masked__contains=reason.value).exists()


def sent(employee_user, make_plan, cloud) -> PlanIntention:
    make_plan()
    consider(handoff_run(handed_off(employee_user)))
    return PlanIntention.objects.get()


def test_a_cleared_recheck_reaches_the_goal(employee_user, make_plan, cloud):
    intention = sent(employee_user, make_plan, cloud)

    intentions.judge(intention, recheck_run(intention.cue_run, "ACTIVE", "cleared"))

    intention.refresh_from_db()
    assert intention.state == IntentionState.SUCCEEDED and intention.reason_code == ""


@pytest.mark.parametrize(
    ("status", "change"), [("SHUTOFF", "still"), (None, None), ("ERROR", "still")]
)
def test_anything_but_cleared_is_goal_not_reached(employee_user, make_plan, cloud, status, change):
    intention = sent(employee_user, make_plan, cloud)

    intentions.judge(intention, recheck_run(intention.cue_run, status, change))

    intention.refresh_from_db()
    assert intention.state == IntentionState.GOAL_NOT_REACHED
    assert intention.reason_code == ReasonCode.RUNBOOK_GOAL_NOT_REACHED


def test_an_unknown_recheck_is_not_success(employee_user, make_plan, cloud):
    intention = sent(employee_user, make_plan, cloud)

    intentions.judge(intention, recheck_run(intention.cue_run, "ACTIVE", "unknown"))

    intention.refresh_from_db()
    assert intention.state == IntentionState.GOAL_NOT_REACHED


def test_a_failed_recheck_run_is_goal_not_reached(employee_user, make_plan, cloud):
    intention = sent(employee_user, make_plan, cloud)
    run = recheck_run(intention.cue_run, "ACTIVE", "cleared")
    run.outcome = "failed"
    run.save(update_fields=["outcome"])

    intentions.judge(intention, run)

    intention.refresh_from_db()
    assert intention.state == IntentionState.GOAL_NOT_REACHED


def test_a_goal_check_that_never_finishes_is_handed_to_a_person(
    employee_user, make_plan, cloud, settings
):
    from datetime import timedelta

    from django.utils import timezone

    intention = sent(employee_user, make_plan, cloud)
    PlanIntention.objects.filter(pk=intention.pk).update(
        sent_at=timezone.now()
        - timedelta(minutes=settings.THRESHOLDS.plans.goal_check_timeout_minutes + 1)
    )

    assert intentions.sweep() == 1

    intention.refresh_from_db()
    assert intention.reason_code == ReasonCode.RUNBOOK_GOAL_NOT_REACHED


def test_the_goal_check_queues_one_system_recheck(employee_user, make_plan, cloud):
    intention = sent(employee_user, make_plan, cloud)

    intentions.check_goal(intention.id)
    intentions.check_goal(intention.id)

    intention.refresh_from_db()
    run = intention.recheck_run
    assert run is not None and run.started_by_id is None and run.rechecks_id == intention.cue_run_id
    assert CueRun.objects.filter(rechecks=intention.cue_run).count() == 1


def test_a_plan_never_resolves_the_ticket(employee_user, make_plan, cloud):
    intention = sent(employee_user, make_plan, cloud)

    intentions.judge(intention, recheck_run(intention.cue_run, "ACTIVE", "cleared"))

    intention.ticket.refresh_from_db()
    assert intention.ticket.resolved_at is None


def test_a_plan_whose_person_was_deactivated_sends_nothing(
    employee_user, manager_user, make_plan, cloud
):
    make_plan()
    manager_user.is_active = False
    manager_user.save(update_fields=["is_active"])

    consider(handoff_run(handed_off(employee_user)))

    assert cloud.started == []
    intention = PlanIntention.objects.get()
    assert intention.state == IntentionState.SEND_FAILED
    assert intention.reason_code == ReasonCode.RUNBOOK_SEND_FAILED


def test_a_plan_whose_person_cannot_change_the_cloud_sends_nothing(
    employee_user, security_user, make_plan, cloud
):
    plan = make_plan()
    plan.made_live_by = security_user
    plan.save(update_fields=["made_live_by"])

    consider(handoff_run(handed_off(employee_user)))

    assert cloud.started == []
    assert PlanIntention.objects.get().state == IntentionState.SEND_FAILED


def test_a_live_intention_stuck_pending_is_handed_to_a_person(employee_user, make_plan, settings):
    from datetime import timedelta

    from django.utils import timezone

    plan = make_plan()
    run = handoff_run(handed_off(employee_user))
    intention = PlanIntention.objects.create(
        ticket=run.ticket,
        plan=plan,
        cue_run=run,
        resource_id="srv-1",
        project_id="proj-1",
        mode=IntentionMode.LIVE.value,
        state=IntentionState.PENDING.value,
    )
    minutes = settings.THRESHOLDS.plans.goal_check_timeout_minutes + 1
    PlanIntention.objects.filter(pk=intention.pk).update(
        created_at=timezone.now() - timedelta(minutes=minutes)
    )

    assert intentions.sweep() == 1

    intention.refresh_from_db()
    assert intention.state == IntentionState.OUTCOME_UNKNOWN
    assert intention.reason_code == ReasonCode.RUNBOOK_OUTCOME_UNKNOWN


def test_a_judged_intention_is_not_judged_again_by_the_sweep(employee_user, make_plan, cloud):
    intention = sent(employee_user, make_plan, cloud)
    stale = PlanIntention.objects.get(pk=intention.pk)

    intentions.judge(intention, recheck_run(intention.cue_run, "ACTIVE", "cleared"))
    moved = intentions.fail(stale, IntentionState.GOAL_NOT_REACHED, "late")

    assert moved is False
    assert PlanIntention.objects.get(pk=intention.pk).state == IntentionState.SUCCEEDED


def test_a_failed_plan_on_an_unassigned_ticket_reaches_the_person_who_turned_it_live(
    employee_user, manager_user, make_plan, cloud
):
    from apps.notifications.models import Message

    make_plan()
    cloud.answer = InfraError(InfraRefusal.STATE_CHANGED, "state changed")
    ticket = handed_off(employee_user)
    assert ticket.assigned_to is None

    consider(handoff_run(ticket))

    assert Message.objects.filter(
        ticket=ticket, event="plan.needs_person", user=manager_user
    ).exists()


def test_a_plan_s_note_names_the_server_and_what_to_do_next(employee_user, make_plan, cloud):
    intention = sent(employee_user, make_plan, cloud)
    intention.cue_run.resources.update(name="web-front")
    intentions.judge(intention, recheck_run(intention.cue_run, "SHUTOFF", "still"))
    note = TicketComment.objects.filter(ticket=intention.ticket).latest("created_at").body_masked
    assert note.startswith(f"{AUTOMATIC_FIX}: web-front ")
    assert intention.resource_id not in note
    assert "Check its status" in note
