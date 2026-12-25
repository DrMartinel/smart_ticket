"""Filing a ticket from the cloud console's Help Box, and the cues read when it is filed
(ADR-0069)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from cloud_sim.cloud import Credential, new_request_id
from cloud_sim.console import CLOUD_INIT_PASSWORD
from cloud_sim.faults import FaultKind
from django.conf import settings
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User
from apps.infra import tasks
from apps.infra.clients.backends import BackendUnavailable, OpenStack
from apps.infra.domain.context import access_finding
from apps.infra.domain.cues import OVERVIEW, TEMPLATES, Clock, CueTemplate, templates_for
from apps.infra.domain.untrusted import WITHHELD
from apps.infra.domain.vocabulary import (
    CueRunOutcome,
    CueStatus,
    HelpProblem,
    InfraError,
    InfraRefusal,
    ResourceKind,
    ResourceSource,
)
from apps.infra.models import CueRun, HelpRequest, InfraBackend, TicketCue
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
        "filing_id": str(fields.pop("filing_id", uuid.uuid4())),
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
        filing_id=payload["filing_id"],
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
    payload = body(
        backends.id_of("servers", "db-01"),
        note="Call me at lan.nt@saomai.vn",
        request_id=request_id,
    )

    reply = file(api_as, lan, payload)

    ticket = Ticket.objects.get(public_id=reply.json()["ticket"])
    assert ticket.source == TicketSource.HELP_BOX.value
    assert ticket.subject_masked == "Server db-01 can't be reached"
    assert f"Cloud request: {request_id}" in ticket.body_masked
    assert "lan.nt@saomai.vn" not in ticket.body_masked
    assert reply.json()["verified"] is True


def test_a_malformed_request_id_is_refused_before_anything_runs(api_as, lan, backends, filing):
    payload = body(backends.id_of("servers", "db-01"), request_id="x; DROP")

    assert file(api_as, lan, payload).status_code == 422
    assert not HelpRequest.objects.exists()


def test_a_request_s_status_sent_by_the_client_is_refused(api_as, lan, backends, filing):
    payload = body(backends.id_of("servers", "db-01"), request_id=new_request_id(), status=403)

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
        CueTemplate.SERVER_POWER,
        CueTemplate.SERVER_CONSOLE,
        CueTemplate.CONTEXT_ACCOUNT,
        CueTemplate.CONTEXT_HEALTH,
        CueTemplate.CONTEXT_CHANGES,
        CueTemplate.CONTEXT_HISTORY,
    } <= templates
    assert CueTemplate.CONTEXT_REQUEST not in templates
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
    reply = file(api_as, lan, body(db01, request_id=request_id))

    run = report_run(reply.json()["ticket"])
    changes = cue(run, CueTemplate.CONTEXT_CHANGES)
    assert [c["action"] for c in changes.evidence["changes"]] == ["reboot"]
    assert cue(run, CueTemplate.CONTEXT_REQUEST).evidence["change"]["request_id"] == (request_id)


DAYS = 24 * 60


@pytest.mark.parametrize(
    ("changes", "last"),
    [
        ([("stop", 9 * DAYS)], "stop"),
        ([("start", 60), ("stop", 30)], "stop"),
        ([("stop", 30), ("resize", 10)], "stop"),
        ([("start", 10), ("stop", 30)], "start"),
        ([("stop", 30), ("hard_reboot", 10)], "hard_reboot"),
        ([("resize", 10)], None),
        ([("stop", 31 * DAYS)], None),
    ],
    ids=str,
)
def test_the_last_power_change_is_found_days_back(api_as, lan, backends, filing, changes, last):
    db01 = backends.id_of("servers", "db-01")
    for action, minutes_ago in sorted(changes, key=lambda c: -c[1]):
        at_now(backends, minutes_ago)
        backends.cloud.record_change(db01, action, "", "lan.nt", new_request_id())
    at_now(backends, 0)

    power = cue(
        report_run(file(api_as, lan, body(db01)).json()["ticket"]), CueTemplate.SERVER_POWER
    )

    assert power.status == (CueStatus.OK if last else CueStatus.EMPTY)
    assert power.evidence.get("action") == last


def test_a_log_too_long_to_show_a_power_change_is_not_read_as_none(
    api_as, lan, backends, filing, settings, monkeypatch
):
    monkeypatch.setattr(settings.THRESHOLDS.enrichment, "max_events", 2)
    db01 = backends.id_of("servers", "db-01")
    for action, minutes_ago in (("stop", 40), ("resize", 30), ("resize", 20)):
        at_now(backends, minutes_ago)
        backends.cloud.record_change(db01, action, "", "lan.nt", new_request_id())
    at_now(backends, 0)

    run = report_run(file(api_as, lan, body(db01)).json()["ticket"])

    assert cue(run, CueTemplate.SERVER_POWER).status == CueStatus.CUT


def test_a_stop_that_failed_is_no_power_change(api_as, lan, backends, filing):
    db01 = backends.id_of("servers", "db-01")
    at_now(backends, 30)
    backends.cloud.record_change(db01, "stop", "", "lan.nt", new_request_id(), status=409)
    at_now(backends, 0)

    run = report_run(file(api_as, lan, body(db01)).json()["ticket"])

    assert cue(run, CueTemplate.SERVER_POWER).status == CueStatus.EMPTY


def test_a_failed_request_in_another_company_is_not_shown(api_as, lan, backends, filing):
    web03 = backends.id_of("servers", "web-03")
    request_id = new_request_id()
    backends.cloud.record_change(web03, "reboot", "", None, request_id)
    reply = file(api_as, lan, body(backends.id_of("servers", "db-01"), request_id=request_id))

    found = cue(report_run(reply.json()["ticket"]), CueTemplate.CONTEXT_REQUEST)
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


# ── the cues the problem adds ──


BASE = {
    "server": (
        *TEMPLATES[ResourceKind.SERVER],
        CueTemplate.SERVER_PLACEMENT,
        CueTemplate.SERVER_FAULT,
        CueTemplate.SERVER_POWER,
        CueTemplate.SERVER_CONSOLE,
    ),
    "volume": (*TEMPLATES[ResourceKind.VOLUME], CueTemplate.VOLUME_STATE),
    "network": (*TEMPLATES[ResourceKind.NETWORK], CueTemplate.NETWORK_PORTS),
}
ABOUT = (CueTemplate.CONTEXT_CHANGES, CueTemplate.CONTEXT_HISTORY)
WIDE = (CueTemplate.CONTEXT_ACCOUNT, CueTemplate.CONTEXT_HEALTH)


@pytest.mark.parametrize(
    ("kind", "problem", "request_id", "status", "expected"),
    [
        ("server", None, None, None, (*BASE["server"], *ABOUT, *WIDE)),
        ("server", "slow", None, None, (*BASE["server"], *ABOUT, *WIDE)),
        (
            "server",
            "unreachable",
            None,
            None,
            (*BASE["server"], CueTemplate.SERVER_FIREWALL, *ABOUT, *WIDE),
        ),
        ("network", "unreachable", None, None, (*BASE["network"], *ABOUT, *WIDE)),
        (
            "server",
            "access_denied",
            None,
            None,
            (
                *BASE["server"],
                *ABOUT,
                *WIDE,
                CueTemplate.CONTEXT_ACCESS,
                CueTemplate.CONTEXT_SECURITY,
            ),
        ),
        (
            "volume",
            "other",
            "req-x",
            403,
            (
                *BASE["volume"],
                *ABOUT,
                *WIDE,
                CueTemplate.CONTEXT_REQUEST,
                CueTemplate.CONTEXT_ACCESS,
            ),
        ),
        (
            "volume",
            "other",
            "req-x",
            None,
            (*BASE["volume"], *ABOUT, *WIDE, CueTemplate.CONTEXT_REQUEST),
        ),
        (
            "server",
            "wont_start",
            None,
            None,
            (*BASE["server"], *ABOUT, CueTemplate.CONTEXT_QUOTA, *WIDE),
        ),
        (
            "volume",
            "other",
            "req-x",
            413,
            (
                *BASE["volume"],
                *ABOUT,
                CueTemplate.CONTEXT_QUOTA,
                *WIDE,
                CueTemplate.CONTEXT_REQUEST,
            ),
        ),
        (None, "security", None, None, (*OVERVIEW, *WIDE, CueTemplate.CONTEXT_SECURITY)),
        (None, None, None, None, (*OVERVIEW, *WIDE)),
    ],
)
def test_templates_for_follows_the_resource_the_problem_and_the_cloud_s_status(
    kind, problem, request_id, status, expected
):
    chosen = templates_for(
        ResourceKind(kind) if kind else None,
        HelpProblem(problem) if problem else None,
        request_id,
        status,
    )

    assert chosen == expected


def lan_keys(sim: CloudSim, *expires_in_days: int) -> None:
    user = next(u for u in sim.cloud.users.values() if u.name == "lan.nt")
    now = timezone.now()
    user.credentials = [
        Credential(f"key-{i}", f"key-{i}", now + timedelta(days=days))
        for i, days in enumerate(expires_in_days)
    ]


def test_access_shows_roles_an_expired_key_and_the_reporter_s_refused_requests(
    api_as, lan, backends, filing
):
    app01 = backends.id_of("servers", "app-01")
    lan_keys(backends, -3, 30)
    at_now(backends, 10)
    backends.cloud.record_change(app01, "stop", "", "lan.nt", new_request_id(), status=403)
    backends.cloud.record_change(app01, "stop", "", None, new_request_id(), status=403)

    reply = file(api_as, lan, body(app01, problem="access_denied"))

    access = cue(report_run(reply.json()["ticket"]), CueTemplate.CONTEXT_ACCESS)
    assert access.status == CueStatus.OK
    assert {"project": "saomai-prod", "role": "member"} in access.evidence["roles"]
    assert [k["expired"] for k in access.evidence["keys"]] == [True, False]
    assert "1 of 2 API keys expired: key-0" in access.summary
    assert [(r["action"], r["status"]) for r in access.evidence["refused"]] == [("stop", 403)]


def test_a_request_the_cloud_refused_with_403_adds_access_whatever_the_problem(
    api_as, lan, backends, filing
):
    db01 = backends.id_of("servers", "db-01")
    request_id = new_request_id()
    at_now(backends, 5)
    backends.cloud.record_change(db01, "stop", "", "lan.nt", request_id, status=403)

    reply = file(api_as, lan, body(db01, problem="other", request_id=request_id))

    run = report_run(reply.json()["ticket"])
    assert run.cues.filter(template=CueTemplate.CONTEXT_ACCESS).exists()
    assert not run.cues.filter(template=CueTemplate.CONTEXT_QUOTA).exists()
    filed = HelpRequest.objects.get(ticket__public_id=reply.json()["ticket"])
    assert (filed.request_status, filed.request_action) == (403, "stop")


def test_a_request_the_audit_log_doesn_t_have_adds_no_cues_and_records_nothing(
    api_as, lan, backends, filing
):
    db01 = backends.id_of("servers", "db-01")

    reply = file(api_as, lan, body(db01, problem="other", request_id=new_request_id()))

    run = report_run(reply.json()["ticket"])
    assert run.outcome == CueRunOutcome.DONE
    assert cue(run, CueTemplate.CONTEXT_REQUEST).status == CueStatus.EMPTY
    assert not run.cues.filter(
        template__in=[CueTemplate.CONTEXT_ACCESS, CueTemplate.CONTEXT_QUOTA]
    ).exists()
    filed = HelpRequest.objects.get(ticket__public_id=reply.json()["ticket"])
    assert filed.request_status is None


def test_an_audit_log_that_fails_leaves_the_request_cue_unavailable_and_adds_no_cues(
    api_as, lan, backends, filing, monkeypatch
):
    get = OpenStack.get

    def audit_down(self: OpenStack, service: str, path: str, *args: Any) -> Any:
        if service == "audit":
            raise BackendUnavailable(InfraBackend.CLOUD, "audit")
        return get(self, service, path, *args)

    monkeypatch.setattr(OpenStack, "get", audit_down)

    reply = file(api_as, lan, body(backends.id_of("servers", "db-01"), request_id=new_request_id()))

    run = report_run(reply.json()["ticket"])
    assert run.outcome == CueRunOutcome.DONE
    assert cue(run, CueTemplate.CONTEXT_REQUEST).status == CueStatus.UNAVAILABLE
    assert not run.cues.filter(template=CueTemplate.CONTEXT_ACCESS).exists()


def test_quota_shows_the_limit_reached_and_the_zone_s_free_room(api_as, lan, backends, filing):
    reply = file(api_as, lan, body(backends.id_of("servers", "stg-app-01"), problem="quota"))

    quota = cue(report_run(reply.json()["ticket"]), CueTemplate.CONTEXT_QUOTA)
    assert quota.status == CueStatus.OK
    assert "At its limit: servers 1 of 1" in quota.summary
    assert "near it (at least 90%)" not in quota.summary
    at_limit = {q["name"] for q in quota.evidence["quotas"] if q["at_limit"]}
    assert at_limit == {"instances"}
    assert [z["zone"] for z in quota.evidence["headroom"]] == ["az-1"]


def test_quota_room_leaves_out_a_down_host(api_as, lan, backends, filing):
    stg = backends.id_of("servers", "stg-app-01")
    up = cue(
        report_run(file(api_as, lan, body(stg, problem="quota")).json()["ticket"]),
        CueTemplate.CONTEXT_QUOTA,
    ).evidence["headroom"][0]
    backends.cloud.add_fault(FaultKind.HOST_DOWN, "compute-01", {})

    down = cue(
        report_run(file(api_as, lan, body(stg, problem="quota")).json()["ticket"]),
        CueTemplate.CONTEXT_QUOTA,
    ).evidence["headroom"][0]

    assert (up["hosts_up"], down["hosts_up"]) == (3, 2)
    assert down["vcpus_free"] < up["vcpus_free"]


def test_a_quota_read_that_fails_leaves_a_failed_cue_and_the_run_finishes(
    api_as, lan, backends, filing, monkeypatch
):
    get = OpenStack.get

    def hypervisors_down(self: OpenStack, service: str, path: str, *args: Any) -> Any:
        if path == "/os-hypervisors/detail":
            raise BackendUnavailable(InfraBackend.CLOUD, "hypervisors")
        return get(self, service, path, *args)

    monkeypatch.setattr(OpenStack, "get", hypervisors_down)

    reply = file(api_as, lan, body(backends.id_of("servers", "stg-app-01"), problem="quota"))

    run = report_run(reply.json()["ticket"])
    assert run.outcome == CueRunOutcome.DONE
    assert cue(run, CueTemplate.CONTEXT_QUOTA).status == CueStatus.UNAVAILABLE
    assert run.cues.filter(template=CueTemplate.CONTEXT_HISTORY).exists()


def test_security_names_a_burst_from_one_address_and_only_the_reporter_s_projects(
    api_as, lan, backends, filing
):
    app01 = backends.id_of("servers", "app-01")
    web03 = backends.id_of("servers", "web-03")
    burst = settings.THRESHOLDS.enrichment.failure_burst
    at_now(backends, 10)
    for _ in range(burst):
        backends.cloud.record_change(
            app01, "stop", "", "lan.nt", new_request_id(), status=403, source_ip="203.0.113.9"
        )
    backends.cloud.record_change(
        app01, "stop", "", "lan.nt", new_request_id(), status=401, source_ip="198.51.100.7"
    )
    backends.cloud.record_change(
        web03, "stop", "", "minh.hbr", new_request_id(), status=403, source_ip="192.0.2.1"
    )

    reply = file(api_as, lan, body(app01, problem="security"))

    security = cue(report_run(reply.json()["ticket"]), CueTemplate.CONTEXT_SECURITY)
    rows = {r["address"]: r for r in security.evidence["addresses"]}
    assert set(rows) == {"203.0.113.9", "198.51.100.7"}
    assert rows["203.0.113.9"]["refused"] == burst and rows["203.0.113.9"]["burst"] is True
    assert rows["198.51.100.7"]["burst"] is False
    assert "203.0.113.9 by lan.nt (a burst)" in security.summary
    assert "192.0.2.1" not in str(security.evidence) + security.summary


def test_no_refused_requests_reads_as_empty(api_as, lan, backends, filing):
    reply = file(api_as, lan, body(backends.id_of("servers", "app-01"), problem="security"))

    security = cue(report_run(reply.json()["ticket"]), CueTemplate.CONTEXT_SECURITY)
    assert security.status == CueStatus.EMPTY


def test_an_unreachable_server_shows_what_its_security_groups_let_in(api_as, lan, backends, filing):
    reply = file(api_as, lan, body(backends.id_of("servers", "db-01"), problem="unreachable"))

    firewall = cue(report_run(reply.json()["ticket"]), CueTemplate.SERVER_FIREWALL)
    assert firewall.summary == (
        "db-01's 1 security group lets in tcp port 5432 from 10.10.0.0/24 (db)"
    )


def test_a_network_shows_its_ports(api_as, lan, backends, filing):
    net = backends.id_of("networks", "saomai-prod-net")

    reply = file(api_as, lan, body(net, kind="network", problem="unreachable"))

    ports = cue(report_run(reply.json()["ticket"]), CueTemplate.NETWORK_PORTS)
    assert ports.status == CueStatus.OK
    assert ports.evidence["counts"] == {"ACTIVE": 3}


def test_a_person_with_no_cloud_user_has_no_access_cue_to_show():
    found = access_finding(None, [], timezone.now(), 120, Clock(timezone.get_current_timezone()))

    assert found.status == CueStatus.EMPTY
