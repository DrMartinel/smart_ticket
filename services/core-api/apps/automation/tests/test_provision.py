"""`provision_n8n_flows`: each flow's account, grants, token, subscription and idle timers, made
once however often it runs (infra/n8n/provision.sh)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command

from apps.automation.models import AutomationIdleTimer, AutomationPrincipal, AutomationToken
from apps.notifications.models import WebhookSubscription

pytestmark = pytest.mark.django_db

MANIFEST = Path(settings.BASE_DIR).parents[1] / "infra/n8n/flows/manifest.json"


def provision(manager, monkeypatch) -> list[dict]:
    manifest = json.loads(MANIFEST.read_text())
    manifest |= {"webhook_secret": "a-long-enough-secret", "n8n_url": "http://localhost:5678"}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(manifest)))
    out = io.StringIO()
    call_command(
        "provision_n8n_flows", "--actor", manager.username, stdout=out, stderr=io.StringIO()
    )
    return json.loads(out.getvalue())


def test_provisioning_twice_makes_each_thing_once(manager_user, monkeypatch):
    first = provision(manager_user, monkeypatch)
    second = provision(manager_user, monkeypatch)

    flows = json.loads(MANIFEST.read_text())["flows"]
    assert AutomationPrincipal.objects.count() == len(flows)
    assert WebhookSubscription.objects.count() == len(flows)
    assert AutomationToken.objects.filter(state="active").count() == len(flows)
    timers = AutomationIdleTimer.objects.values_list(
        "workflow_id", "status_key", "business_minutes"
    )
    assert len(timers) == len(set(timers)) > 0
    assert {c["id"] for c in second} == {f"st-{f['account']}" for f in flows}
    assert {c["data"]["value"] for c in first}.isdisjoint({c["data"]["value"] for c in second})


def test_every_flow_holds_only_grantable_permissions():
    from apps.automation.domain.vocabulary import GRANTABLE

    granted = {p for f in json.loads(MANIFEST.read_text())["flows"] for p in f["permissions"]}

    assert granted <= {p.value for p in GRANTABLE}
