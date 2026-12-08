"""The cues a ticket category carries as its baseline (ADR-0074)."""

from __future__ import annotations

import pytest

from apps.audit.models import AuditLog
from apps.categories.models import Category
from apps.infra.domain.cues import (
    BASELINE_OFFERED,
    NEEDS,
    OVERVIEW,
    OVERVIEW_GROUP,
    CueNeeds,
    CueTemplate,
    templates_for,
)
from apps.infra.domain.vocabulary import CueRunOutcome, HelpProblem, ResourceKind
from apps.infra.models import CategoryCueTemplate
from apps.infra.services.cue_profiles import cue_profiles
from apps.infra.tests.test_cues import hand_off, opened, run_of

pytestmark = pytest.mark.django_db

PUT = "/api/infra/categories/{}/cue-templates"


def test_every_cue_template_declares_its_needs():
    assert set(NEEDS) == set(CueTemplate)


def test_a_category_is_offered_only_what_needs_no_resource_or_request():
    offered = {t for t in BASELINE_OFFERED if t != OVERVIEW_GROUP}
    assert all(NEEDS[CueTemplate(t)] is CueNeeds.NOTHING for t in offered)


def test_the_seed_gives_access_its_cues():
    assert cue_profiles.baseline("access") == {
        "context.account",
        "context.access",
        "context.security",
    }
    assert cue_profiles.baseline("billing") == frozenset()


def test_a_category_without_rows_runs_no_overview(lan, backends, queued):
    ticket = hand_off(opened(lan, "Câu hỏi hoá đơn", category="billing"))

    run = run_of(ticket)
    assert run.outcome == CueRunOutcome.NOT_CONFIGURED
    assert not run.cues.exists()


def test_a_ticket_without_a_category_has_nothing_configured(lan, backends, queued):
    ticket = hand_off(opened(lan, "Câu hỏi", category=None))

    assert run_of(ticket).outcome == CueRunOutcome.NOT_CONFIGURED


def test_an_access_ticket_reads_the_reporters_access(lan, backends, queued):
    ticket = hand_off(opened(lan, "Không vào được bảng điều khiển", category="access"))

    run = run_of(ticket)
    assert {c.template for c in run.cues.all()} == {
        CueTemplate.CONTEXT_ACCOUNT,
        CueTemplate.CONTEXT_ACCESS,
        CueTemplate.CONTEXT_SECURITY,
    }


def test_evidence_adds_templates_over_the_category_baseline():
    chosen = templates_for(
        None, HelpProblem.ACCESS_DENIED, None, None, baseline=frozenset({"context.account"})
    )

    assert chosen == (
        CueTemplate.CONTEXT_ACCOUNT,
        CueTemplate.CONTEXT_ACCESS,
        CueTemplate.CONTEXT_SECURITY,
    )


def test_a_baseline_without_the_overview_reads_none_of_it():
    chosen = templates_for(None, None, None, None, baseline=frozenset())

    assert chosen == ()
    assert templates_for(None, None, None, None)[: len(OVERVIEW)] == OVERVIEW


def test_a_linked_resource_keeps_its_own_templates_whatever_the_baseline():
    chosen = templates_for(ResourceKind.SERVER, None, None, None, baseline=frozenset())

    assert CueTemplate.SERVER_CPU in chosen
    assert CueTemplate.CONTEXT_ACCOUNT not in chosen


def test_a_stale_template_name_is_skipped_not_fatal():
    category = Category.objects.get(slug="billing")
    CategoryCueTemplate.objects.create(category=category, template="context.gone")
    CategoryCueTemplate.objects.create(category=category, template="context.health")

    assert cue_profiles.baseline("billing") == {"context.health"}


def test_editing_without_a_reason_is_refused(manager_user, api_as):
    reply = api_as(manager_user).put(
        PUT.format("billing"),
        {"templates": ["context.account"], "reason": " "},
        content_type="application/json",
    )

    assert reply.status_code == 422
    assert not CategoryCueTemplate.objects.filter(category__slug="billing").exists()


def test_a_template_needing_a_resource_cannot_be_given_to_a_category(manager_user, api_as):
    reply = api_as(manager_user).put(
        PUT.format("compute"),
        {"templates": ["server.cpu"], "reason": "x"},
        content_type="application/json",
    )

    assert reply.status_code == 422
    assert reply.json()["code"] == "unknown_cue_template"
    assert CategoryCueTemplate.objects.filter(category__slug="compute").count() == 3


def test_a_manager_replaces_a_categorys_cues_and_it_is_audited(manager_user, api_as):
    reply = api_as(manager_user).put(
        PUT.format("billing"),
        {"templates": ["context.health", "context.account"], "reason": "billing needs account"},
        content_type="application/json",
    )

    assert reply.status_code == 200
    assert reply.json()["templates"] == ["context.account", "context.health"]
    entry = AuditLog.objects.filter(event="category_cues_changed").latest("occurred_at")
    assert entry.payload["reason"] == "billing needs account"
    assert entry.payload["before"] == []


def test_a_technician_cannot_edit_a_categorys_cues(technician_user, api_as):
    reply = api_as(technician_user).put(
        PUT.format("billing"),
        {"templates": [], "reason": "x"},
        content_type="application/json",
    )

    assert reply.status_code == 403


def test_the_catalog_lists_what_is_offered_and_what_each_category_carries(technician_user, api_as):
    body = api_as(technician_user).get("/api/infra/cue-templates").json()

    assert [o["template"] for o in body["offered"]] == list(BASELINE_OFFERED)
    by_template = {o["template"]: o for o in body["offered"]}
    for offered in body["offered"]:
        assert offered["description"]
        assert offered["includes"]
        for detail in offered["includes"]:
            assert detail["source"]
            assert detail["topic"]
            assert detail["summary"]

    assert [d["template"] for d in by_template[OVERVIEW_GROUP]["includes"]] == [
        t.value for t in OVERVIEW
    ]
    for key in BASELINE_OFFERED:
        if key != OVERVIEW_GROUP:
            assert [d["template"] for d in by_template[key]["includes"]] == [key]

    carried = {c["slug"]: c["templates"] for c in body["categories"]}
    assert carried["billing"] == []
    assert "context.access" in carried["access"]


def test_a_missing_category_is_refused(manager_user, api_as):
    reply = api_as(manager_user).put(
        PUT.format("nope"),
        {"templates": [], "reason": "x"},
        content_type="application/json",
    )

    assert reply.status_code == 404
