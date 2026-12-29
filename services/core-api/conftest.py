import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
import numpy as np
import pytest


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    """The migrated test database, with a department per category in place of the support layers
    (`teams/0011_support_layers`)."""
    from django.db import connection

    from apps.accounts.models import Department
    from apps.categories.models import Category
    from apps.teams.models import TeamCategory

    with django_db_blocker.unblock():
        slugs = list(Category.objects.values_list("slug", flat=True))
        Department.objects.filter(slug__in=slugs).update(archived_at=None)
        for department in Department.objects.filter(slug__in=slugs):
            TeamCategory.objects.filter(category=department.slug).update(team=department)
        Department.objects.filter(code__in=["L1", "L2", "L3"]).delete()
        Department.objects.filter(slug="other").update(is_fallback=True)
        connection._test_serialized_contents = connection.creation.serialize_db_to_string()  # type: ignore[attr-defined]


@pytest.fixture
def manager_user(django_user_model):
    u = django_user_model.objects.create_user(username="mgr", password="x", role="manager")
    return u


@pytest.fixture
def employee_user(django_user_model):
    u = django_user_model.objects.create_user(username="emp", password="x", role="employee")
    return u


@pytest.fixture
def technician_user(django_user_model):
    u = django_user_model.objects.create_user(username="tech", password="x", role="technician")
    return u


@pytest.fixture
def glass_user(django_user_model):
    """A break-glass manager: the only kind of account local sign-in accepts (F13)."""
    return django_user_model.objects.create_user(
        username="glass", password="x", role="manager", is_break_glass=True
    )


@pytest.fixture
def second_glass_user(django_user_model):
    return django_user_model.objects.create_user(
        username="glass2", password="x", role="manager", is_break_glass=True
    )


@pytest.fixture
def security_user(django_user_model):
    return django_user_model.objects.create_user(username="sec", password="x", role="security")


@pytest.fixture
def api_as():
    """`api_as(user)` is a test client signed in as `user` through a real
    session (`apps.accounts.testing.api_client_for`)."""

    # Imported here: ninja_jwt reads Django settings on import, and a
    # whole-workspace run loads this conftest before evals configure Django.
    from apps.accounts.testing import api_client_for

    return api_client_for


# Captured at import: `serve_ai_engine` patches these names on the httpx
# module, so a second call inside one test (the autouse fixture below, then
# the test's own) must subclass the real clients, not the previous stub.
_HttpxClient = httpx.Client
_HttpxAsyncClient = httpx.AsyncClient


@dataclass
class AIEngineCalls:
    """What core-api sent to the stubbed ai-engine: each request, and the
    timeout each client was built with."""

    requests: list[httpx.Request] = field(default_factory=list)
    timeouts: list[httpx.Timeout] = field(default_factory=list)


@pytest.fixture
def serve_ai_engine(monkeypatch):
    """`serve_ai_engine(handler)` answers every call `AIEngineClient` makes
    with `handler(request)`, which returns an `httpx.Response` or raises an
    httpx error to simulate an outage. Returns an `AIEngineCalls` record.

    Only the transport is swapped: URL building, timeouts, the wire schema
    and error handling all run for real.
    """

    def serve(handler: Callable[[httpx.Request], httpx.Response]) -> AIEngineCalls:
        calls = AIEngineCalls()

        def record(request: httpx.Request) -> httpx.Response:
            calls.requests.append(request)
            return handler(request)

        transport = httpx.MockTransport(record)

        class StubClient(_HttpxClient):
            def __init__(self, *a, **kw):
                calls.timeouts.append(kw["timeout"])
                super().__init__(*a, **{**kw, "transport": transport})

        class StubAsyncClient(_HttpxAsyncClient):
            def __init__(self, *a, **kw):
                calls.timeouts.append(kw["timeout"])
                super().__init__(*a, **{**kw, "transport": transport})

        monkeypatch.setattr("infrastructure.ai_engine.httpx.Client", StubClient)
        monkeypatch.setattr("infrastructure.ai_engine.httpx.AsyncClient", StubAsyncClient)
        return calls

    return serve


def _deterministic_vector(text: str) -> list[float]:
    """Same text, same unit vector; different texts, unrelated vectors."""
    seed = int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")
    vec = np.random.default_rng(seed).normal(size=1024)
    return (vec / np.linalg.norm(vec)).tolist()


def _offline_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/v1/embed":
        text = json.loads(request.content)["text"]
        return httpx.Response(200, json={"vector": _deterministic_vector(text), "model": "test"})
    raise httpx.ConnectError(f"ai-engine is offline in tests: {request.url.path}")


@pytest.fixture(autouse=True)
def _offline_ai_engine(serve_ai_engine):
    """No test reaches a real ai-engine, even one running locally.
    `/v1/embed` answers deterministically, so KB ingestion, demo-KB loading and
    few-shot creation work. Every other call fails as unreachable, which is
    the path core-api must already handle (HITL / MASK_FAILED). A test that
    needs other answers calls `serve_ai_engine` itself, which replaces this."""

    return serve_ai_engine(_offline_handler)


@pytest.fixture(autouse=True, scope="session")
def _offline_celery():
    """Queues every task a test sends in memory, never in Redis."""

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("CELERY_RESULT_BACKEND", "cache+memory://")
        patch.setenv("CELERY_BROKER_URL", "memory://")
        yield
