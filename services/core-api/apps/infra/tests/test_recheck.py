"""Re-checking a ticket's cues and what each cue says is wrong (ADR-0075)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.test import TestCase

from apps.infra.domain.cues import CueTemplate
from apps.infra.domain.verdicts import compare, concern
from apps.infra.domain.vocabulary import (
    Concern,
    CueChange,
    CueRunOutcome,
    InfraError,
    InfraRefusal,
)
from apps.infra.models import CueRun
from apps.infra.services import cues as cues_service
from apps.infra.tests.test_cues import hand_off, opened, run_of

pytestmark = pytest.mark.django_db

URL = "/api/tickets/{}/cues/recheck"


def recheck(api_as, user, ticket):
    with TestCase.captureOnCommitCallbacks(execute=True):
        return api_as(user).post(URL.format(ticket.public_id), content_type="application/json")


def served(template: str, read: str, **evidence):
    return (template, read, evidence)


def test_every_cue_template_has_a_concern_rule_or_none():
    for template in CueTemplate:
        assert concern(template.value, "ok", {}) in (None, Concern.WARN, Concern.DANGER)


def test_an_unreadable_cue_after_a_recheck_is_unknown_not_cleared():
    before = served("server.state", "ok", status="SHUTOFF")

    after = served("server.state", "unavailable")

    assert compare(before, after) is CueChange.UNKNOWN


def test_a_concern_that_goes_away_is_cleared():
    before = served("server.state", "ok", status="SHUTOFF")
    after = served("server.state", "ok", status="ACTIVE")

    assert compare(before, after) is CueChange.CLEARED


def test_a_new_concern_is_new():
    before = served("server.state", "ok", status="ACTIVE")
    after = served("server.state", "ok", status="ERROR")

    assert compare(before, after) is CueChange.NEW


def test_a_concern_that_stays_is_still_and_a_worse_one_is_worse():
    warned = served("overview.alerts", "ok", alerts=[{"severity": "warning"}])
    critical = served("overview.alerts", "ok", alerts=[{"severity": "critical"}])

    assert compare(warned, warned) is CueChange.STILL
    assert compare(warned, critical) is CueChange.WORSE


def test_cues_with_no_concern_either_time_have_no_change():
    ok = served("server.state", "ok", status="ACTIVE")

    assert compare(ok, ok) is None


def test_a_requester_cannot_recheck(lan, backends, queued, api_as):
    ticket = hand_off(opened(lan, "db-01 chậm"))

    assert recheck(api_as, lan, ticket).status_code == 403
    assert CueRun.objects.filter(rechecks__isnull=False).count() == 0


def test_a_ticket_with_no_cues_has_nothing_to_recheck(lan, technician_user, backends, api_as):
    ticket = opened(lan, "db-01 chậm")

    reply = recheck(api_as, technician_user, ticket)

    assert reply.status_code == 422
    assert reply.json()["code"] == InfraRefusal.NOTHING_TO_RECHECK


def test_a_second_recheck_inside_the_cooldown_is_refused(
    lan, technician_user, backends, queued, api_as
):
    ticket = hand_off(opened(lan, "db-01 chậm"))
    assert recheck(api_as, technician_user, ticket).status_code == 202

    again = recheck(api_as, technician_user, ticket)

    assert again.status_code == 409
    assert again.json()["code"] == InfraRefusal.RECHECK_TOO_SOON


def test_a_recheck_reads_the_source_runs_templates_not_the_categorys_baseline(
    lan, technician_user, backends, queued, api_as
):
    ticket = hand_off(opened(lan, "db-01 chậm"))
    source = run_of(ticket)

    reply = recheck(api_as, technician_user, ticket)

    run = CueRun.objects.get(pk=reply.json()["id"])
    assert run.rechecks_id == source.id and run.started_by_id == technician_user.id
    assert run.outcome == CueRunOutcome.DONE
    assert list(run.cues.order_by("seq").values_list("template", flat=True)) == list(
        source.cues.order_by("seq").values_list("template", flat=True)
    )


def test_a_cleared_concern_is_recorded_against_the_cue_it_repeats(
    lan, technician_user, backends, queued, api_as
):
    ticket = hand_off(opened(lan, "db-01 chậm"))
    source = run_of(ticket)
    stored = source.cues.get(template="server.state")
    stored.evidence = {**stored.evidence, "status": "SHUTOFF"}
    stored.save()

    run = CueRun.objects.get(pk=recheck(api_as, technician_user, ticket).json()["id"])

    cue = run.cues.get(template="server.state")
    assert (cue.change, cue.before) == (CueChange.CLEARED, stored.summary)


def test_a_cue_that_cannot_be_read_again_is_unknown(
    lan, technician_user, backends, queued, api_as, monkeypatch
):
    ticket = hand_off(opened(lan, "db-01 chậm"))
    stored = run_of(ticket).cues.get(template="server.state")
    stored.evidence = {**stored.evidence, "status": "SHUTOFF"}
    stored.save()

    def unreadable(*args, **kwargs):
        raise InfraError(InfraRefusal.BACKEND_UNAVAILABLE, "the cloud did not answer")

    monkeypatch.setattr(cues_service, "state_finding", unreadable)

    run = CueRun.objects.get(pk=recheck(api_as, technician_user, ticket).json()["id"])

    assert run.cues.get(template="server.state").change == CueChange.UNKNOWN


def test_the_recheck_run_is_shown_after_its_source(lan, technician_user, backends, queued, api_as):
    ticket = hand_off(opened(lan, "db-01 chậm"))
    source = run_of(ticket)
    recheck(api_as, technician_user, ticket)

    shown = api_as(technician_user).get(f"/api/tickets/{ticket.public_id}/cues").json()["runs"]

    assert [r["rechecks"] for r in shown][-1] == str(source.id)
    assert all("concern" in c for r in shown for res in r["resources"] for c in res["cues"])


def test_a_recheck_reads_only_the_recent_window_not_the_whole_incident(
    lan, technician_user, backends, queued, api_as, settings
):
    ticket = hand_off(opened(lan, "db-01 chậm"))

    run = CueRun.objects.get(pk=recheck(api_as, technician_user, ticket).json()["id"])

    source = run_of(ticket)
    assert run.window_start and run.window_end and source.window_start
    minutes = settings.THRESHOLDS.cues.recheck_window_minutes
    assert run.window_end - run.window_start == timedelta(minutes=minutes)
    assert source.window_start < run.window_start


def test_a_plan_recheck_reads_again_over_the_reporter_s_projects_with_no_person(
    lan, backends, queued, monkeypatch
):
    from apps.infra import tasks as infra_tasks

    monkeypatch.setattr(
        infra_tasks.plan_recheck_cues,
        "delay",
        lambda r: infra_tasks.plan_recheck_cues.apply(args=(r,)),
    )
    ticket = hand_off(opened(lan, "db-01 chậm"))
    source = run_of(ticket)

    with TestCase.captureOnCommitCallbacks(execute=True):
        run = cues_service.cues.plan_recheck(ticket, source)

    run.refresh_from_db()
    assert run.started_by_id is None and run.rechecks_id == source.id
    assert run.outcome == CueRunOutcome.DONE
    assert run.cues.count() == source.cues.count()


def test_a_person_s_recheck_ignores_a_plan_s_run(lan, technician_user, backends, queued):
    ticket = hand_off(opened(lan, "db-01 chậm"))
    run = CueRun.objects.create(ticket=ticket, rechecks=run_of(ticket))

    cues_service.cues.collect_recheck(run.id)

    run.refresh_from_db()
    assert run.outcome == CueRunOutcome.RUNNING
