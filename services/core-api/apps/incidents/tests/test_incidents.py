"""Mass incidents (F7): what goes wrong quietly here is two outages merging into one incident, a
ticket counted twice, an incident manager's confirm teaching the eval set, a linked ticket
auto-replied, a requester told forty times, or one refused ticket stopping the rest."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.audit.models import AuditLog
from apps.categories.domain.vocabulary import CategoryError, CategoryRefusal
from apps.incidents.models import IncidentLink
from apps.incidents.tests.conftest import PRINTER, VPN, Engine, arrive, near
from apps.incidents.services.incidents import IncidentError, incidents
from apps.incidents.models import CloseState
from apps.lifecycle.request_schema import (
    FieldIn,
    RuleIn,
    StatusIn,
    TransitionIn,
    TransitionPatch,
)
from apps.lifecycle.tests.conftest import StrictFlow, actions, put_in
from apps.lifecycle.services.config import workflow_config
from apps.lifecycle.services.fields import field_values
from apps.lifecycle.domain.rules import FieldType, RuleCode
from apps.lifecycle.domain.vocabulary import StatusKind
from apps.notifications.models import Message
from apps.review.models import EvalCandidate, ReviewDecision, ReviewItem
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.testing import flags_off
from apps.sla.models import Clock, ClockKind
from apps.sla.tests.conftest import submitted, vn
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.models import Incident, RoutingDecision, Ticket, TicketComment
from apps.tickets.services.pipeline import ticket_process

pytestmark = pytest.mark.django_db


def outage(desk, engine: Engine, axis: int = VPN, count: int = 5) -> tuple[Incident, list[Ticket]]:
    """`count` similar tickets from different requesters: the detector proposes an incident."""
    reporters = [desk["lan"], desk["binh"], desk["chi"]]
    tickets = [arrive(reporters[n % 3], engine, axis) for n in range(count)]
    incident = Incident.objects.get(links__ticket=tickets[-1])
    return incident, tickets


def confirmed(desk, engine: Engine, count: int = 5) -> tuple[Incident, list[Ticket]]:
    incident, tickets = outage(desk, engine, count=count)
    incidents.confirm(incident.public_id, desk["duc"], "VPN công ty gián đoạn", "network", "VPN")
    incident.refresh_from_db()
    return incident, tickets


def arrive_with(reporter, engine: Engine, pii_level: PIILevel) -> Ticket:
    """A new ticket about VPN at `pii_level`, through the pipeline."""
    engine.vector = near(VPN)
    ticket = submitted(reporter)
    Ticket.objects.filter(pk=ticket.pk).update(pii_level=pii_level.value)
    ticket_process(str(ticket.id))
    ticket.refresh_from_db()
    return ticket


def resolution_clock(ticket: Ticket) -> Clock:
    return Clock.objects.get(ticket=ticket, kind=ClockKind.RESOLUTION.value)


def say(desk, incident: Incident, text: str = "VPN đang gián đoạn, đang xử lý.", **kw):
    return incidents.broadcast(incident.public_id, desk["duc"], body_vi=text, **kw)


class TestDetection:
    def test_unrelated_outages_get_separate_incidents(self, desk, engine, clock):
        """AC-F7-01 (BR-F7-01, BR-F7-02): defect 1, every incident keyed to `other`."""
        vpn, _ = outage(desk, engine, VPN)
        printers = [arrive(desk["lan"], engine, PRINTER) for _ in range(6)]

        assert Incident.objects.count() == 2
        printer_incident = Incident.objects.exclude(pk=vpn.pk).get()
        assert printer_incident.status == "proposed"
        assert {t.incident_id for t in printers[4:]} == {printer_incident.id}
        assert not IncidentLink.objects.filter(incident=vpn, ticket__in=printers).exists()

    def test_ticket_count_counts_each_ticket_once(self, desk, engine, clock):
        """Defect 2: the triggering ticket was in `similar` as well as the `+ 1`."""
        incident, tickets = outage(desk, engine)

        assert incident.ticket_count == 5
        assert incident.detector["count"] == 5
        assert IncidentLink.objects.filter(incident=incident).count() == 5

    def test_a_ticket_matching_the_centroid_joins_without_the_detector(self, desk, engine, clock):
        incident, _ = outage(desk, engine)

        late = arrive(desk["lan"], engine, VPN)

        assert late.incident_id == incident.id
        assert IncidentLink.objects.get(ticket=late).linked_by == "matcher"
        assert Incident.objects.count() == 1

    def test_proposing_tells_incident_managers(self, desk, engine, clock):
        incident, _ = outage(desk, engine)

        assert Message.objects.filter(user=desk["duc"], event="incident.proposed").exists()
        assert AuditLog.objects.filter(event="incident_proposed").count() == 1
        assert incident.status == "proposed" and incident.category is None

    def test_ticket_count_comes_from_the_links(self, desk, clock):
        """AC-F7-09 (BR-F7-09)."""
        incident = Incident.objects.create(
            public_id="INC-2026-0007", title="VPN", severity="high", detected_by="human"
        )
        tickets = [submitted(desk["lan"]) for _ in range(24)]
        for ticket in tickets[:23]:
            incidents.link(incident, ticket, "duc.tm", None)

        incidents.unlink(incident.public_id, tickets[0].public_id, desk["duc"], "khác sự cố")
        incidents.link(incident, tickets[23], "duc.tm", None)
        incidents.link(incident, tickets[23], "duc.tm", None)

        incident.refresh_from_db()
        assert incident.ticket_count == 23


class TestConfirmAndDismiss:
    def test_confirm_approves_without_eval_candidates(self, desk, engine, clock):
        """AC-F7-02 (BR-F7-03)."""
        incident, tickets = outage(desk, engine)
        items = ReviewItem.objects.filter(ticket__in=tickets)
        waiting = items.count()
        assert waiting and {i.state for i in items} == {"pending"}
        routed = list(RoutingDecision.objects.filter(ticket__in=tickets).values())

        incidents.confirm(incident.public_id, desk["duc"], "VPN công ty gián đoạn", "network", "")

        decided = {
            (d.review_item.state, d.action_taken, d.reviewer.username)
            for d in ReviewDecision.objects.filter(review_item__in=items)
        }
        assert decided == {("resolved", "approve", "duc.tm")}
        assert len(ReviewDecision.objects.filter(review_item__in=items)) == waiting
        assert not EvalCandidate.objects.exists()
        assert list(RoutingDecision.objects.filter(ticket__in=tickets).values()) == routed
        incident.refresh_from_db()
        assert (incident.status, incident.category) == ("confirmed", "network")

    def test_confirm_leaves_a_linked_critical_pii_review_open(self, desk, engine, clock):
        incident, _ = outage(desk, engine)
        leaked = arrive_with(desk["lan"], engine, PIILevel.CRITICAL)
        (item,) = ReviewItem.objects.filter(ticket=leaked)
        assert item.queue == "pii_verify"
        assert IncidentLink.objects.active().filter(incident=incident, ticket=leaked).exists()

        incidents.confirm(incident.public_id, desk["duc"], "VPN công ty gián đoạn", "network", "")

        item.refresh_from_db()
        assert item.state == "pending"
        assert not ReviewDecision.objects.filter(review_item=item).exists()

    def test_confirm_leaves_a_swept_in_mask_failed_review_open(self, desk, engine, clock):
        unmasked = arrive_with(desk["lan"], engine, PIILevel.MASK_FAILED)
        incident, _ = outage(desk, engine, count=4)
        (item,) = ReviewItem.objects.filter(ticket=unmasked)
        assert item.queue == "pii_verify"
        assert IncidentLink.objects.active().filter(incident=incident, ticket=unmasked).exists()

        incidents.confirm(incident.public_id, desk["duc"], "VPN công ty gián đoạn", "network", "")

        item.refresh_from_db()
        assert item.state == "pending"
        assert not ReviewDecision.objects.filter(review_item=item).exists()

    def test_dismiss_returns_tickets_to_normal_review(self, desk, engine, clock):
        """AC-F7-06 (BR-F7-01)."""
        incident, tickets = outage(desk, engine)

        incidents.dismiss(incident.public_id, desk["duc"], "Trùng hợp, không cùng nguyên nhân")

        assert not IncidentLink.objects.active().filter(incident=incident).exists()
        assert not Ticket.objects.filter(pk__in=[t.pk for t in tickets], incident__isnull=False)
        assert set(
            ReviewItem.objects.filter(ticket__in=tickets).values_list("state", flat=True)
        ) == {"pending"}
        incident.refresh_from_db()
        assert (incident.status, incident.ticket_count) == ("dismissed", 0)

    def test_dismiss_needs_a_reason(self, desk, engine, clock):
        incident, _ = outage(desk, engine)

        with pytest.raises(IncidentError) as refused:
            incidents.dismiss(incident.public_id, desk["duc"], "  ")
        assert refused.value.code == "reason_required"

    def test_incident_managers_and_managers_confirm_while_technicians_cannot(
        self, desk, engine, clock, api_as
    ):
        incident, _ = outage(desk, engine)
        body = {"title": "VPN công ty gián đoạn", "category": "network"}

        refused = api_as(desk["khoa"]).post(
            f"/api/incidents/{incident.public_id}/confirm", body, content_type="application/json"
        )
        done = api_as(desk["huy"]).post(
            f"/api/incidents/{incident.public_id}/confirm", body, content_type="application/json"
        )

        assert refused.status_code == 403
        assert done.status_code == 200 and done.json()["status"] == "confirmed"

    def test_confirming_twice_is_refused(self, desk, engine, clock):
        incident, _ = confirmed(desk, engine)

        with pytest.raises(IncidentError) as refused:
            incidents.confirm(incident.public_id, desk["duc"], "again", None, "")
        assert refused.value.code == "not_proposed"

    def test_confirming_into_an_unknown_category_is_refused_and_confirms_nothing(
        self, desk, engine, clock
    ):
        incident, _ = outage(desk, engine)

        with pytest.raises(CategoryError) as refused:
            incidents.confirm(incident.public_id, desk["duc"], "VPN", "facilities", "")

        assert refused.value.code is CategoryRefusal.UNKNOWN_CATEGORY
        incident.refresh_from_db()
        assert (incident.status, incident.category) == ("proposed", None)


class TestRouting:
    def test_linked_ticket_never_auto_replied(self, desk, engine, clock):
        """AC-F7-07 (BR-F7-08): a linked ticket never reaches ai-engine, so no proposal can cite
        an approved page."""
        incident, tickets = outage(desk, engine)
        late = arrive(desk["lan"], engine, VPN)

        for ticket in [*tickets[-1:], late]:
            decision = RoutingDecision.objects.get(ticket=ticket)
            assert (decision.branch, decision.reason_code) == ("escalate", "mass_incident")
        assert late.public_id not in engine.analysed
        assert not RoutingDecision.objects.filter(branch="auto_reply").exists()

    def test_late_joiner_sees_the_latest_update_at_once(self, desk, engine, clock, api_as):
        """AC-F7-04 (BR-F7-04, BR-F7-05)."""
        incident, _ = confirmed(desk, engine)
        eta = vn(2026, 10, 23, 17, 30)
        say(desk, incident, eta=eta)
        newcomer = desk["chi"]

        late = arrive(newcomer, engine, VPN)

        assert late.incident_id == incident.id
        assert not ReviewItem.objects.filter(ticket=late).exists()
        assert TicketComment.objects.filter(ticket=late, broadcast__isnull=False).count() == 1
        banner = api_as(newcomer).get(f"/api/requester/tickets/{late.public_id}").json()["incident"]
        assert banner["title"] == "VPN công ty gián đoạn"
        assert banner["last_update"] == "VPN đang gián đoạn, đang xử lý."
        assert banner["eta"].startswith("2026-10-23T10:30")

    def test_a_late_joiner_is_attached_with_every_flag_off(self, desk, engine, clock):
        """ADR-0051 decision 2: the attach has no flag."""
        flags_off(*FlagBranch)
        incident, _ = confirmed(desk, engine)
        say(desk, incident, eta=vn(2026, 10, 23, 17, 30))

        late = arrive(desk["chi"], engine, VPN)

        assert not ReviewItem.objects.filter(ticket=late).exists()
        assert TicketComment.objects.filter(ticket=late, broadcast__isnull=False).count() == 1
        assert resolution_clock(late).state == "paused"


class TestBroadcast:
    def test_broadcast_once_per_requester(self, desk, engine, clock):
        """AC-F7-03 (BR-F7-05): lan.nt has two linked tickets."""
        incident, tickets = confirmed(desk, engine)
        lans = [t for t in tickets if t.reporter_id == desk["lan"].id]
        assert len(lans) == 2

        sent = say(desk, incident, eta=vn(2026, 10, 23, 17, 30))

        lan_notices = Message.objects.filter(user=desk["lan"], event="incident.broadcast")
        assert sorted(lan_notices.values_list("channel", flat=True)) == ["email", "in_app"]
        assert sent.requesters_count == 3
        for ticket in lans:
            (comment,) = TicketComment.objects.filter(ticket=ticket, broadcast=sent)
            assert (comment.author_kind, comment.visibility) == ("system", "public")

    def test_the_first_broadcast_meets_response_clocks(self, desk, engine, clock):
        incident, tickets = confirmed(desk, engine)

        say(desk, incident)

        states = Clock.objects.filter(ticket__in=tickets, kind=ClockKind.RESPONSE.value)
        assert set(states.values_list("state", flat=True)) == {"met"}

    def test_broadcast_text_is_masked(self, desk, engine, clock):
        incident, tickets = confirmed(desk, engine)

        sent = say(desk, incident, text="Gọi 0912345678 nếu cần hỗ trợ")

        assert "0912345678" not in sent.body_vi_masked
        assert not TicketComment.objects.filter(body_masked__contains="0912345678").exists()

    def test_a_masking_failure_sends_nothing(self, desk, engine, clock, monkeypatch):
        """BR-F7-05: never toward "no PII found"."""
        from apps.incidents.models import IncidentBroadcast
        from apps.tickets.domain.masking import NERError

        incident, _ = confirmed(desk, engine)

        async def ner_down(*a, **kw):
            raise NERError("ner down")

        monkeypatch.setattr("apps.tickets.domain.masking.llm_ner", ner_down)
        with pytest.raises(IncidentError) as refused:
            say(desk, incident)

        assert refused.value.code == "mask_failed"
        assert not IncidentBroadcast.objects.exists()
        assert not Message.objects.filter(event="incident.broadcast").exists()

    def test_a_proposed_incident_cannot_broadcast(self, desk, engine, clock):
        incident, _ = outage(desk, engine)

        with pytest.raises(IncidentError) as refused:
            say(desk, incident)
        assert refused.value.code == "not_confirmed"

    def test_delivery_counts_per_broadcast(self, desk, engine, clock, api_as):
        incident, _ = confirmed(desk, engine)
        say(desk, incident)

        detail = api_as(desk["khoa"]).get(f"/api/incidents/{incident.public_id}").json()

        (shown,) = detail["broadcasts"]
        assert shown["delivery"]["requesters"] == 3
        assert len(detail["links"]) == 5


class TestResolve:
    def test_close_all_continues_after_refusal(self, desk, engine, clock, strict: StrictFlow):
        """AC-F7-05 (BR-F7-06): one ticket sits in a strict workflow with no way to `resolved`."""
        incident, tickets = confirmed(desk, engine, count=7)
        workflow_config.add_status(
            strict.workflow, StatusIn(name="Resolved", kind=StatusKind.COMPLETED)
        )
        stuck = put_in(tickets[3], strict.working)
        Ticket.objects.filter(pk=stuck.pk).update(assigned_to=desk["khoa"])

        result = incidents.resolve(
            incident.public_id, desk["duc"], "Đã thay chứng chỉ, VPN hoạt động lại.", True
        )

        assert len(result.closed) == 6
        assert result.failed == [{"ticket": stuck.public_id, "code": "transition_not_allowed"}]
        assert Message.objects.filter(
            user=desk["khoa"], event="incident.ticket_not_closed"
        ).exists()
        assert AuditLog.objects.filter(event="incident_ticket_closed").count() == 6
        for ticket in tickets:
            ticket.refresh_from_db()
        assert sum(t.resolved_at is not None for t in tickets) == 6

    def test_close_all_walks_a_strict_workflow_to_resolved(self, desk, engine, clock, strict):
        """From `pending_review`, the only way to `resolved` runs through `working`."""
        incident, tickets = confirmed(desk, engine)
        resolved = with_resolved(strict)
        for ticket in tickets:
            put_in(ticket, strict.review)

        result = incidents.resolve(incident.public_id, desk["duc"], "VPN hoạt động lại.", True)

        assert sorted(result.closed) == sorted(t.public_id for t in tickets)
        assert result.failed == [] and result.closing == []
        ticket = Ticket.objects.get(pk=tickets[0].pk)
        assert ticket.workflow_status == resolved
        assert {t.after_status for t in ticket.transfers.filter(trigger="action")} == {
            strict.working,
            resolved,
        }

    def test_close_all_writes_the_note_into_a_required_text_field(
        self, desk, engine, clock, strict
    ):
        incident, tickets = confirmed(desk, engine)
        resolved = with_resolved(strict)
        field = required_on(strict, resolved, "Resolution", FieldType.TEXTAREA)
        put_in(tickets[0], strict.working)

        result = incidents.resolve(incident.public_id, desk["duc"], "Đã thay chứng chỉ.", True)

        assert tickets[0].public_id in result.closed
        incident.refresh_from_db()
        assert field_values.of(tickets[0])[str(field.id)] == incident.resolution_note_masked

    def test_a_required_field_the_note_cannot_fill_refuses_before_any_move(
        self, desk, engine, clock, strict
    ):
        incident, tickets = confirmed(desk, engine)
        resolved = with_resolved(strict)
        required_on(strict, resolved, "Root cause", FieldType.SELECT, options=["Network", "App"])
        stuck = put_in(tickets[0], strict.review)

        result = incidents.resolve(incident.public_id, desk["duc"], "VPN hoạt động lại.", True)

        assert result.failed == [{"ticket": stuck.public_id, "code": "rule_violation"}]
        assert Ticket.objects.get(pk=stuck.pk).workflow_status == strict.review
        link = IncidentLink.objects.get(ticket=stuck)
        assert (link.close_state, link.close_code) == (CloseState.FAILED.value, "rule_violation")

    def test_a_ticket_waiting_on_an_action_is_closed_by_the_sweep(
        self, desk, engine, clock, strict, queue, webhooks
    ):
        incident, tickets = confirmed(desk, engine)
        with_resolved(strict)
        webhook_after_review(strict)
        waiting = put_in(tickets[0], strict.review)

        result = incidents.resolve(incident.public_id, desk["duc"], "VPN hoạt động lại.", True)

        assert result.closing == [waiting.public_id]
        assert Ticket.objects.get(pk=waiting.pk).workflow_status == strict.working
        queue.drain()
        assert incidents.sweep()["closing"] == 0
        assert Ticket.objects.get(pk=waiting.pk).resolved_at is not None
        assert IncidentLink.objects.get(ticket=waiting).close_state == CloseState.CLOSED.value
        assert AuditLog.objects.filter(
            event="incident_ticket_closed", ticket_id=waiting.id
        ).exists()

    def test_a_step_that_fails_after_resolve_is_listed_and_the_assignee_told(
        self, desk, engine, clock, strict, queue, webhooks
    ):
        incident, tickets = confirmed(desk, engine)
        with_resolved(strict)
        webhook_after_review(strict)
        webhooks.status = 500
        failing = put_in(tickets[0], strict.review)
        Ticket.objects.filter(pk=failing.pk).update(assigned_to=desk["khoa"])

        incidents.resolve(incident.public_id, desk["duc"], "VPN hoạt động lại.", True)
        queue.drain()
        incidents.sweep()

        link = IncidentLink.objects.get(ticket=failing)
        assert link.close_state == CloseState.FAILED.value
        assert link.close_code
        assert Ticket.objects.get(pk=failing.pk).resolved_at is None
        assert Message.objects.filter(
            user=desk["khoa"], event="incident.ticket_not_closed"
        ).exists()

    def test_reopening_stops_close_all(self, desk, engine, clock, strict, queue, webhooks):
        incident, tickets = confirmed(desk, engine)
        with_resolved(strict)
        webhook_after_review(strict)
        waiting = put_in(tickets[0], strict.review)
        incidents.resolve(incident.public_id, desk["duc"], "VPN hoạt động lại.", True)

        incidents.reopen(incident.public_id, desk["duc"], "VPN lại gián đoạn.")
        queue.drain()
        incidents.sweep()

        assert Ticket.objects.get(pk=waiting.pk).workflow_status == strict.working

    def test_close_all_sends_no_per_ticket_resolved_notice(self, desk, engine, clock):
        incident, tickets = confirmed(desk, engine)

        incidents.resolve(incident.public_id, desk["duc"], "VPN hoạt động lại.", True)

        assert not Message.objects.filter(event="ticket.resolved").exists()
        assert Message.objects.filter(user=desk["lan"], event="incident.broadcast").exists()

    def test_resolve_needs_a_note(self, desk, engine, clock):
        incident, _ = confirmed(desk, engine)

        with pytest.raises(IncidentError) as refused:
            incidents.resolve(incident.public_id, desk["duc"], " ", True)
        assert refused.value.code == "reason_required"


def with_resolved(strict: StrictFlow):
    """Adds `resolved` to the strict workflow, reached from `working`."""
    resolved = workflow_config.add_status(
        strict.workflow, StatusIn(name="Resolved", kind=StatusKind.COMPLETED)
    )
    workflow_config.add_transition(
        strict.workflow,
        TransitionIn(
            from_status_id=strict.working.id,
            to_status_id=resolved.id,
            name="working->resolved",
            is_bidirectional=False,
        ),
    )
    return resolved


def required_on(strict: StrictFlow, resolved, name: str, kind: FieldType, **kw):
    """A field the move from `working` to `resolved` requires."""
    field = workflow_config.add_field(strict.workflow, FieldIn(name=name, field_type=kind, **kw))
    workflow_config.update_transition(
        strict.working.outgoing.get(to_status=resolved),
        TransitionPatch(rules=[RuleIn(field_id=field.id, rule=RuleCode.REQUIRED)]),
    )
    return field


def webhook_after_review(strict: StrictFlow) -> None:
    """A webhook the move from `pending_review` to `working` calls once it is made."""
    workflow_config.update_transition(
        strict.review.outgoing.get(to_status=strict.working),
        TransitionPatch(
            actions=actions(
                {
                    "action": "call_webhook",
                    "params": {"url": "http://localhost/x"},
                    "position": "after",
                }
            )
        ),
    )


class TestClocks:
    def test_linked_clock_paused_while_confirmed(self, desk, engine, clock):
        """AC-F7-10 (BR-F7-07)."""
        incident, tickets = outage(desk, engine)
        ticket = tickets[0]
        assert resolution_clock(ticket).state == "running"

        incidents.confirm(incident.public_id, desk["duc"], "VPN công ty gián đoạn", "network", "")
        assert resolution_clock(ticket).state == "paused"

        clock.now += timedelta(minutes=30)
        incidents.resolve(incident.public_id, desk["duc"], "VPN hoạt động lại.", False)
        assert resolution_clock(ticket).state == "running"

    def test_unlink_resumes_the_clock_and_returns_to_review(self, desk, engine, clock):
        """UC-F7-05 (BR-F7-07)."""
        incident, tickets = confirmed(desk, engine)
        ticket = tickets[0]

        incidents.unlink(incident.public_id, ticket.public_id, desk["duc"], "Không liên quan")

        assert resolution_clock(ticket).state == "running"
        assert ReviewItem.objects.filter(
            ticket=ticket, state="pending", queue="low_confidence"
        ).exists()

    def test_the_incident_has_its_own_p1_clock(self, desk, engine, clock):
        """AC-F7-08 (BR-F7-10): confirmed on a Saturday, counted 24×7."""
        clock.set(2026, 10, 24, 8, 50)
        incident, _ = outage(desk, engine)
        clock.set(2026, 10, 24, 8, 55)
        incidents.confirm(incident.public_id, desk["duc"], "VPN công ty gián đoạn", "network", "")
        incident.refresh_from_db()
        assert incident.target_resolve_at == vn(2026, 10, 24, 12, 55)

        clock.set(2026, 10, 24, 12, 56)
        assert incidents.sweep()["breached"] == 1
        assert incidents.sweep()["breached"] == 0
        assert Message.objects.filter(user=desk["huy"], event="incident.sla_breached").count() == 2


class TestApi:
    def test_declare_by_hand_is_confirmed(self, desk, engine, clock, api_as):
        """UC-F7-02."""
        ticket = arrive(desk["lan"], engine, VPN)

        made = api_as(desk["duc"]).post(
            "/api/incidents",
            {
                "title": "Mất kết nối VPN",
                "category": "network",
                "service": "VPN",
                "ticket_ids": [ticket.public_id],
                "broadcast": {"body_vi": "Đang kiểm tra VPN.", "eta_unknown": True},
            },
            content_type="application/json",
        )

        assert made.status_code == 201
        body = made.json()
        assert (body["status"], body["detected_by"], body["ticket_count"]) == (
            "confirmed",
            "human",
            1,
        )
        assert body["broadcasts"][0]["eta_unknown"] is True
        assert AuditLog.objects.filter(event="incident_declared").count() == 1

    def test_an_incident_in_an_unknown_category_is_refused_and_declares_nothing(
        self, desk, engine, clock, api_as
    ):
        refused = api_as(desk["duc"]).post(
            "/api/incidents",
            {"title": "Facilities down", "category": "facilities", "service": "", "ticket_ids": []},
            content_type="application/json",
        )

        assert refused.status_code == 422
        assert refused.json()["code"] == "unknown_category"
        assert not Incident.objects.exists()
        assert not AuditLog.objects.filter(event="incident_declared").exists()

    def test_unlink_by_the_assignee_through_the_api(self, desk, engine, clock, api_as):
        incident, tickets = confirmed(desk, engine)
        Ticket.objects.filter(pk=tickets[0].pk).update(assigned_to=desk["khoa"])

        refused = api_as(desk["khoa"]).delete(
            f"/api/incidents/{incident.public_id}/links/{tickets[1].public_id}",
            {"reason": "khác"},
            content_type="application/json",
        )
        done = api_as(desk["khoa"]).delete(
            f"/api/incidents/{incident.public_id}/links/{tickets[0].public_id}",
            {"reason": "Không liên quan"},
            content_type="application/json",
        )

        assert refused.status_code == 403
        assert done.status_code == 204

    def test_requesters_cannot_read_incidents(self, desk, api_as):
        assert api_as(desk["lan"]).get("/api/incidents").status_code == 403

    def test_reopen_holds_clocks_again(self, desk, engine, clock):
        incident, tickets = confirmed(desk, engine)
        incidents.resolve(incident.public_id, desk["duc"], "VPN hoạt động lại.", False)
        assert resolution_clock(tickets[0]).state == "running"

        incidents.reopen(incident.public_id, desk["duc"], "Lỗi quay lại")

        assert resolution_clock(tickets[0]).state == "paused"

    def test_resolved_incidents_close_after_a_week(self, desk, engine, clock):
        incident, _ = confirmed(desk, engine)
        incidents.resolve(incident.public_id, desk["duc"], "VPN hoạt động lại.", True)

        clock.now += timedelta(days=8)
        assert incidents.sweep()["closed"] == 1

        incident.refresh_from_db()
        assert incident.status == "closed"


def test_near_vectors_are_similar_and_axes_are_not():
    from math import sqrt

    a, b, c = near(VPN), near(VPN), near(PRINTER)
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = sqrt(sum(x * x for x in a)) * sqrt(sum(x * x for x in b))
    assert dot / norm > 0.85
    assert sum(x * y for x, y in zip(a, c, strict=True)) == 0


class TestSubscriberEvents:
    """The incident events webhook subscribers get (F18 step 5)."""

    def subscribe(self, desk, *events: str) -> None:
        from apps.notifications.services.configuration import config

        config.subscribe(
            desk["duc"],
            {
                "name": "n8n",
                "url": "http://localhost:5678/hook",
                "events": list(events),
                "secret": "a-long-enough-secret",
            },
        )

    def bodies(self, event: str) -> list[dict]:
        import json

        from apps.notifications.models import Message

        return [
            json.loads(m.body)
            for m in Message.objects.filter(event=event, channel="webhook").order_by("created_at")
        ]

    def test_confirming_and_resolving_raise_one_event_each(self, desk, engine, clock):
        self.subscribe(desk, "incident.confirmed", "incident.resolved", "incident.ticket_linked")

        incident, tickets = confirmed(desk, engine)
        incidents.resolve(incident.public_id, desk["duc"], "VPN đã ổn định", close_all=False)

        (confirmed_body,) = self.bodies("incident.confirmed")
        assert confirmed_body["ticket"] is None
        assert confirmed_body["data"]["incident"] == incident.public_id
        assert confirmed_body["data"]["status"] == "confirmed"
        (resolved_body,) = self.bodies("incident.resolved")
        assert resolved_body["data"]["status"] == "resolved"
        linked = {b["ticket"]["id"] for b in self.bodies("incident.ticket_linked")}
        assert linked == {t.public_id for t in tickets}


def test_broadcast_reports_via_agent_from_creating_audit_row(desk, engine, clock, api_as):
    from apps.audit.context import audit_context

    incident, _ = confirmed(desk, engine)
    human_sent = incidents.broadcast(incident.public_id, desk["duc"], body_vi="Đang kiểm tra.")
    with audit_context({"via": "agent"}):
        agent_sent = incidents.broadcast(incident.public_id, desk["duc"], body_vi="Đã xác định.")

    detail = api_as(desk["duc"]).get(f"/api/incidents/{incident.public_id}").json()
    by_id = {b["id"]: b for b in detail["broadcasts"]}
    assert by_id[str(human_sent.id)]["via_agent"] is False
    assert by_id[str(agent_sent.id)]["via_agent"] is True
