"""Multi-label TicketTag persistence, pipeline routing, cues union, and Tags Health report tests."""

from __future__ import annotations

import pytest

from apps.accounts.models import Department, User, UserRole
from apps.categories.models import Category
from apps.infra.domain.cues import OVERVIEW_GROUP, CueTemplate
from apps.infra.services.cue_profiles import cue_profiles
from apps.review.models import ReviewDecision, ReviewItem
from apps.teams.models import Reassignment
from apps.teams.testing import join
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.domain.router import Branch, ReasonCode, RoutingDecision
from apps.tickets.models import Ticket, TicketTag
from apps.tickets.services.pipeline import _execute_or_enqueue

pytestmark = pytest.mark.django_db


def _user(username: str, role: UserRole) -> User:
    return User.objects.create_user(
        username=username, password="x", role=role.value, email=f"{username}@example.test"
    )


def test_ticket_set_tags_enforces_primary_uniqueness_max_3_and_clears():
    reporter = _user("lan.tag", UserRole.EMPLOYEE)
    ticket = Ticket.objects.create(
        public_id="TKT-TAG-000001",
        reporter=reporter,
        subject_masked="RDS and VPC failure",
        body_masked="Cannot reach Postgres over VPN and IAM failed",
        pii_level=PIILevel.ROUTINE.value,
    )

    slugs = ticket.set_tags(
        [("network", 0.91), ("compute", 0.82), ("access", 0.75), ("storage", 0.68)],
        source="ai",
    )

    assert slugs == ["network", "compute", "access"]
    ticket.refresh_from_db()
    assert ticket.tag_slugs == ["network", "compute", "access"]
    assert ticket.primary_tag == "network"
    assert ticket.category == "network"
    rows = list(
        TicketTag.objects.select_related("tag")
        .filter(ticket=ticket)
        .order_by("-is_primary", "-confidence")
    )
    assert len(rows) == 3
    assert [r.tag.slug for r in rows] == ["network", "compute", "access"]
    assert [r.is_primary for r in rows] == [True, False, False]

    cleared = ticket.set_tags([], source="human")
    assert cleared == []
    ticket.refresh_from_db()
    assert ticket.tag_slugs == []
    assert ticket.primary_tag is None
    assert ticket.category is None
    assert not TicketTag.objects.filter(ticket=ticket).exists()


def test_pipeline_shadow_secondary_tag_routes_hitl_and_preserves_all_tags():
    reporter = _user("lan.shadow", UserRole.EMPLOYEE)
    Category.objects.create(
        slug="shadow_db",
        name="Shadow DB",
        description="Database cluster incidents.",
        is_routable=False,
        sort_order=20,
    )
    ticket = Ticket.objects.create(
        public_id="TKT-TAG-000002",
        reporter=reporter,
        subject_masked="Slow queries over VPN",
        body_masked="VPC timeout when connecting to DB",
        pii_level=PIILevel.ROUTINE.value,
    )
    decision = RoutingDecision.hitl(
        ReasonCode.TAG_NOT_ROUTABLE,
        queue="low_confidence",
        category="network",
        tags=["network", "shadow_db"],
    )

    _execute_or_enqueue(ticket, None, decision, held_back=False)

    ticket.refresh_from_db()
    assert ticket.status == "pending_review"
    assert ticket.primary_tag == "network"
    assert ticket.tag_slugs == ["network", "shadow_db"]
    item = ReviewItem.objects.get(ticket=ticket)
    assert item.queue == "low_confidence"


def test_pipeline_routable_multitag_auto_routes_to_primary_team_and_saves_all_tags():
    reporter = _user("lan.auto", UserRole.EMPLOYEE)
    network_dept = Department.objects.get(slug="network")
    tech = User.objects.create_user(
        username="khoa.net",
        password="x",
        role=UserRole.TECHNICIAN.value,
        email="khoa.net@example.test",
        department=network_dept,
    )

    ticket = Ticket.objects.create(
        public_id="TKT-TAG-000003",
        reporter=reporter,
        subject_masked="VPC peering and IAM policy",
        body_masked="Need peering route and role trust check",
        pii_level=PIILevel.ROUTINE.value,
    )
    decision = RoutingDecision(
        branch=Branch.AUTO_ROUTE,
        reason_code=ReasonCode.ALL_CHECKS_PASSED,
        category="network",
        tags=["network", "access"],
    )

    _execute_or_enqueue(ticket, None, decision, held_back=False)

    ticket.refresh_from_db()
    assert ticket.status == "auto_routed"
    assert ticket.team == network_dept
    assert ticket.assigned_to == tech
    assert ticket.primary_tag == "network"
    assert ticket.tag_slugs == ["network", "access"]


def test_cue_profiles_baseline_many_returns_deduped_union():
    access_only = cue_profiles.baseline("access")
    network_only = cue_profiles.baseline("network")
    union = cue_profiles.baseline_many(["access", "network"])
    assert union == (access_only | network_only)
    assert {
        CueTemplate.CONTEXT_ACCOUNT.value,
        CueTemplate.CONTEXT_ACCESS.value,
        CueTemplate.CONTEXT_SECURITY.value,
        CueTemplate.CONTEXT_HEALTH.value,
        OVERVIEW_GROUP,
    } <= union
    assert cue_profiles.baseline_many([]) == frozenset()


def test_tags_list_and_report_endpoints_aggregate_overlap_and_overrides(api_as):
    staff = _user("huy.lead", UserRole.MANAGER)
    reporter = _user("lan.rep", UserRole.EMPLOYEE)
    net_dept = Department.objects.get(slug="network")
    acc_dept = Department.objects.get(slug="access")

    t1 = Ticket.objects.create(
        public_id="TKT-REP-000001",
        reporter=reporter,
        subject_masked="VPN + IAM failure",
        body_masked="Both VPN and SSO fail",
        pii_level=PIILevel.ROUTINE.value,
        team=net_dept,
    )
    t1.set_tags([("network", 0.88), ("access", 0.74)], source="ai")

    Reassignment.objects.create(
        ticket=t1,
        from_team=net_dept,
        to_team=acc_dept,
        from_category="network",
        to_category="access",
        from_tags=["network", "access"],
        to_tags=["access"],
        reason_code="wrong_team",
        note_masked="Moved to access",
        actor=staff,
    )

    t2 = Ticket.objects.create(
        public_id="TKT-REP-000002",
        reporter=reporter,
        subject_masked="Pending tag check",
        body_masked="Unclear owner",
        pii_level=PIILevel.ROUTINE.value,
        team=net_dept,
    )
    t2.set_tags([("network", 0.69)], source="ai")
    item = ReviewItem.objects.create(ticket=t2, queue="low_confidence", priority=2)
    ReviewDecision.objects.create(
        review_item=item,
        reviewer=staff,
        action_taken="reroute",
        category_verdict="wrong",
        corrected_category="access",
        corrected_tags=["access"],
        override_reason="Actually an access request",
        time_spent_sec=15,
    )

    client = api_as(staff)
    tags_resp = client.get("/api/tags")
    assert tags_resp.status_code == 200
    assert any(t["slug"] == "network" for t in tags_resp.json())

    rep_resp = client.get("/api/tags/report?window_days=14")
    assert rep_resp.status_code == 200
    data = rep_resp.json()
    assert data["window_days"] == 14
    assert data["total_tickets"] >= 2
    assert data["multi_tag_rate"] > 0

    by_slug = {row["slug"]: row for row in data["tags"]}
    assert by_slug["network"]["total_tickets"] >= 2
    assert by_slug["network"]["co_firing_count"] >= 1
    assert by_slug["network"]["override_count"] >= 1

    pairs = {(p["tag_a"], p["tag_b"]): p for p in data["overlap_pairs"]}
    assert ("access", "network") in pairs
    pair = pairs[("access", "network")]
    assert pair["co_fire_count"] >= 1
    assert pair["override_b_to_a"] >= 1
    assert pair["total_friction"] >= 2


def test_the_report_names_only_sample_tickets_the_reader_may_read(api_as):
    reporter = _user("lan.rep", UserRole.EMPLOYEE)
    tech = _user("khoa.rep", UserRole.TECHNICIAN)
    manager = _user("huy.rep", UserRole.MANAGER)
    join(Department.objects.get(slug="network"), tech)
    for public_id, team in (("TKT-REP-1", "network"), ("TKT-REP-2", "compute")):
        Ticket.objects.create(
            public_id=public_id,
            reporter=reporter,
            subject_masked="s",
            body_masked="b",
            pii_level=PIILevel.ROUTINE.value,
            team=Department.objects.get(slug=team),
        ).set_tags([("network", 0.9), ("access", 0.7)], source="ai")

    def samples(user: User) -> set[str]:
        (pair,) = api_as(user).get("/api/categories/report").json()["overlap_pairs"]
        assert pair["co_fire_count"] == 2
        return set(pair["sample_ticket_ids"])

    assert samples(tech) == {"TKT-REP-1"}
    assert samples(manager) == {"TKT-REP-1", "TKT-REP-2"}

    Category.objects.filter(slug="network").update(is_private=True)
    assert samples(manager) == set()
