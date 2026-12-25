"""The cloud reads a Help Box ticket's report-time cues make about its context (ADR-0069): the
audit log, service health, the reporter's account and access, a project's quotas and the hosts'
room, and a server's placement, console and security groups, each within the reporter's own
projects and recorded as one `infra_queries` row."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from apps.accounts.models import User
from apps.infra.clients.backends import BackendNotFound, OpenStack, Params
from apps.infra.domain.context import (
    COMPUTE_BINARY,
    Access,
    Account,
    ApiKey,
    Change,
    Console,
    Headroom,
    Placement,
    Quota,
    Service,
)
from apps.infra.domain.resources import SecurityGroup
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

    def last_power_change(
        self, server_id: str, since: datetime, limit: int
    ) -> tuple[Change | None, bool]:
        """The last start, stop or reboot of the server that worked since `since`, and whether the
        log was read far enough back to say."""
        with self.read() as read:
            params: Params = {"target_id": server_id, "since": since.isoformat(), "limit": limit}
            events = self.get(read, "audit", "/events", params)["events"]
            found = [Change.of(e) for e in events]
            turned = [c for c in found if self.scope.reaches(c.project_id) and c.turned(server_id)]
            shown = read.shown(sorted(turned, key=lambda c: c.at)[-1:])
            return (shown[0] if shown else None), bool(shown) or len(events) < limit

    def request(self, request_id: str) -> Change | None:
        """The change the cloud recorded for `request_id`, when it is in the reporter's
        projects."""
        with self.read() as read:
            params: Params = {"request_id": request_id, "limit": 1}
            events = self.get(read, "audit", "/events", params)["events"]
            found = [Change.of(e) for e in events]
            shown = read.shown([c for c in found if self.scope.reaches(c.project_id)])
            return shown[0] if shown else None

    def events(self, since: datetime, limit: int) -> list[Change]:
        """Every change in each of the reporter's projects since `since`, at most `limit` per
        project."""
        with self.read() as read:
            found: list[Change] = []
            for project_id in sorted(self.scope.project_ids):
                params: Params = {
                    "project_id": project_id,
                    "since": since.isoformat(),
                    "limit": limit,
                }
                found += [
                    Change.of(e) for e in self.get(read, "audit", "/events", params)["events"]
                ]
            return read.shown([c for c in found if self.scope.reaches(c.project_id)])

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

    def access(self, reporter: User) -> Access | None:
        """The reporter's cloud user, its role in each of its projects and its API keys; None
        when they have no cloud user."""
        with self.read() as read:
            read.calls.append("GET identity /users")
            found = keystone_user(reporter, self.cloud)
            if found is None:
                return None
            user = self.get(read, "identity", f"/users/{found.id}")["user"]
            params: Params = {"user.id": found.id, "include_names": "true"}
            assignments = self.get(read, "identity", "/role_assignments", params)
            roles = [
                (str(a["scope"]["project"]["name"]), str(a["role"]["name"]))
                for a in assignments["role_assignments"]
                if self.scope.reaches(a["scope"]["project"]["id"])
            ]
            keys = self.get(read, "identity", f"/users/{found.id}/application_credentials")
            access = Access(
                user_id=found.id,
                user_name=str(user["name"]),
                roles=sorted(roles),
                keys=[
                    ApiKey(
                        str(k["name"]),
                        datetime.fromisoformat(k["expires_at"]) if k["expires_at"] else None,
                    )
                    for k in keys["application_credentials"]
                ],
            )
            return read.shown([access])[0]

    # ── a project's quotas and the hosts' room ──

    def quotas(self, project_id: str) -> list[Quota]:
        """The project's compute and storage limits, with what it uses of each."""
        with self.read() as read:
            self.require_reach(project_id, project_id)
            compute = self.get(read, "compute", f"/os-quota-sets/{project_id}/detail")
            storage = self.get(read, "volumev3", f"/os-quota-sets/{project_id}", {"usage": "true"})
            found = [
                Quota(name, int(row["limit"]), int(row["in_use"]))
                for answer in (compute, storage)
                for name, row in answer["quota_set"].items()
                if isinstance(row, dict)
            ]
            return read.shown(found)

    def headroom(self, zone: str | None) -> list[Headroom]:
        """What the compute hosts in `zone`, or in each zone when None, have free."""
        with self.read() as read:
            services = self.get(read, "compute", "/os-services")["services"]
            zone_of = {s["host"]: s["zone"] for s in services if s["binary"] == COMPUTE_BINARY}
            hypervisors = self.get(read, "compute", "/os-hypervisors/detail")["hypervisors"]
            by_zone: dict[str, list[dict[str, Any]]] = {}
            for h in hypervisors:
                where = zone_of.get(h["hypervisor_hostname"])
                if where is not None and (zone is None or where == zone):
                    by_zone.setdefault(where, []).append(h)
            found = []
            for where, hosts in sorted(by_zone.items()):
                up = [h for h in hosts if h["state"] == "up"]
                found.append(
                    Headroom(
                        zone=where,
                        hosts_up=len(up),
                        hosts=len(hosts),
                        vcpus_free=sum(int(h["vcpus"]) - int(h["vcpus_used"]) for h in up),
                        ram_free_mb=sum(int(h["memory_mb"]) - int(h["memory_mb_used"]) for h in up),
                    )
                )
            return read.shown(found)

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

    def security_groups(self, server_id: str) -> list[SecurityGroup]:
        """The security groups the server is in, with their rules."""
        with self.read() as read:
            server = self.get(read, "compute", f"/servers/{server_id}")["server"]
            self.require_reach(server["tenant_id"], server_id)
            names = {g["name"] for g in server.get("security_groups") or []}
            params: Params = {"project_id": server["tenant_id"]}
            groups = self.get(read, "network", "/v2.0/security-groups", params)["security_groups"]
            return read.shown([SecurityGroup.of(g) for g in groups if g["name"] in names])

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
