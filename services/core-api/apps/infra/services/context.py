"""The cloud reads a Help Box ticket's report-time cues make about its context (ADR-0066): the
audit log, service health, the reporter's account, and a server's placement and console, each
within the reporter's own projects and recorded as one `infra_queries` row."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from apps.accounts.models import User
from apps.infra.clients.backends import BackendNotFound, OpenStack, Params
from apps.infra.domain.context import Account, Change, Console, Placement, Service
from apps.infra.models import Customer, InfraBackend, InfraQueryKind
from apps.infra.services.recording import QueryLog, Read
from apps.infra.services.scope import InfraScope, keystone_user


class Context:
    """Reads the context of a ticket filed from the Help Box, as its cues see it."""

    def __init__(self, log: QueryLog, scope: InfraScope, cloud: OpenStack) -> None:
        self.log = log
        self.scope = scope
        self.cloud = cloud

    # ── the audit log ──

    def changes(self, target_id: str, since: datetime, limit: int) -> list[Change]:
        """The changes to `target_id`, or naming it, since `since`, newest first."""
        with self.read() as read:
            params: Params = {"target_id": target_id, "since": since.isoformat(), "limit": limit}
            events = self.get(read, "audit", "/events", params)["events"]
            found = [Change.of(e) for e in events]
            return read.shown([c for c in found if self.scope.reaches(c.project_id)])

    def failed_request(self, request_id: str) -> Change | None:
        """The change the cloud recorded for `request_id`, when it is in the reporter's
        projects."""
        with self.read() as read:
            params: Params = {"request_id": request_id, "limit": 1}
            events = self.get(read, "audit", "/events", params)["events"]
            found = [Change.of(e) for e in events]
            shown = read.shown([c for c in found if self.scope.reaches(c.project_id)])
            return shown[0] if shown else None

    # ── health ──

    def services(self) -> list[Service]:
        """The compute, storage and network services and whether each is up."""
        with self.read() as read:
            compute = self.get(read, "compute", "/os-services")["services"]
            storage = self.get(read, "volumev3", "/os-services")["services"]
            agents = self.get(read, "network", "/v2.0/agents")["agents"]
            found = [
                Service(s["binary"], s["host"], s["zone"], s["state"] == "up")
                for s in (*compute, *storage)
            ] + [
                Service(a["binary"], a["host"], a["availability_zone"], a["alive"]) for a in agents
            ]
            return read.shown(found)

    # ── the account ──

    def account(self, reporter: User) -> Account:
        """The reporter's customer company and whether their cloud domain is enabled."""
        with self.read() as read:
            read.calls.append("GET identity /users")
            found = keystone_user(reporter, self.cloud)
            if found is None:
                return read.shown([Account(None, None, None)])[0]
            domain = self.get(read, "identity", f"/domains/{found.domain_id}")["domain"]
            customer = Customer.objects.filter(keystone_domain_id=found.domain_id).first()
            account = Account(
                customer.name if customer else None,
                customer.tier if customer else None,
                bool(domain["enabled"]),
            )
            return read.shown([account])[0]

    # ── a server ──

    def placement(self, server_id: str) -> Placement:
        """The server's host, zone and fault."""
        with self.read() as read:
            server = self.get(read, "compute", f"/servers/{server_id}")["server"]
            self.require_reach(server["tenant_id"], server_id)
            fault = server.get("fault") or {}
            placement = Placement(
                host=str(server["OS-EXT-SRV-ATTR:host"]),
                zone=str(server["OS-EXT-AZ:availability_zone"]),
                fault_message=str(fault.get("message", "")),
                fault_details=str(fault.get("details", "")),
            )
            return read.shown([placement])[0]

    def console(self, server_id: str, lines: int) -> Console:
        """The last `lines` lines of the server's console, each masked or withheld."""
        with self.read() as read:
            server = self.get(read, "compute", f"/servers/{server_id}")["server"]
            self.require_reach(server["tenant_id"], server_id)
            path = f"/servers/{server_id}/action"
            read.calls.append(f"POST compute {path} os-getConsoleOutput")
            output = self.cloud.post("compute", path, {"os-getConsoleOutput": {"length": lines}})
            text = str(output["output"]).splitlines()[-lines:]
            return read.shown([Console(text)])[0]

    # ── a volume ──

    def volume(self, volume_id: str) -> tuple[str, str | None]:
        """The volume's status and zone."""
        with self.read() as read:
            volume = self.get(read, "volumev3", f"/volumes/{volume_id}")["volume"]
            self.require_reach(volume["os-vol-tenant-attr:tenant_id"], volume_id)
            read.rows = 1
            return str(volume["status"]), volume.get("availability_zone")

    # ── how a read runs ──

    def get(self, read: Read, service: str, path: str, params: Params | None = None) -> Any:
        read.calls.append(f"GET {service} {path}" + (f"?{urlencode(params)}" if params else ""))
        return self.cloud.get(service, path, params)

    def require_reach(self, project_id: str, resource_id: str) -> None:
        if not self.scope.reaches(project_id):
            raise BackendNotFound(resource_id)

    @contextmanager
    def read(self) -> Iterator[Read]:
        with self.log.read(
            InfraBackend.CLOUD, InfraQueryKind.RESOURCE, self.scope.narrowed_to(None)
        ) as read:
            yield read
