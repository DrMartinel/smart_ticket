"""Filing a ticket from the cloud console's Help Box, and the cues read when it is filed
(ADR-0066)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from cloud_sim.cloud import new_request_id
from cloud_sim.console import CLOUD_INIT_PASSWORD
from cloud_sim.faults import FaultKind
from django.conf import settings
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User
from apps.infra import tasks
from apps.infra.domain.cues import CueTemplate
from apps.infra.domain.untrusted import WITHHELD
from apps.infra.domain.vocabulary import (
    CueRunOutcome,
    CueStatus,
    InfraError,
    InfraRefusal,
    ResourceSource,
)
from apps.infra.models import CueRun, HelpRequest, TicketCue
from apps.infra.services import help_box as help_box_module
from apps.infra.services.inventory import Inventory
from apps.infra.tests.conftest import CloudSim
from apps.lifecycle.domain.vocabulary import PipelineStatus
from apps.lifecycle.services.engine import lifecycle
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.tickets.models import Ticket, TicketSource

pytestmark = pytest.mark.django_db

HELP = "/api/requester/infra/help"


@pytest.fixture
def filing(monkeypatch: pytest.MonkeyPatch, ner: Any) -> list[str]:
    """Runs a filing's report-time cues at once; the pipeline never runs."""
    report_runs: list[str] = []

    class Pipeline:
        def delay(self, ticket_id: str) -> None:
            pass

    def report(ticket_id: str) -> None:
        report_runs.append(ticket_id)
        tasks.report_cues.apply(args=(ticket_id,)).get()

    monkeypatch.setattr("apps.tickets.tasks.process_ticket", Pipeline())
    monkeypatch.setattr(tasks.report_cues, "delay", report)
    return report_runs


def body(resource_id: str, **fields: Any) -> dict[str, Any]:
    return {
        "request_id": str(fields.pop("request_id", uuid.uuid4())),
        "kind": fields.pop("kind", "server"),
        "resource_id": resource_id,
        "problem": fields.pop("problem", "unreachable"),
        **fields,
    }


def file(api_as: Any, person: User, payload: dict[str, Any]) -> Any:
    """Files `payload` as `person` and runs what its commit queues."""
    with TestCase.captureOnCommitCallbacks(execute=True):
        return api_as(person).post(HELP, payload, "application/json")


def report_run(ticket_public_id: str) -> CueRun:
    return CueRun.objects.get(ticket__public_id=ticket_public_id, at_report=True)


def cue(run: CueRun, template: CueTemplate) -> TicketCue:
    return run.cues.get(template=template.value)


# ── refusals ──


def test_a_resource_outside_the_persons_projects_is_refused_and_files_nothing(
    api_as, lan, backends, filing
):
    web03 = backends.id_of("servers", "web-03")

    reply = file(api_as, lan, body(web03))

    assert reply.status_code == 404
    assert reply.json()["code"] == InfraRefusal.NOT_FOUND
    assert not HelpRequest.objects.exists()
    assert not Ticket.objects.filter(reporter=lan).exists()


def test_filing_past_the_hourly_cap_is_refused(api_as, lan, backends, filing, monkeypatch):
    th = settings.THRESHOLDS
    capped = th.model_copy(update={"help_box": th.help_box.model_copy(update={"max_per_hour": 1})})
    monkeypatch.setattr(settings, "THRESHOLDS", capped)
    db01 = backends.id_of("servers", "db-01")

    assert file(api_as, lan, body(db01)).status_code == 200
    reply = file(api_as, lan, body(db01))

    assert reply.status_code == 429
    assert reply.json()["code"] == InfraRefusal.HELP_BOX_LIMIT
    assert Ticket.objects.filter(reporter=lan).count() == 1


def test_a_resent_filing_opens_one_ticket(api_as, lan, backends, filing):
    payload = body(backends.id_of("servers", "db-01"))

    first = file(api_as, lan, payload)
    second = file(api_as, lan, payload)

    assert first.status_code == second.status_code == 200
    assert first.json()["ticket"] == second.json()["ticket"]
    assert Ticket.objects.filter(reporter=lan).count() == 1
    assert len(filing) == 1


def test_a_resent_filing_whose_first_is_still_opening_is_refused(api_as, lan, backends, filing):
    payload = body(backends.id_of("servers", "db-01"))
    HelpRequest.objects.create(
        person=lan,
        request_id=payload["request_id"],
        problem="unreachable",
        kind="server",
        resource_id=payload["resource_id"],
    )

    reply = file(api_as, lan, payload)

    assert reply.status_code == 409
    assert reply.json()["code"] == InfraRefusal.HELP_BOX_IN_PROGRESS


def test_a_filing_whose_ticket_fails_to_open_leaves_nothing_and_can_be_resent(
    api_as, lan, backends, filing, monkeypatch
):
    payload = body(backends.id_of("servers", "db-01"))

    def broken(**kwargs: Any) -> Ticket:
        raise RuntimeError("the database went away")

    with monkeypatch.context() as m:
        m.setattr(help_box_module.ticket_intake, "submit", broken)
        with pytest.raises(RuntimeError):
            file(api_as, lan, payload)
    assert not HelpRequest.objects.exists()

    assert file(api_as, lan, payload).status_code == 200


def test_a_resource_the_cloud_cant_confirm_is_filed_unconfirmed(
    api_as, lan, backends, filing, monkeypatch
):
    def unavailable(caller: Any) -> Inventory:
        raise InfraError(InfraRefusal.SCOPE_UNAVAILABLE, "Keystone did not answer")

    monkeypatch.setattr(Inventory, "for_own", unavailable)

    reply = file(api_as, lan, body(backends.id_of("servers", "db-01")))

    assert reply.status_code == 200
    assert reply.json()["verified"] is False
    ticket = Ticket.objects.get(public_id=reply.json()["ticket"])
    assert "not confirmed in the reporter's projects" in ticket.body_masked


# ── the ticket ──


def test_the_ticket_text_is_written_from_the_choice_and_the_note_is_masked(
    api_as, lan, backends, filing
):
    request_id = new_request_id()
    failed = {
        "request_id": request_id,
        "status": 409,
        "action": "reboot",
        "at": "2026-12-04T09:00:00+00:00",
    }
    payload = body(
        backends.id_of("servers", "db-01"),
        note="Call me at lan.nt@saomai.vn",
        failed=failed,
    )

    reply = file(api_as, lan, payload)

    ticket = Ticket.objects.get(public_id=reply.json()["ticket"])
    assert ticket.source == TicketSource.HELP_BOX.value
    assert ticket.subject_masked == "Server db-01 can't be reached"
    assert "reboot answered 409" in ticket.body_masked
    assert request_id in ticket.body_masked
    assert "lan.nt@saomai.vn" not in ticket.body_masked
    assert reply.json()["verified"] is True


def test_a_malformed_failed_request_is_refused_before_anything_runs(api_as, lan, backends, filing):
    payload = body(
        backends.id_of("servers", "db-01"),
        failed={"request_id": "x; DROP", "status": 409, "action": "reboot", "at": "2026-12-04"},
    )

    assert file(api_as, lan, payload).status_code == 422
    assert not HelpRequest.objects.exists()


# ── the report-time cues ──


def test_flag_off_runs_no_report_cues(api_as, lan, backends, filing):
    flags_off(FlagBranch.TICKET_CUES)

    reply = file(api_as, lan, body(backends.id_of("servers", "db-01")))

    assert reply.status_code == 200
    assert filing == []
    assert not CueRun.objects.exists()


def test_the_report_run_links_the_filed_resource_and_reads_its_context(
    api_as, lan, backends, filing
):
    reply = file(api_as, lan, body(backends.id_of("servers", "db-01")))

    run = report_run(reply.json()["ticket"])
    assert run.outcome == CueRunOutcome.DONE
    assert list(run.resources.values_list("name", "source")) == [
        ("db-01", ResourceSource.HELP_BOX.value)
    ]
    templates = set(run.cues.values_list("template", flat=True))
    assert {
        CueTemplate.SERVER_STATE,
        CueTemplate.SERVER_PLACEMENT,
        CueTemplate.SERVER_FAULT,
        CueTemplate.SERVER_CONSOLE,
        CueTemplate.CONTEXT_ACCOUNT,
        CueTemplate.CONTEXT_HEALTH,
        CueTemplate.CONTEXT_CHANGES,
        CueTemplate.CONTEXT_FAILED_REQUEST,
        CueTemplate.CONTEXT_HISTORY,
    } <= templates
    assert cue(run, CueTemplate.SERVER_PLACEMENT).summary == (
        "db-01 runs on compute-01 (up) in az-1"
    )


def test_a_console_password_is_withheld(api_as, lan, backends, filing):
    reply = file(api_as, lan, body(backends.id_of("servers", "db-01")))

    console = cue(report_run(reply.json()["ticket"]), CueTemplate.SERVER_CONSOLE)
    assert console.status == CueStatus.OK
    assert WITHHELD in console.evidence["lines"]
    assert CLOUD_INIT_PASSWORD.split(": ")[1] not in str(console.evidence)


def test_a_down_host_shows_in_placement_and_health(api_as, lan, backends, filing):
    backends.cloud.add_fault(FaultKind.HOST_DOWN, "compute-01", {})

    reply = file(api_as, lan, body(backends.id_of("servers", "db-01"), problem="wont_start"))

    run = report_run(reply.json()["ticket"])
    assert "compute-01 (down)" in cue(run, CueTemplate.SERVER_PLACEMENT).summary
    health = cue(run, CueTemplate.CONTEXT_HEALTH)
    assert health.evidence["zone"] == "az-1"
    assert {"binary": "nova-compute", "host": "compute-01", "zone": "az-1"} in health.evidence[
        "down"
    ]


def test_a_suspended_account_shows(api_as, lan, backends, filing):
    domain = next(d.id for d in backends.cloud.domains.values() if d.name == "Sao Mai Logistics")
    backends.cloud.add_fault(FaultKind.ACCOUNT_SUSPENDED, domain, {})

    reply = file(api_as, lan, body(backends.id_of("servers", "db-01")))

    account = cue(report_run(reply.json()["ticket"]), CueTemplate.CONTEXT_ACCOUNT)
    assert account.evidence["enabled"] is False
    assert "suspended" in account.summary


def at_now(sim: CloudSim, minutes_ago: int) -> None:
    sim.clock.now = timezone.now() - timedelta(minutes=minutes_ago)


def test_recent_changes_and_the_failed_request_are_read_from_the_audit_log(
    api_as, lan, backends, filing
):
    db01 = backends.id_of("servers", "db-01")
    at_now(backends, 300)
    backends.cloud.record_change(db01, "resize", "m1.large to m1.small", "lan.nt", new_request_id())
    at_now(backends, 10)
    request_id = new_request_id()
    backends.cloud.record_change(db01, "reboot", "", "lan.nt", request_id)
    failed = {
        "request_id": request_id,
        "status": 409,
        "action": "reboot",
        "at": "2026-12-04T09:00Z",
    }

    reply = file(api_as, lan, body(db01, failed=failed))

    run = report_run(reply.json()["ticket"])
    changes = cue(run, CueTemplate.CONTEXT_CHANGES)
    assert [c["action"] for c in changes.evidence["changes"]] == ["reboot"]
    assert cue(run, CueTemplate.CONTEXT_FAILED_REQUEST).evidence["change"]["request_id"] == (
        request_id
    )


def test_a_failed_request_in_another_company_is_not_shown(api_as, lan, backends, filing):
    web03 = backends.id_of("servers", "web-03")
    request_id = new_request_id()
    backends.cloud.record_change(web03, "reboot", "", None, request_id)
    failed = {
        "request_id": request_id,
        "status": 409,
        "action": "reboot",
        "at": "2026-12-04T09:00Z",
    }

    reply = file(api_as, lan, body(backends.id_of("servers", "db-01"), failed=failed))

    found = cue(report_run(reply.json()["ticket"]), CueTemplate.CONTEXT_FAILED_REQUEST)
    assert found.status == CueStatus.EMPTY
    assert "web-03" not in str(found.evidence) + found.summary


def test_history_lists_an_earlier_ticket_about_the_same_resource(api_as, lan, backends, filing):
    db01 = backends.id_of("servers", "db-01")
    first = file(api_as, lan, body(db01)).json()["ticket"]

    second = file(api_as, lan, body(db01, problem="slow")).json()["ticket"]

    history = cue(report_run(second), CueTemplate.CONTEXT_HISTORY)
    assert history.evidence["tickets"] == [first]


def test_a_report_run_whose_scope_keystone_cant_read_is_scope_unavailable(
    api_as, lan, backends, filing
):
    db01 = backends.id_of("servers", "db-01")
    backends.refuse_changes()
    backends.cloud.add_fault(FaultKind.API_UNAVAILABLE, None, {})

    reply = file(api_as, lan, body(db01))

    assert reply.status_code == 200
    assert reply.json()["verified"] is False
    assert report_run(reply.json()["ticket"]).outcome == CueRunOutcome.SCOPE_UNAVAILABLE


def test_the_report_run_stays_shown_after_a_handoff_run_which_links_the_filed_resource_first(
    api_as, lan, backends, filing, queued
):
    reply = file(api_as, lan, body(backends.id_of("servers", "db-01")))
    ticket = Ticket.objects.get(public_id=reply.json()["ticket"])

    with TestCase.captureOnCommitCallbacks(execute=True):
        lifecycle.system_move(ticket, PipelineStatus.PENDING_REVIEW)

    shown = list(CueRun.objects.shown_for(ticket.id))
    assert [run.at_report for run in shown] == [True, False]
    handoff = shown[1]
    assert handoff.resources.order_by("seq")[0].name == "db-01"
