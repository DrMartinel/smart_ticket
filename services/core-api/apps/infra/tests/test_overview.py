"""The overview set read by a person or their agent over a window they choose: each part fails
alone, a window the query checks refuse is refused, and a customer sees only their own projects
(ADR-0056)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from cloud_sim.faults import FaultKind

from apps.accounts.models import User
from apps.infra.domain.cues import OVERVIEW, CueTemplate
from apps.infra.domain.vocabulary import CueStatus
from apps.infra.models import InfraQuery
from apps.infra.tests.conftest import FakeElasticsearch, FakePrometheus, series
from apps.infra.tests.test_queries import refusal, with_caps

pytestmark = pytest.mark.django_db

START, END = "2026-11-26T08:00:00Z", "2026-11-26T10:00:00Z"
MINE = "/api/requester/infra/overview"
STAFF = "/api/infra/overview"


def read(api_as: Any, user: User, path: str = MINE, **window: str) -> Any:
    body = {"start": START, "end": END, **window}
    return api_as(user).post(path, data=body, content_type="application/json")


def parts(reply: Any) -> dict[str, dict[str, Any]]:
    assert reply.status_code == 200, reply.content
    return {p["template"]: p for p in reply.json()["parts"]}


# ── failure paths ──


def test_a_down_backend_fails_only_its_own_part(api_as, lan, backends, es: FakeElasticsearch):
    es.raises = httpx.ConnectError("Elasticsearch is down")

    found = parts(read(api_as, lan))

    assert found[CueTemplate.OVERVIEW_ERROR_LOGS]["status"] == CueStatus.UNAVAILABLE
    others = [t for t in OVERVIEW if t is not CueTemplate.OVERVIEW_ERROR_LOGS]
    assert all(found[t]["status"] != CueStatus.UNAVAILABLE for t in others)


@pytest.mark.parametrize(
    ("window", "reason"),
    [
        ({"start": "2099-01-01T00:00:00Z", "end": "2099-01-01T01:00:00Z"}, "window"),
        ({"end": "2099-01-01T00:00:00Z"}, "window"),
        ({"start": "2026-11-26T08:00:00", "end": "2026-11-26T10:00:00"}, "window"),
        ({"start": "2026-11-01T00:00:00Z"}, "range"),
        ({"start": END, "end": START}, "range"),
    ],
)
def test_a_window_the_query_checks_refuse_is_refused_before_any_read(
    api_as, lan, backends, prom: FakePrometheus, window, reason
):
    reply = read(api_as, lan, **window)

    assert refusal(reply) == (422, "infra_query_refused", reason)
    assert prom.queries == []
    assert InfraQuery.objects.get().refusal_reason == reason


def test_an_answer_cut_to_the_result_cap_is_never_ok(
    api_as, lan, settings, backends, prom: FakePrometheus
):
    with_caps(settings, max_result_bytes=200)
    prod = backends.id_of("projects", "saomai-prod")
    prom.series = [series(prod, 0.5, server_id=f"s{i}", server=f"web-{i}") for i in range(20)]

    found = parts(read(api_as, lan))

    assert found[CueTemplate.OVERVIEW_CPU]["status"] not in (CueStatus.OK, CueStatus.EMPTY)


def test_the_cloud_down_fails_only_the_servers_not_running_part(api_as, technician_user, backends):
    backends.cloud.add_fault(FaultKind.API_UNAVAILABLE, None, {})

    found = parts(read(api_as, technician_user, STAFF))

    assert found[CueTemplate.OVERVIEW_NOT_RUNNING]["status"] == CueStatus.UNAVAILABLE
    assert found[CueTemplate.OVERVIEW_ALERTS]["status"] == CueStatus.OK


# ── scope ──


def test_a_customer_overview_reads_only_their_own_projects(
    api_as, lan, backends, prom: FakePrometheus
):
    own = {backends.id_of("projects", "saomai-prod"), backends.id_of("projects", "saomai-staging")}

    parts(read(api_as, lan))

    assert prom.projects
    assert all(set(projects) <= own for projects in prom.projects)
    assert all(q.actor_id == lan.id for q in InfraQuery.objects.all())


def test_a_customer_overview_carries_no_staff_link(api_as, lan, backends):
    found = parts(read(api_as, lan))

    assert all("link" not in p for p in found.values())


# ── what it shows ──


def test_each_ranked_part_names_the_resources_to_read_next(
    api_as, lan, backends, prom: FakePrometheus
):
    prod = backends.id_of("projects", "saomai-prod")
    db01, vol = backends.id_of("servers", "db-01"), backends.id_of("volumes", "vol-db-01")
    prom.series = [
        series(prod, 0.12, server_id=db01, server="db-01", volume_id=vol, volume="vol-db-01")
    ]

    found = parts(read(api_as, lan))

    assert [p for p in found] == [t.value for t in OVERVIEW]
    latency = found[CueTemplate.OVERVIEW_READ_LATENCY]
    assert latency["summary"] == "Slowest reads: vol-db-01 120 ms"
    assert latency["evidence"]["volumes"][0]["resource_id"] == vol
    cpu = found[CueTemplate.OVERVIEW_CPU]["evidence"]["servers"][0]
    assert (cpu["kind"], cpu["resource_id"]) == ("server", db01)
    assert all(p["query_id"] for p in found.values())


def test_each_ranked_part_reads_one_value_a_resource_over_the_whole_window(
    api_as, lan, backends, prom: FakePrometheus
):
    parts(read(api_as, lan))

    seconds = 2 * 3600
    ranked = [(q, s) for q, s in zip(prom.queries, prom.steps, strict=True) if "iops" not in q]
    assert len(ranked) == 5
    assert all(step == seconds and query.endswith(f"[{seconds}s])") for query, step in ranked)


def test_a_resource_with_several_series_is_listed_once_at_its_highest(
    api_as, lan, backends, prom: FakePrometheus
):
    prod = backends.id_of("projects", "saomai-prod")
    vol = backends.id_of("volumes", "vol-db-01")
    prom.series = [
        series(prod, 0.005, volume_id=vol, volume="vol-db-01", server="db-01"),
        series(prod, 0.120, volume_id=vol, volume="vol-db-01", server="db-01"),
    ]

    latency = parts(read(api_as, lan))[CueTemplate.OVERVIEW_READ_LATENCY]

    assert latency["summary"] == "Slowest reads: vol-db-01 120 ms"
    assert len(latency["evidence"]["volumes"]) == 1
