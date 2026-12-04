"""The staff ticket list and detail: who may see them, what each view holds, and what a row carries."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.lifecycle.services.engine import lifecycle
from apps.lifecycle.tests.conftest import make_ticket
from apps.review.models import ReviewItem
from apps.sla.models import Clock, Policy
from apps.accounts.models import Department
from apps.teams.testing import join
from apps.tickets.models import Incident, StaffFilter, StaffView, Ticket

pytestmark = pytest.mark.django_db


def test_a_requester_cannot_list_tickets(api_as, employee_user):
    assert api_as(employee_user).get("/api/tickets").status_code == 403


def test_each_view_holds_its_tickets_and_reports_every_count(
    api_as, employee_user, technician_user
):
    waiting = make_ticket(employee_user)
    ReviewItem.objects.create(ticket=waiting, queue="low_confidence", priority=2)
    mine = make_ticket(employee_user)
    Ticket.objects.filter(pk=mine.pk).update(assigned_to=technician_user)
    done = make_ticket(employee_user)
    lifecycle.automatic_move(done, "resolved")

    client = api_as(technician_user)
    ids = {
        view: [r["public_id"] for r in client.get(f"/api/tickets?view={view}").json()["items"]]
        for view in ("review", "mine", "open", "resolved", "all")
    }

    assert ids["review"] == [waiting.public_id]
    assert ids["mine"] == [mine.public_id]
    assert done.public_id not in ids["open"] and done.public_id in ids["resolved"]
    assert set(ids["all"]) == {waiting.public_id, mine.public_id, done.public_id}
    counts = client.get("/api/tickets").json()["counts"]
    assert counts == {"work": 1, "review": 1, "mine": 1, "open": 2, "resolved": 1, "all": 3}


def test_a_row_carries_status_review_and_people(api_as, employee_user, technician_user):
    ticket = make_ticket(employee_user)
    ReviewItem.objects.create(ticket=ticket, queue="injection", priority=1)

    [row] = api_as(technician_user).get("/api/tickets").json()["items"]

    assert row["status"]["key"] == "pending_review"
    assert row["status"]["name"] == "Pending review"
    assert row["review"]["queue"] == "injection"
    assert row["reporter"] == employee_user.username
    assert row["assignee"] is None


def test_search_matches_the_id_or_the_subject(api_as, employee_user, technician_user):
    ticket = make_ticket(employee_user)
    make_ticket(employee_user)
    client = api_as(technician_user)

    by_id = client.get(f"/api/tickets?q={ticket.public_id[-4:]}").json()["items"]
    by_subject = client.get("/api/tickets?q=vpn drops").json()["items"]

    assert [r["public_id"] for r in by_id] == [ticket.public_id]
    assert len(by_subject) == 2


def test_paging_splits_the_view(api_as, employee_user, technician_user):
    for _ in range(3):
        make_ticket(employee_user)

    page = api_as(technician_user).get("/api/tickets?limit=2&page=2").json()

    assert page["total"] == 3
    assert len(page["items"]) == 1


def test_the_detail_explains_a_ticket_with_no_ai_run(api_as, employee_user, technician_user):
    ticket = make_ticket(employee_user)

    body = api_as(technician_user).get(f"/api/tickets/{ticket.public_id}/detail").json()

    assert body["ai"] is None
    assert body["routing"] == []
    assert body["reporter_person"]["username"] == employee_user.username


def test_the_detail_summarises_the_latest_ai_run(api_as, employee_user, technician_user):
    from apps.tickets.models import AiRun

    ticket = make_ticket(employee_user)
    AiRun.objects.create(
        ticket=ticket,
        idempotency_key=f"{ticket.id}:1",
        prompt_version="t",
        model="t",
        graph_version="t",
        proposed_draft={
            "proposed_intent": "no_runbook",
            "rationale": "r",
        },
        trust_signals={
            "classification": {"category_choice": "access", "category_confidence": 0.91},
            "policy": {"injection_detected": True},
        },
        degraded_reason="rerank_low_confidence",
    )

    ai = api_as(technician_user).get(f"/api/tickets/{ticket.public_id}/detail").json()["ai"]

    assert ai["proposed_intent"] == "no_runbook"
    assert (ai["category"], ai["category_confidence"]) == ("access", 0.91)
    assert "trust_score" not in ai
    assert ai["degraded_reason"] == "rerank_low_confidence"
    assert ai["injection_detected"] is True


def test_the_detail_shows_the_ai_s_runbook_as_a_suggestion(api_as, employee_user, technician_user):
    from apps.tickets.models import AiRun

    ticket = make_ticket(employee_user)
    AiRun.objects.create(
        ticket=ticket,
        idempotency_key=f"{ticket.id}:1",
        prompt_version="t",
        model="t",
        graph_version="t",
        proposed_draft={
            "proposed_intent": "runbook",
            "runbook_id": "RB-RESET-PASSWORD",
            "draft_payload": {"target_username": "lan.nt"},
        },
        trust_signals={},
    )

    ai = api_as(technician_user).get(f"/api/tickets/{ticket.public_id}/detail").json()["ai"]

    assert ai["proposed_runbook"] == {
        "proposed_runbook_id": "RB-RESET-PASSWORD",
        "proposed_payload": {"target_username": "lan.nt"},
    }
    assert ticket.review_items.count() == 0


def test_a_requester_cannot_read_the_detail_or_assign(api_as, employee_user):
    ticket = make_ticket(employee_user)
    client = api_as(employee_user)

    detail = client.get(f"/api/tickets/{ticket.public_id}/detail")
    assign = client.post(
        f"/api/tickets/{ticket.public_id}/reassign",
        {"reason_code": "workload", "note": "trying to grab it", "expected_version": 0},
        content_type="application/json",
    )

    assert detail.status_code == assign.status_code == 403


def test_security_can_list_open_and_board_tickets(api_as, employee_user, security_user):
    """Security works review queues (injection, pii_verify), so the staff ticket views admit it."""
    ticket = make_ticket(employee_user)
    client = api_as(security_user)

    assert client.get("/api/tickets").status_code == 200
    assert client.get(f"/api/tickets/{ticket.public_id}/detail").status_code == 200
    assert client.get("/api/tickets/board").status_code == 200


def test_the_board_shows_only_what_the_list_s_scope_and_filters_show(
    api_as, employee_user, technician_user
):
    mine, urgent = make_ticket(employee_user), make_ticket(employee_user)
    Ticket.objects.filter(pk__in=[mine.pk, urgent.pk]).update(assigned_to=technician_user)
    Ticket.objects.filter(pk=mine.pk).update(priority="P3")
    Ticket.objects.filter(pk=urgent.pk).update(priority="P1")
    client = api_as(technician_user)

    def board(narrow: str) -> tuple[list[str], int]:
        body = client.get(f"/api/tickets/board?scope=mine&{narrow}").json()
        return [r["public_id"] for r in body["items"]], sum(body["counts"].values())

    assert board("")[1] == 2
    assert board("priority=P1") == ([urgent.public_id], 1)
    assert board("team=no-such-team") == ([], 0)
    listed = client.get("/api/tickets?scope=mine&priority=P1").json()
    assert [r["public_id"] for r in listed["items"]] == [urgent.public_id]


def test_the_board_hides_a_security_held_ticket_from_its_owner(
    api_as, employee_user, technician_user
):
    held = make_ticket(employee_user)
    Ticket.objects.filter(pk=held.pk).update(assigned_to=technician_user)
    ReviewItem.objects.create(ticket=held, queue="injection", priority=1)

    board = api_as(technician_user).get("/api/tickets/board?scope=mine")

    assert [card["public_id"] for card in board.json()["items"]] == []


def test_the_summary_counts_exactly_what_the_list_shows(api_as, employee_user, technician_user):
    mine, late = make_ticket(employee_user), make_ticket(employee_user)
    Ticket.objects.filter(pk=mine.pk).update(assigned_to=technician_user, priority="P3")
    Ticket.objects.filter(pk=late.pk).update(priority="P1")
    ReviewItem.objects.create(ticket=late, queue="low_confidence", priority=2)
    client = api_as(technician_user)

    for narrow in ("view=all", "view=mine", "view=all&priority=P1", "view=all&step=review"):
        figures = client.get(f"/api/tickets/summary?{narrow}").json()
        assert figures["total"] == client.get(f"/api/tickets?{narrow}").json()["total"]
        for rows in ("by_status", "by_priority", "by_team", "by_owner", "by_category"):
            assert sum(r["count"] for r in figures[rows]) == figures["total"]
        assert sum(figures["by_step"].values()) == figures["total"]

    steps = client.get("/api/tickets/summary?view=all").json()["by_step"]
    assert steps == {"review": 1, "take": 0, "work": 1, "waiting": 0}


def test_a_requester_cannot_read_the_summary(api_as, employee_user):
    assert api_as(employee_user).get("/api/tickets/summary").status_code == 403


def test_the_summary_hides_a_security_held_ticket_from_others(
    api_as, employee_user, technician_user
):
    held = make_ticket(employee_user)
    Ticket.objects.filter(pk=held.pk).update(assigned_to=technician_user)
    ReviewItem.objects.create(ticket=held, queue="injection", priority=1)

    figures = api_as(technician_user).get("/api/tickets/summary?view=work").json()

    assert figures["total"] == 0


def test_flow_is_empty_when_the_filters_hold_only_open_tickets(
    api_as, employee_user, technician_user
):
    make_ticket(employee_user)
    client = api_as(technician_user)

    for asked in ("view=review", "view=open&step=take", "view=open&due_soon=true"):
        assert client.get(f"/api/tickets/summary?{asked}").json()["flow"] == []


def test_flow_ends_at_the_number_of_open_tickets(api_as, employee_user, technician_user):
    old, done = make_ticket(employee_user), make_ticket(employee_user)
    make_ticket(employee_user)
    Ticket.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=60))
    lifecycle.automatic_move(done, "resolved")

    figures = api_as(technician_user).get("/api/tickets/summary?view=open").json()

    last = figures["flow"][-1]
    assert (last["opened"], last["finished"]) == (2, 1)
    assert last["open_at_end"] == figures["total"] == 2
    assert figures["flow"][0]["open_at_end"] == 1


def test_flow_of_a_persons_work_ends_at_their_work(api_as, employee_user, technician_user):
    mine = make_ticket(employee_user)
    Ticket.objects.filter(pk=mine.pk).update(assigned_to=technician_user)
    make_ticket(employee_user)

    figures = api_as(technician_user).get("/api/tickets/summary?view=work").json()

    assert figures["flow"][-1]["open_at_end"] == figures["total"] == 1


def test_flow_hides_tickets_outside_the_readers_reach(api_as, employee_user, technician_user):
    held = make_ticket(employee_user)
    Ticket.objects.filter(pk=held.pk).update(assigned_to=technician_user)
    ReviewItem.objects.create(ticket=held, queue="injection", priority=1)

    figures = api_as(technician_user).get("/api/tickets/summary?view=work").json()

    assert all(d["opened"] == 0 and d["open_at_end"] == 0 for d in figures["flow"])


def test_every_open_ticket_falls_in_one_age_bucket(api_as, employee_user, technician_user):
    now = timezone.now()
    for days in (0, 2, 5, 30):
        ticket = make_ticket(employee_user)
        Ticket.objects.filter(pk=ticket.pk).update(created_at=now - timedelta(days=days))

    figures = api_as(technician_user).get("/api/tickets/summary?view=open").json()

    counts = [sum(column) for column in zip(*(r["counts"] for r in figures["ages"]), strict=True)]
    assert counts == [1, 1, 1, 1]
    assert [f["code"] for f in figures["findings"]] == ["aging"]


def test_a_findings_filters_list_the_tickets_it_counts(api_as, employee_user, technician_user):
    unowned, owned = make_ticket(employee_user), make_ticket(employee_user)
    Ticket.objects.filter(pk=owned.pk).update(assigned_to=technician_user)
    now = timezone.now()
    for ticket in (unowned, owned):
        Clock.objects.filter(ticket=ticket, kind="resolution").delete()
        clock_on(
            ticket, "resolution", "breached", timedelta(hours=-1), warned_at=now, breached_at=now
        )

    figures = api_as(technician_user).get("/api/tickets/summary?view=open").json()

    found = {f["code"]: f for f in figures["findings"]}
    for code in ("at_risk_unowned", "late"):
        narrow = StaffFilter(
            step=found[code]["filters"].get("step"),
            due_soon="due_soon" in found[code]["filters"],
        )
        listed = Ticket.objects.in_view(StaffView.OPEN, technician_user, narrow)
        assert listed.count() == found[code]["count"]
    assert found["at_risk_unowned"]["count"] == 1
    assert {r["key"]: r["late"] for r in figures["by_owner"]} == {
        "": 1,
        technician_user.username: 1,
    }


def test_the_detail_loads_its_lists_in_a_fixed_number_of_queries(
    api_as, employee_user, technician_user, django_assert_max_num_queries
):
    from apps.tickets.models import AiRun

    ticket = make_ticket(employee_user)
    for n in range(3):
        ReviewItem.objects.create(ticket=ticket, queue="low_confidence")
        AiRun.objects.create(
            ticket=ticket,
            idempotency_key=f"{ticket.id}:{n}",
            prompt_version="t",
            model="t",
            graph_version="t",
            trust_signals={},
        )
    client = api_as(technician_user)

    with django_assert_max_num_queries(12):
        assert client.get(f"/api/tickets/{ticket.public_id}/detail").status_code == 200


def test_the_detail_says_which_agent_reason_handed_the_ticket_over(
    api_as, employee_user, technician_user
):
    ticket = make_ticket(employee_user)
    Ticket.objects.filter(pk=ticket.pk).update(agent_handoff_reason="agent_tool_failed")
    plain = make_ticket(employee_user)
    client = api_as(technician_user)

    handed = client.get(f"/api/tickets/{ticket.public_id}/detail").json()
    not_handed = client.get(f"/api/tickets/{plain.public_id}/detail").json()

    assert handed["agent_handoff_reason"] == "agent_tool_failed"
    assert not_handed["agent_handoff_reason"] is None


@pytest.mark.parametrize("queue", ["injection", "pii_verify"])
def test_only_security_is_told_it_may_decide_a_security_review(
    api_as, employee_user, technician_user, security_user, queue
):
    ticket = make_ticket(employee_user)
    ReviewItem.objects.create(ticket=ticket, queue=queue, priority=1)

    def may_decide(user) -> bool:
        body = api_as(user).get(f"/api/tickets/{ticket.public_id}/detail").json()
        return body["review"]["may_decide"]

    assert may_decide(technician_user) is False
    assert may_decide(security_user) is True


def test_a_runbook_suggestion_is_not_shown_as_a_review(api_as, employee_user, security_user):
    ticket = make_ticket(employee_user)
    ReviewItem.objects.create(ticket=ticket, queue="runbook_approval", priority=2)

    [row] = api_as(security_user).get("/api/tickets").json()["items"]

    assert row["review"] is None


def listed(client, query: str) -> list[str]:
    return [r["public_id"] for r in client.get(f"/api/tickets?{query}").json()["items"]]


@pytest.fixture
def desk(technician_user):
    team = Department.objects.create(code="DESK", name="Desk")
    join(team, technician_user)
    return team


def ticket_of(reporter, **fields) -> Ticket:
    ticket = make_ticket(reporter)
    Ticket.objects.filter(pk=ticket.pk).update(**fields)
    ticket.refresh_from_db()
    return ticket


def test_work_hides_a_security_ticket_from_everyone_else(
    api_as, employee_user, technician_user, security_user, desk
):
    blocked = ticket_of(employee_user, team=desk, status="blocked")
    flagged = ticket_of(employee_user, team=desk)
    ReviewItem.objects.create(ticket=flagged, queue="injection", priority=1)
    join(desk, security_user)

    assert listed(api_as(technician_user), "view=work") == []
    assert set(listed(api_as(security_user), "view=work")) == {
        blocked.public_id,
        flagged.public_id,
    }


def test_work_is_empty_for_someone_in_no_team(api_as, employee_user, manager_user, desk):
    ticket_of(employee_user, team=desk)

    assert listed(api_as(manager_user), "view=work") == []


def test_work_holds_mine_then_my_teams_unowned_ones(
    api_as, employee_user, technician_user, manager_user, desk
):
    unowned = ticket_of(employee_user, team=desk, priority="P1")
    mine = ticket_of(employee_user, assigned_to=technician_user)
    waiting = ticket_of(employee_user, assigned_to=technician_user, status="waiting_on_requester")
    ticket_of(employee_user, team=desk, assigned_to=manager_user)
    ticket_of(employee_user)

    assert listed(api_as(technician_user), "view=work") == [
        mine.public_id,
        waiting.public_id,
        unowned.public_id,
    ]


def clock_on(ticket: Ticket, kind: str, state: str, due_in: timedelta, **fields) -> None:
    now = timezone.now()
    policy, _ = Policy.objects.get_or_create(
        name="t", defaults={"order": 900, "response_minutes": 1, "resolution_minutes": 1}
    )
    Clock.objects.create(
        ticket=ticket,
        kind=kind,
        policy=policy,
        policy_snapshot={},
        state=state,
        started_at=now,
        elapsed_as_of=now,
        due_at=now + due_in,
        **fields,
    )


def test_open_work_is_ordered_by_deadline_then_priority_then_age(
    api_as, employee_user, technician_user
):
    low = ticket_of(employee_user, priority="P4")
    high = ticket_of(employee_user, priority="P1")
    late, paused, soon = (ticket_of(employee_user, priority="P4") for _ in range(3))
    Clock.objects.all().delete()
    clock_on(late, "response", "breached", timedelta(hours=-2))
    clock_on(late, "resolution", "running", timedelta(hours=9))
    clock_on(soon, "response", "met", timedelta(hours=-5))
    clock_on(soon, "resolution", "running", timedelta(hours=1))
    clock_on(paused, "resolution", "paused", timedelta(hours=-9))

    ids = list(Ticket.objects.in_view(StaffView.OPEN, technician_user).values_list("pk", flat=True))

    assert ids == [late.pk, soon.pk, high.pk, low.pk, paused.pk]


@pytest.mark.parametrize(
    ("step", "index"), [("review", 0), ("take", 1), ("work", 2), ("waiting", 3)]
)
def test_a_step_filter_keeps_only_that_step(api_as, employee_user, technician_user, step, index):
    review = ticket_of(employee_user)
    ReviewItem.objects.create(ticket=review, queue="low_confidence")
    made = [
        review,
        ticket_of(employee_user, status="assigned"),
        ticket_of(employee_user, status="assigned", assigned_to=technician_user),
        ticket_of(employee_user, status="waiting_on_requester"),
    ]

    assert listed(api_as(technician_user), f"view=open&step={step}") == [made[index].public_id]


def test_team_and_priority_filters_narrow_a_view(api_as, employee_user, technician_user, desk):
    wanted = ticket_of(employee_user, team=desk, priority="P1")
    ticket_of(employee_user, team=desk, priority="P3")
    ticket_of(employee_user, priority="P1")

    assert listed(api_as(technician_user), "view=open&team=desk&priority=P1") == [wanted.public_id]


def test_due_soon_keeps_only_tickets_with_a_warned_open_clock(employee_user, technician_user):
    warned, met, quiet = (ticket_of(employee_user) for _ in range(3))
    Clock.objects.all().delete()
    now = timezone.now()
    clock_on(warned, "resolution", "running", timedelta(hours=1), warned_at=now)
    clock_on(met, "resolution", "met", timedelta(hours=1), warned_at=now)
    clock_on(quiet, "resolution", "running", timedelta(hours=1))

    found = Ticket.objects.in_view(StaffView.OPEN, technician_user, StaffFilter(due_soon=True))

    assert [t.pk for t in found] == [warned.pk]


def test_the_detail_names_the_incident_the_ticket_is_linked_to(
    api_as, employee_user, technician_user
):
    incident = Incident.objects.create(
        public_id="INC-T-1", title="VPN down", severity="high", detected_by="human"
    )
    linked = ticket_of(employee_user, incident=incident)
    alone = ticket_of(employee_user)
    client = api_as(technician_user)

    assert client.get(f"/api/tickets/{linked.public_id}/detail").json()["incident"] == {
        "public_id": "INC-T-1",
        "title": "VPN down",
        "status": "proposed",
    }
    assert client.get(f"/api/tickets/{alone.public_id}/detail").json()["incident"] is None
