"""
The requester's chat ticket over HTTP. What can go wrong quietly here: one requester reading
another's ticket, or a chat ticket waiting on the requester instead of reaching support.
"""

import pytest

from apps.chat.services.conversations import conversations
from apps.chat.services.turns import subject_of
from apps.review.models import ReviewItem
from apps.tickets.models import Ticket, TicketSource
from apps.tickets.request_schema import TicketIn
from apps.tickets.services.intake import ticket_intake
from apps.tickets.services.pipeline import ticket_process
from apps.tickets.domain.patterns import PIILevel


@pytest.fixture
def ner_finds_nothing(monkeypatch):
    async def fake_ner(*a, **kw):
        return []

    monkeypatch.setattr("apps.tickets.domain.masking.llm_ner", fake_ner)


@pytest.fixture
def enqueued(monkeypatch):
    """Stands in for the Celery task; tests run the pipeline themselves."""
    ids: list[str] = []

    class Fake:
        def delay(self, ticket_id: str) -> None:
            ids.append(ticket_id)

    monkeypatch.setattr("apps.tickets.tasks.process_ticket", Fake())
    return ids


def submit_chat_ticket(reporter, message: str) -> str:
    conversation = conversations.for_turn(reporter, None)
    ticket = ticket_intake.submit(
        reporter=reporter,
        ticket_in=TicketIn(subject=subject_of(message), body=message),
        trace_id=None,
        source=TicketSource.CHAT,
        conversation=conversation,
    )
    conversations.after_submit(ticket)
    return ticket.public_id


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/chat/ask"),
        ("post", "/api/chat/tickets/TKT-1/clarify"),
        ("post", "/api/chat/tickets/TKT-1/create-ticket"),
        ("get", "/api/chat/tickets"),
        ("post", "/api/chat/conversations/00000000-0000-0000-0000-000000000000/end"),
    ],
)
def test_the_pre_agent_chat_routes_are_gone(employee_user, api_as, method, path):
    response = getattr(api_as(employee_user), method)(path, content_type="application/json")

    assert response.status_code in (404, 405)


@pytest.mark.django_db
def test_a_chat_ticket_goes_to_support_without_waiting_for_the_requester(
    employee_user, api_as, ner_finds_nothing, enqueued
):
    client = api_as(employee_user)
    public_id = submit_chat_ticket(employee_user, "My VPN keeps timing out since this morning")
    assert client.get(f"/api/chat/tickets/{public_id}").json()["state"] == "thinking"

    ticket_process(enqueued[0])

    assert client.get(f"/api/chat/tickets/{public_id}").json()["state"] == "with_support"
    assert Ticket.objects.get(public_id=public_id).status != "awaiting_requester"
    assert ReviewItem.objects.filter(ticket__public_id=public_id).count() == 1


@pytest.mark.django_db
class TestOwnership:
    def test_another_requesters_ticket_is_not_found(
        self, employee_user, technician_user, api_as, ner_finds_nothing, enqueued
    ):
        public_id = submit_chat_ticket(employee_user, "My VPN keeps timing out")
        ticket_process(enqueued[0])

        assert api_as(technician_user).get(f"/api/chat/tickets/{public_id}").status_code == 404

    def test_form_tickets_are_not_in_the_chat(self, employee_user, api_as):
        Ticket.objects.create(
            public_id="TKT-FORM-1",
            reporter=employee_user,
            subject_masked="s",
            body_masked="b",
            pii_level=PIILevel.ROUTINE.value,
        )

        assert api_as(employee_user).get("/api/chat/tickets/TKT-FORM-1").status_code == 404


@pytest.mark.django_db
def test_a_turn_names_the_status_a_person_moved_the_ticket_into(employee_user):
    from apps.chat.services.turns import chat_turn
    from apps.lifecycle.models import WorkflowStatus
    from apps.lifecycle.tests.conftest import make_ticket

    ticket = make_ticket(employee_user)
    assert ticket.workflow_status is not None
    ticket.enter_status(
        WorkflowStatus.objects.get(workflow=ticket.workflow_status.workflow, key="in_progress")
    )

    turn = chat_turn(ticket)

    assert turn.status_name == "In progress"
    assert turn.resolved is False


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["pending_review", "blocked", "escalated", "auto_routed"])
def test_a_turn_never_names_a_pipeline_status(employee_user, status):
    """A requester can't tell a blocked (e.g. injection) ticket from one waiting for review."""
    from apps.chat.services.turns import chat_turn
    from apps.lifecycle.tests.conftest import make_ticket
    from apps.lifecycle.domain.vocabulary import PipelineStatus

    turn = chat_turn(make_ticket(employee_user, at=PipelineStatus(status)))

    assert turn.status_name is None
