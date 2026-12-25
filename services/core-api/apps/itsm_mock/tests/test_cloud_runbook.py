"""Staff runs of a cloud runbook: only on a server the ticket's hand-off linked, by someone who may
change the cloud, sent once (F23 BR-F23-23, ADR-0083)."""

from __future__ import annotations

from typing import Any

import pytest
from cloud_sim.cloud import ServerStatus
from cloud_sim.faults import FaultKind
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.infra.domain.vocabulary import CueRunOutcome, ResourceKind, ResourceSource
from apps.infra.models import CueRun, TicketResource
from apps.infra.tests.conftest import CloudSim, cloud_sim, ner  # noqa: F401
from apps.itsm_mock.clients.executors import RunbookError, RunbookRefusal
from apps.itsm_mock.models import ExecutionState, RunbookExecution
from apps.itsm_mock.services.runbooks import runbooks
from apps.itsm_mock.tests.conftest import approve_catalog
from apps.lifecycle.models import Transfer
from apps.lifecycle.tests.conftest import make_ticket
from apps.reports.services.runbooks import runbook_reports
from apps.tickets.models import Ticket

pytestmark = pytest.mark.django_db

CODE = "RB-START-SERVER"


@pytest.fixture(autouse=True)
def _quiet(ner, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from apps.itsm_mock import tasks

    monkeypatch.setattr(tasks.execute, "delay", lambda *a: None)


@pytest.fixture
def server(cloud_sim: CloudSim) -> str:  # noqa: F811
    """db-01, stopped."""
    found = cloud_sim.id_of("servers", "db-01")
    cloud_sim.cloud.servers[found].status = ServerStatus.SHUTOFF
    return found


@pytest.fixture
def ticket(employee_user: User, manager_user: User, server: str) -> Ticket:
    """An open ticket whose hand-off linked `server`, with the runbook on."""
    approve_catalog(manager_user, CODE)
    ticket = make_ticket(employee_user)
    link(ticket, server)
    return ticket


def link(ticket: Ticket, server_id: str) -> None:
    transfer = Transfer.objects.filter(ticket=ticket).order_by("-created_at").first()
    if transfer is None:
        transfer = Transfer.objects.create(ticket=ticket)
    run = CueRun.objects.create(
        ticket=ticket,
        transfer=transfer,
        outcome=CueRunOutcome.DONE.value,
        finished_at=timezone.now(),
    )
    TicketResource.objects.create(
        run=run,
        seq=0,
        project_id="p",
        kind=ResourceKind.SERVER.value,
        resource_id=server_id,
        name="db-01",
        source=ResourceSource.NAMED.value,
    )


def ran(ticket: Ticket, actor: User, server_id: str) -> RunbookExecution:
    queued = runbooks.execute_on_ticket(ticket.public_id, CODE, actor, {"server_id": server_id})
    assert runbooks.run(queued.id) is not None
    queued.refresh_from_db()
    return queued


def refused(ticket: Ticket, actor: User, payload: dict[str, Any]) -> RunbookError:
    with pytest.raises(RunbookError) as e:
        runbooks.execute_on_ticket(ticket.public_id, CODE, actor, payload)
    assert not RunbookExecution.objects.exists()
    return e.value


def test_a_staff_run_starts_the_server_once_in_their_name(
    technician_user,
    manager_user,
    ticket,
    server,
    cloud_sim,  # noqa: F811
):
    execution = ran(ticket, technician_user, server)

    assert (execution.state, execution.external_ref) == (ExecutionState.SUCCEEDED.value, server)
    assert cloud_sim.changes() == [f"POST /compute/v2.1/servers/{server}/action"]
    row = AuditLog.objects.get(event="infra_change")
    assert (row.actor_type, row.actor_id) == ("human", technician_user.id)
    assert row.payload["runbook"] == CODE
    assert runbooks.run(execution.id) is None
    assert len(cloud_sim.changes()) == 1


def test_a_run_is_not_also_counted_as_a_fix_by_hand(technician_user, manager_user, ticket, server):
    ran(ticket, technician_user, server)

    total = runbook_reports.report(manager_user, 7).total

    assert (total.by_staff, total.by_hand) == (1, 0)


def test_a_lost_answer_is_unknown_and_never_sent_again(technician_user, ticket, server, cloud_sim):  # noqa: F811
    cloud_sim.lose_answers()

    execution = ran(ticket, technician_user, server)

    assert execution.state == ExecutionState.UNKNOWN.value
    with pytest.raises(RunbookError) as again:
        runbooks.execute_on_ticket(ticket.public_id, CODE, technician_user, {"server_id": server})
    assert again.value.code is RunbookRefusal.EXECUTION_EXISTS
    assert len(cloud_sim.changes()) == 1


def test_a_start_the_cloud_refuses_is_failed(technician_user, ticket, server, cloud_sim):  # noqa: F811
    cloud_sim.cloud.servers[server].status = ServerStatus.ACTIVE

    execution = ran(ticket, technician_user, server)

    assert execution.state == ExecutionState.FAILED.value
    assert execution.error


def test_a_ticket_resolved_before_the_worker_ran_starts_nothing(
    technician_user,
    ticket,
    server,
    cloud_sim,  # noqa: F811
):
    queued = runbooks.execute_on_ticket(
        ticket.public_id, CODE, technician_user, {"server_id": server}
    )
    Ticket.objects.filter(pk=ticket.pk).update(resolved_at=timezone.now())

    finished = runbooks.run(queued.id)

    assert finished is not None and finished.state == ExecutionState.FAILED.value
    assert cloud_sim.changes() == []


@pytest.mark.parametrize("server_id", ["another-server", ["db-01"], {"id": 1}])
def test_a_server_the_hand_off_did_not_link_is_refused(technician_user, ticket, server_id):
    error = refused(ticket, technician_user, {"server_id": server_id})
    assert error.code is RunbookRefusal.SERVER_NOT_LINKED


def test_a_run_naming_no_server_is_refused(technician_user, ticket):
    assert refused(ticket, technician_user, {}).code is RunbookRefusal.MISSING_FIELDS


def test_someone_who_may_not_change_the_cloud_neither_sees_nor_runs_it(
    security_user, ticket, server
):
    assert CODE not in [
        r.code for r in runbooks.ticket_panel(ticket.public_id, security_user).catalog
    ]
    error = refused(ticket, security_user, {"server_id": server})
    assert error.code in {RunbookRefusal.CANNOT_OPERATE, RunbookRefusal.EXECUTOR_NOT_STAFF}


def test_the_ticket_offers_the_runbook_with_its_linked_servers(
    api_as, technician_user, ticket, server
):
    body = api_as(technician_user).get(f"/api/itsm/tickets/{ticket.public_id}/runbooks").json()

    (offered,) = [r for r in body["catalog"] if r["code"] == CODE]
    assert offered["run_fields"] == ["server_id"]
    assert body["servers"] == [{"resource_id": server, "name": "db-01"}]


def test_a_staff_reboot_recovers_a_server_that_crashed_once(
    technician_user,
    manager_user,
    employee_user,
    cloud_sim,  # noqa: F811
):
    server_id = cloud_sim.id_of("servers", "app-01")
    cloud_sim.cloud.add_fault(FaultKind.CRASH_LOOP, server_id, {"once": True})
    approve_catalog(manager_user, "RB-REBOOT-SERVER")
    ticket = make_ticket(employee_user)
    link(ticket, server_id)

    queued = runbooks.execute_on_ticket(
        ticket.public_id, "RB-REBOOT-SERVER", technician_user, {"server_id": server_id}
    )
    runbooks.run(queued.id)

    queued.refresh_from_db()
    assert queued.state == ExecutionState.SUCCEEDED.value
    assert AuditLog.objects.get(event="infra_change").payload["change"] == "hard_reboot"
    assert not cloud_sim.cloud.has_fault(FaultKind.CRASH_LOOP, server_id)
