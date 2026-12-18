"""Fixtures: cloud-sim running in-process as the cloud, fakes for Alertmanager, Prometheus and
Elasticsearch, NER stubs, and the reporter, backends and task queue a ticket's cues run with."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, cast

import httpx
import pytest
from cloud_sim.cloud import Cloud
from cloud_sim.main import create_app
from cloud_sim.telemetry.export import Exporter
from cloud_sim.testing import SERVICE_PASSWORD, SERVICE_USER, FakeClock
from cloud_sim.testing import settings as sim_settings
from fastapi.testclient import TestClient
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from urllib.parse import parse_qs

from apps.accounts.models import User
from apps.infra import tasks
from apps.infra.clients.backends import Alertmanager, Elasticsearch, OpenStack, Prometheus
from apps.infra.services import changes, cues, customers, inventory, observability
from apps.notifications import tasks as notification_tasks
from apps.plans import tasks as plan_tasks

# The real client, captured before the root conftest's ai-engine stub replaces `httpx.Client`.
_Client = httpx.Client


def mock_http(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    """An HTTP client whose every request `handler` answers."""
    return _Client(transport=httpx.MockTransport(handler))


# lan.nt's Keycloak subject, which cloud-sim's Keystone user carries (OQ-F17-01).
LAN_SUBJECT = "0b6f8f2e-3c3a-4a51-9d1e-6a1f3c2b7e41"


@dataclass
class CloudSim:
    """The simulated cloud core-api talks to, and the calls it received."""

    cloud: Cloud
    client: TestClient
    clock: FakeClock
    calls: list[str] = field(default_factory=list)

    def id_of(self, table: str, name: str) -> str:
        rows: dict[str, Any] = getattr(self.cloud, table)
        return next(i for i, row in rows.items() if row.name == name)

    def changes(self) -> list[str]:
        """The calls that asked the cloud to change something."""
        return [c for c in self.calls if not c.startswith("GET ") and "/auth/tokens" not in c]

    def lose_answers(self) -> None:
        """Makes every later change reach the cloud and its answer never come back."""

        def lose(response: httpx.Response) -> None:
            request = response.request
            if request.method != "GET" and "/auth/tokens" not in request.url.path:
                raise httpx.ReadTimeout("the answer was lost", request=request)

        self.client.event_hooks["response"].append(lose)

    def refuse_changes(self) -> None:
        """Makes every later change fail to connect, so the cloud never receives it."""

        def refuse(request: httpx.Request) -> None:
            if request.method != "GET" and "/auth/tokens" not in request.url.path:
                raise httpx.ConnectError("connection refused", request=request)

        self.client.event_hooks["request"].insert(0, refuse)

    def settle(self) -> None:
        """Lets every change in progress finish."""
        self.clock.advance(seconds=3600)
        self.cloud.settle()


@pytest.fixture
def cloud_sim(settings: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[CloudSim]:
    clock = FakeClock()
    app = create_app(
        sim_settings(),
        clock=clock,
        exporter=lambda cloud: Exporter(
            cloud, spans=InMemorySpanExporter(), logs=InMemoryLogRecordExporter()
        ),
        tick=False,
    )
    settings.OPENSTACK_AUTH_URL = "http://cloud-sim/identity/v3"
    settings.OPENSTACK_SERVICE_DOMAIN = "Default"
    settings.OPENSTACK_SERVICE_USER = SERVICE_USER
    settings.OPENSTACK_SERVICE_PASSWORD = SERVICE_PASSWORD
    settings.OPENSTACK_FEDERATION_IDP = "smart-ticket"
    settings.OPENSTACK_FEDERATION_PROTOCOL = "openid"
    with TestClient(app, base_url="http://cloud-sim") as client:
        sim = CloudSim(app.state.cloud, client, clock)
        client.event_hooks["request"].append(lambda r: sim.calls.append(f"{r.method} {r.url.path}"))
        cloud = OpenStack(cast(httpx.Client, client))
        monkeypatch.setattr(inventory, "openstack", lambda: cloud)
        monkeypatch.setattr(observability, "openstack", lambda: cloud)
        monkeypatch.setattr(customers, "openstack", lambda: cloud)
        monkeypatch.setattr(changes, "openstack", lambda: cloud)
        monkeypatch.setattr(cues, "openstack", lambda: cloud)
        monkeypatch.setattr(cues, "cue_openstack", lambda: cloud)
        yield sim


@dataclass
class FakeCloud:
    """A Keystone that issues tokens expiring at `expires_at` for `services`, and scripted
    answers per path."""

    answers: dict[str, list[httpx.Response]]
    expires_at: str = "2999-01-01T00:00:00+00:00"
    services: tuple[str, ...] = ("compute",)
    sign_ins: int = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/identity/v3/auth/tokens":
            self.sign_ins += 1
            catalog = [
                {
                    "type": service,
                    "endpoints": [{"interface": "public", "url": f"http://cloud.test/{service}"}],
                }
                for service in self.services
            ]
            body = {"token": {"expires_at": self.expires_at, "catalog": catalog}}
            return httpx.Response(201, json=body, headers={"X-Subject-Token": f"t{self.sign_ins}"})
        return self.answers[request.url.path].pop(0)

    def http(self) -> httpx.Client:
        return mock_http(self.handle)


@dataclass
class FakeAlertmanager:
    """Alertmanager's v2 API answering `alerts` and `silences`, or failing with `error`."""

    alerts: list[dict[str, Any]] = field(default_factory=list)
    silences: list[dict[str, Any]] = field(default_factory=list)
    error: Exception | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.error is not None:
            raise self.error
        body = {"/api/v2/alerts": self.alerts, "/api/v2/silences": self.silences}
        return httpx.Response(200, json=body[request.url.path])


@pytest.fixture
def alertmanager(settings: Any, monkeypatch: pytest.MonkeyPatch) -> FakeAlertmanager:
    fake = FakeAlertmanager()
    settings.ALERTMANAGER_URL = "http://alertmanager"
    http = mock_http(fake.handle)
    monkeypatch.setattr(inventory, "alertmanager", lambda: Alertmanager(http))
    monkeypatch.setattr(cues, "alertmanager", lambda: Alertmanager(http))
    monkeypatch.setattr(cues, "cue_alertmanager", lambda: Alertmanager(http))
    return fake


@pytest.fixture
def ner(monkeypatch: pytest.MonkeyPatch) -> Callable[[Callable[[str], Any]], None]:
    """`ner(fn)` makes NER answer `fn(text)`: a list of PII spans, or raise."""

    def use(fn: Callable[[str], Any]) -> None:
        async def detect(text: str) -> Any:
            return fn(text)

        monkeypatch.setattr("apps.tickets.domain.masking.llm_ner", detect)

    use(lambda text: [])
    return use


def alert(name: str, project: str | None, summary: str, **labels: str) -> dict[str, Any]:
    """An Alertmanager v2 alert."""
    return {
        "labels": {
            "alertname": name,
            "severity": "critical",
            **({"project": project} if project else {}),
            **labels,
        },
        "annotations": {"summary": summary},
        "startsAt": "2026-11-26T09:00:00Z",
        "fingerprint": f"fp-{name}-{project}",
        "status": {"state": "active", "silencedBy": [], "inhibitedBy": []},
    }


@dataclass
class FakePrometheus:
    """prom-label-proxy answering range queries with `series`, or with what `answer` gives for
    the query, start, end and step, or `status` and `error`, and Prometheus itself answering
    `parse_query` with `tree` (a JSON text is sent as it is), or `parse_status` and
    `parse_error`, or raising `parse_raises`. Keeps the query, the step and the `project` values
    of every range query and the text of every parse; any other host or path answers 404."""

    series: list[dict[str, Any]] = field(default_factory=list)
    answer: Callable[[str, float, float, int], list[dict[str, Any]]] | None = None
    status: int = 200
    error: str = ""
    raises: Exception | None = None
    queries: list[str] = field(default_factory=list)
    steps: list[int] = field(default_factory=list)
    projects: list[list[str]] = field(default_factory=list)
    tree: dict[str, Any] | str | None = None
    parse_status: int = 200
    parse_error: str = ""
    parse_raises: Exception | None = None
    parsed: list[str] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.raises is not None:
            raise self.raises
        form = parse_qs(request.content.decode())
        where = (request.url.host, request.url.path)
        if where == ("prometheus", "/api/v1/parse_query"):
            return self.parse(form["query"][0])
        if where != ("prom-label-proxy", "/api/v1/query_range"):
            return httpx.Response(404)
        query, step = form["query"][0], int(form["step"][0])
        self.queries.append(query)
        self.steps.append(step)
        self.projects.append(request.url.params.get_list("project"))
        if self.status != 200:
            return httpx.Response(
                self.status, json={"status": "error", "errorType": "bad_data", "error": self.error}
            )
        result = (
            self.series
            if self.answer is None
            else self.answer(query, float(form["start"][0]), float(form["end"][0]), step)
        )
        body = {"status": "success", "data": {"resultType": "matrix", "result": result}}
        return httpx.Response(200, json=body)

    def parse(self, text: str) -> httpx.Response:
        if self.parse_raises is not None:
            raise self.parse_raises
        self.parsed.append(text)
        if self.parse_status != 200:
            return httpx.Response(
                self.parse_status,
                json={"status": "error", "errorType": "bad_data", "error": self.parse_error},
            )
        if isinstance(self.tree, str):
            content = '{"status": "success", "data": ' + self.tree + "}"
            return httpx.Response(
                200, content=content, headers={"content-type": "application/json"}
            )
        return httpx.Response(200, json={"status": "success", "data": self.tree})


@pytest.fixture
def prom(settings: Any, monkeypatch: pytest.MonkeyPatch) -> FakePrometheus:
    fake = FakePrometheus()
    settings.PROMETHEUS_URL = "http://prom-label-proxy"
    settings.PROMETHEUS_PARSE_URL = "http://prometheus"
    http = mock_http(fake.handle)
    monkeypatch.setattr(observability, "prometheus", lambda: Prometheus(http))
    monkeypatch.setattr(cues, "cue_prometheus", lambda: Prometheus(http))
    return fake


@dataclass
class FakeElasticsearch:
    """Elasticsearch answering every search with `docs` (and a count search with `buckets`),
    or failing with `raises`; keeps the index and body of every search."""

    docs: list[dict[str, Any]] = field(default_factory=list)
    buckets: list[dict[str, Any]] = field(default_factory=list)
    raises: Exception | None = None
    searches: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.raises is not None:
            raise self.raises
        index = request.url.path.removeprefix("/").removesuffix("/_search")
        self.searches.append((index, json.loads(request.content)))
        body = json.loads(request.content)
        hits = [{"_source": d} for d in self.docs]
        answer: dict[str, Any] = {"hits": {"total": {"value": len(hits)}, "hits": hits}}
        for name in body.get("aggs", {}):
            answer["aggregations"] = {name: {"buckets": self.buckets}}
        return httpx.Response(200, json=answer)

    def bodies(self) -> list[dict[str, Any]]:
        return [body for _, body in self.searches]


@pytest.fixture
def es(settings: Any, monkeypatch: pytest.MonkeyPatch) -> FakeElasticsearch:
    fake = FakeElasticsearch()
    settings.ELASTICSEARCH_URL = "http://elasticsearch"
    http = mock_http(fake.handle)
    monkeypatch.setattr(observability, "elasticsearch", lambda: Elasticsearch(http))
    monkeypatch.setattr(cues, "cue_elasticsearch", lambda: Elasticsearch(http))
    return fake


def series(project: str, value: float = 0.5, **labels: str) -> dict[str, Any]:
    """A range query's series."""
    return {
        "metric": {"__name__": "cloud_volume_read_latency_seconds", "project": project, **labels},
        "values": [[1764147600, str(value)], [1764147660, str(value)]],
    }


def log_doc(project: str, message: str, server: str = "db-01") -> dict[str, Any]:
    """A log line as the APM Server indexes it."""
    return {
        "@timestamp": "2026-11-26T09:02:00Z",
        "log": {"level": "ERROR"},
        "labels": {"openstack_project_id": project},
        "host": {"name": server, "id": f"id-{server}"},
        "service": {"name": "postgres"},
        "message": message,
    }


def span_doc(project: str, trace_id: str = "t1", **labels: str) -> dict[str, Any]:
    """A request (a transaction) as the APM Server indexes it."""
    return {
        "@timestamp": "2026-11-26T09:02:00Z",
        "trace": {"id": trace_id},
        "transaction": {"id": "tx1", "name": "GET /orders", "duration": {"us": 120000}},
        "labels": {"openstack_project_id": project, **labels},
        "host": {"name": "app-01"},
        "service": {"name": "orders"},
        "event": {"outcome": "success"},
    }


# ── a ticket's cues ──


@pytest.fixture
def lan(employee_user: User) -> User:
    """lan.nt, a member of saomai-prod and saomai-staging."""
    employee_user.external_id = LAN_SUBJECT
    employee_user.save(update_fields=["external_id"])
    return employee_user


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The cue tasks queued, each run at once; notifications are not sent."""
    found: list[tuple[str, str]] = []

    def run(ticket_id: str, transfer_id: str) -> None:
        found.append((ticket_id, transfer_id))
        tasks.ticket_cues.apply(args=(ticket_id, transfer_id)).get()

    monkeypatch.setattr(tasks.ticket_cues, "delay", run)
    monkeypatch.setattr(tasks.linked_cues, "delay", lambda r: tasks.linked_cues.apply(args=(r,)))
    monkeypatch.setattr(tasks.recheck_cues, "delay", lambda r: tasks.recheck_cues.apply(args=(r,)))
    monkeypatch.setattr(
        plan_tasks.consider, "delay", lambda r: plan_tasks.consider.apply(args=(r,))
    )
    monkeypatch.setattr(notification_tasks.dispatch, "delay", lambda *a: None)
    return found


@pytest.fixture
def backends(
    cloud_sim: CloudSim, prom: FakePrometheus, es: FakeElasticsearch, alertmanager: FakeAlertmanager
) -> CloudSim:
    """The cloud, with every observability backend answering about db-01 and vol-db-01."""
    prod = cloud_sim.id_of("projects", "saomai-prod")
    db01, vol = cloud_sim.id_of("servers", "db-01"), cloud_sim.id_of("volumes", "vol-db-01")
    prom.series = [series(prod, 0.5, server_id=db01, volume_id=vol, volume="vol-db-01")]
    es.docs = [log_doc(prod, "slow query: SELECT 1 took 4.2 s")]
    es.buckets = [{"key": db01, "doc_count": 37}]
    alertmanager.alerts = [
        alert("CloudVolumeIopsAtQuota", prod, "IOPS at quota", volume_id=vol, volume="vol-db-01"),
        alert("CloudServerSlow", prod, "db-01 is slow", server_id=db01, server="db-01"),
    ]
    return cloud_sim
