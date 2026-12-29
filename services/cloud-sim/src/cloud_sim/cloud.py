"""The simulated cloud's state: its inventory, the changes in progress and the faults injected."""

from __future__ import annotations

import ipaddress
import threading
import uuid
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from cloud_sim.faults import TARGETS, Fault, FaultKind, Target
from cloud_sim.seed import Seed

Clock = Callable[[], datetime]

_RULE_DIRECTIONS = frozenset({"ingress", "egress"})
_RULE_ETHERTYPES = frozenset({"IPv4", "IPv6"})
_RULE_PROTOCOLS = frozenset({"tcp", "udp", "icmp"})
_DEVICE_LETTERS = "bcdefghijklmnopqrstuvwxyz"
# The audit events the cloud keeps, newest last.
_EVENTS_KEPT = 2000


class ServerStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SHUTOFF = "SHUTOFF"
    REBOOT = "REBOOT"
    HARD_REBOOT = "HARD_REBOOT"
    ERROR = "ERROR"


class VolumeStatus(StrEnum):
    AVAILABLE = "available"
    IN_USE = "in-use"
    DETACHING = "detaching"


class NotFound(Exception):
    """No resource of this kind has this id."""

    def __init__(self, kind: str, id: str) -> None:
        super().__init__(f"{kind} {id} could not be found")
        self.kind = kind


class Conflict(Exception):
    """The resource's state does not allow the change."""


class Invalid(Exception):
    """The request names a change the cloud cannot make."""


class Suspended(Exception):
    """The resource's account is suspended, so the cloud refuses changes to it."""


class Outcome(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"


@dataclass(frozen=True)
class Event:
    """One change made, or refused, in the cloud: what its audit log records."""

    id: str
    at: datetime
    request_id: str
    project_id: str
    target_type: str
    target_id: str
    target_name: str
    action: str
    outcome: Outcome
    user_id: str
    user_name: str
    detail: str
    # Other resources the change touches, such as the servers a security group guards.
    related_ids: tuple[str, ...] = ()
    status: int | None = None
    # The address the request came from, when the cloud knows it.
    source_ip: str = ""


@dataclass
class Host:
    name: str
    zone: str
    vcpus: int = 48
    ram_mb: int = 196608


# Each project's limits unless its seed sets others: Nova's and Cinder's quota names.
DEFAULT_QUOTAS = {"instances": 20, "cores": 80, "ram": 262144, "volumes": 20, "gigabytes": 4000}


@dataclass(frozen=True)
class Credential:
    id: str
    name: str
    expires_at: datetime | None


@dataclass
class Domain:
    id: str
    name: str


@dataclass
class Project:
    id: str
    name: str
    domain_id: str
    environment: str
    quotas: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_QUOTAS))


@dataclass
class User:
    id: str
    name: str
    domain_id: str
    subject: str | None
    password: str | None = None
    system_admin: bool = False
    role: str = "member"
    credentials: list[Credential] = field(default_factory=list)


@dataclass
class Flavor:
    name: str
    vcpus: int
    ram_mb: int
    disk_gb: int


@dataclass
class Server:
    id: str
    name: str
    project_id: str
    host: str
    flavor: Flavor
    workload: str
    security_groups: list[str]
    port_id: str
    network_id: str
    ip: str
    mac: str
    created: datetime
    calls: str | None = None
    status: ServerStatus = ServerStatus.ACTIVE
    # The status a reboot, start or stop ends in, and when.
    settles_to: ServerStatus | None = None
    settles_at: datetime | None = None
    updated: datetime | None = None

    @property
    def task_state(self) -> str | None:
        """The action in progress, as Nova names it."""
        if self.settles_at is None:
            return None
        if self.status is ServerStatus.REBOOT:
            return "rebooting"
        if self.status is ServerStatus.HARD_REBOOT:
            return "rebooting_hard"
        return "powering-off" if self.settles_to is ServerStatus.SHUTOFF else "powering-on"


@dataclass
class Volume:
    id: str
    name: str
    project_id: str
    size_gb: int
    iops_quota: int
    created: datetime
    server_id: str | None = None
    device: str | None = None
    status: VolumeStatus = VolumeStatus.AVAILABLE
    settles_at: datetime | None = None


@dataclass
class Network:
    id: str
    name: str
    project_id: str
    subnet_id: str
    cidr: str


@dataclass(frozen=True)
class Rule:
    id: str
    group_id: str
    project_id: str
    direction: str
    protocol: str | None
    port_min: int | None
    port_max: int | None
    remote_ip_prefix: str | None
    ethertype: str = "IPv4"

    def check(self) -> None:
        """Refuses a rule Neutron would refuse."""
        if not isinstance(self.direction, str) or self.direction not in _RULE_DIRECTIONS:
            raise Invalid(f"Invalid direction {self.direction!r}")
        if not isinstance(self.ethertype, str) or self.ethertype not in _RULE_ETHERTYPES:
            raise Invalid(f"Invalid ethertype {self.ethertype!r}")
        if self.protocol is not None and (
            not isinstance(self.protocol, str) or self.protocol not in _RULE_PROTOCOLS
        ):
            raise Invalid(f"Protocol {self.protocol!r} is not supported")
        for port in (self.port_min, self.port_max):
            if port is not None and (not _is_int(port) or not 1 <= port <= 65535):
                raise Invalid(f"Invalid port {port!r}")
        if (
            self.port_min is not None
            and self.port_max is not None
            and self.port_min > self.port_max
        ):
            raise Invalid("port_range_min must be <= port_range_max")
        if self.remote_ip_prefix is not None:
            try:
                ipaddress.ip_network(str(self.remote_ip_prefix))
            except ValueError:
                raise Invalid(f"Invalid remote_ip_prefix {self.remote_ip_prefix!r}") from None

    def same_as(self, other: Rule) -> bool:
        """Whether both rules allow the same traffic."""
        return (
            self.direction,
            self.protocol,
            self.port_min,
            self.port_max,
            self.remote_ip_prefix,
            self.ethertype,
        ) == (
            other.direction,
            other.protocol,
            other.port_min,
            other.port_max,
            other.remote_ip_prefix,
            other.ethertype,
        )


@dataclass
class SecurityGroup:
    id: str
    name: str
    project_id: str
    rules: list[Rule] = field(default_factory=list)


class Cloud:
    """The whole simulated cloud, safe to read and change from several threads."""

    def __init__(
        self,
        seed: Seed,
        *,
        clock: Clock,
        transition_sec: float,
        service_user: str,
        service_password: str,
    ) -> None:
        self._seed = seed
        self._clock = clock
        self._transition = timedelta(seconds=transition_sec)
        self._service = (service_user, service_password)
        self._lock = threading.RLock()
        self.region = seed.region
        self.events: deque[Event] = deque(maxlen=_EVENTS_KEPT)
        self.reset()

    # --- reading ---

    @contextmanager
    def reading(self) -> Iterator[Cloud]:
        """Holds the cloud still, with every finished change applied, while the caller reads."""
        with self._lock:
            self.settle()
            yield self

    def now(self) -> datetime:
        """The simulator's current time."""
        return self._clock()

    def project(self, project_id: str) -> Project:
        return self._find(self.projects, project_id, "Project")

    def server(self, server_id: str) -> Server:
        return self._find(self.servers, server_id, "Server")

    def volume(self, volume_id: str) -> Volume:
        return self._find(self.volumes, volume_id, "Volume")

    def network(self, network_id: str) -> Network:
        return self._find(self.networks, network_id, "Network")

    def security_group(self, group_id: str) -> SecurityGroup:
        return self._find(self.security_groups, group_id, "Security group")

    def user(self, user_id: str) -> User:
        return self._find(self.users, user_id, "User")

    def rule(self, rule_id: str) -> Rule:
        for group in self.security_groups.values():
            for rule in group.rules:
                if rule.id == rule_id:
                    return rule
        raise NotFound("Security group rule", rule_id)

    def status_of(self, server: Server) -> ServerStatus:
        """The status Nova shows: a crash-looping server shows ERROR."""
        if server.status is ServerStatus.ACTIVE and self.has_fault(FaultKind.CRASH_LOOP, server.id):
            return ServerStatus.ERROR
        return server.status

    def is_up(self, server: Server) -> bool:
        """Whether the server's guest is running and answering."""
        return (
            self.status_of(server) is ServerStatus.ACTIVE
            and not self.has_fault(FaultKind.SERVER_HUNG, server.id)
            and self.host_is_up(server.host)
        )

    def host_is_up(self, host: str) -> bool:
        return not self.has_fault(FaultKind.HOST_DOWN, host)

    def zone_of(self, server: Server) -> str:
        return self.hosts[server.host].zone

    def volume_zone(self, volume: Volume) -> str:
        """The zone of the server the volume is attached to, else the region's first zone."""
        if volume.server_id is not None:
            return self.zone_of(self.servers[volume.server_id])
        return min(h.zone for h in self.hosts.values())

    def is_suspended(self, project_id: str) -> bool:
        """Whether the project's account is suspended."""
        project = self.projects.get(project_id)
        return project is not None and self.has_fault(
            FaultKind.ACCOUNT_SUSPENDED, project.domain_id
        )

    def tags_of(self, server: Server) -> list[str]:
        """The server's tags: its project's environment and its workload."""
        return [
            f"env:{self.projects[server.project_id].environment}",
            f"workload:{server.workload}",
        ]

    def guarded_by(self, group: SecurityGroup) -> list[Server]:
        """The servers the security group is applied to."""
        return [
            s
            for s in self.servers.values()
            if s.project_id == group.project_id and group.name in s.security_groups
        ]

    def record(self, event: Event) -> Event:
        """Adds one event to the audit log."""
        with self._lock:
            self.events.append(event)
        return event

    def find_events(
        self,
        *,
        project_id: str | None = None,
        target_ids: set[str] | None = None,
        since: datetime | None = None,
        request_id: str | None = None,
        limit: int,
    ) -> list[Event]:
        """The newest events matching every filter given, newest first."""
        with self._lock:
            found = [
                e
                for e in reversed(self.events)
                if (project_id is None or e.project_id == project_id)
                and (
                    target_ids is None
                    or e.target_id in target_ids
                    or bool(target_ids.intersection(e.related_ids))
                )
                and (since is None or e.at >= since)
                and (request_id is None or e.request_id == request_id)
            ]
        return found[:limit]

    def quota_usage(self, project_id: str) -> dict[str, int]:
        """What the project uses of each quota."""
        with self._lock:
            servers = [s for s in self.servers.values() if s.project_id == project_id]
            volumes = [v for v in self.volumes.values() if v.project_id == project_id]
            return {
                "instances": len(servers),
                "cores": sum(s.flavor.vcpus for s in servers),
                "ram": sum(s.flavor.ram_mb for s in servers),
                "volumes": len(volumes),
                "gigabytes": sum(v.size_gb for v in volumes),
            }

    def host_usage(self, host: str) -> tuple[int, int, int]:
        """The vCPUs and RAM the servers placed on `host` use, and how many there are."""
        with self._lock:
            placed = [s for s in self.servers.values() if s.host == host]
            return (
                sum(s.flavor.vcpus for s in placed),
                sum(s.flavor.ram_mb for s in placed),
                len(placed),
            )

    def record_change(
        self,
        target_id: str,
        action: str,
        detail: str,
        user_name: str | None,
        request_id: str,
        *,
        status: int = 202,
        source_ip: str = "",
    ) -> Event:
        """Records a change made outside the API core-api calls, such as in the cloud's own
        console, to a server, volume, network or security group, by a customer user or, with
        no name, the cloud's operators; a status of 400 or more records a refused one."""
        with self._lock:
            kind, row = self._target(target_id)
            user = next((u for u in self.users.values() if u.name == user_name), None)
            if user_name is not None and user is None:
                raise NotFound("User", user_name)
            related: tuple[str, ...] = ()
            if isinstance(row, SecurityGroup):
                related = tuple(s.id for s in self.guarded_by(row))
            elif isinstance(row, Server):
                related = tuple(v.id for v in self.volumes_of(row))
            return self.record(
                Event(
                    id=str(uuid.uuid4()),
                    at=self.now(),
                    request_id=request_id,
                    project_id=row.project_id,
                    target_type=kind,
                    target_id=target_id,
                    target_name=row.name,
                    action=action,
                    outcome=Outcome.FAILURE if status >= 400 else Outcome.SUCCESS,
                    user_id=user.id if user else "operator",
                    user_name=user.name if user else "cloud operations",
                    detail=detail,
                    related_ids=related,
                    status=status,
                    source_ip=source_ip,
                )
            )

    def _target(self, target_id: str) -> tuple[str, Server | Volume | Network | SecurityGroup]:
        tables: list[tuple[str, dict[str, Any]]] = [
            ("compute/server", self.servers),
            ("block-storage/volume", self.volumes),
            ("network/network", self.networks),
            ("network/security-group", self.security_groups),
        ]
        for kind, table in tables:
            if target_id in table:
                return kind, table[target_id]
        raise NotFound("Resource", target_id)

    def require_active(self, project_id: str) -> None:
        """Refuses a change to a project whose account is suspended."""
        if self.is_suspended(project_id):
            raise Suspended(f"Project {project_id} is disabled: its account is suspended")

    def volumes_of(self, server: Server) -> list[Volume]:
        return [v for v in self.volumes.values() if v.server_id == server.id]

    def network_of(self, server: Server) -> Network:
        """The network the server's one port is on."""
        return self.networks[server.network_id]

    def has_fault(self, kind: FaultKind, target_id: str | None) -> bool:
        return self.fault_on(kind, target_id) is not None

    def fault_on(self, kind: FaultKind, target_id: str | None) -> Fault | None:
        with self._lock:
            return next(
                (f for f in self.faults.values() if f.kind is kind and f.target_id == target_id),
                None,
            )

    def memberships(self, user_id: str) -> list[Project]:
        """The projects the user is a member of."""
        return [self.projects[p] for p in self.members.get(user_id, [])]

    def authenticate(self, username: str, password: str) -> User | None:
        """The service user, if the name and password are its own."""
        user = next((u for u in self.users.values() if u.name == username), None)
        if user is None or user.password is None or user.password != password:
            return None
        return user

    # --- changing ---

    def reboot(self, server_id: str, *, hard: bool) -> None:
        with self.reading():
            server = self.server(server_id)
            self.require_active(server.project_id)
            kind = "reboot" if not hard else "hard reboot"
            rebooting = {ServerStatus.REBOOT, ServerStatus.HARD_REBOOT}
            if not (hard and server.status in rebooting):
                _require_idle(server, kind)
            status = self.status_of(server)
            allowed = (
                {ServerStatus.ACTIVE, ServerStatus.ERROR, *rebooting}
                if hard
                else {ServerStatus.ACTIVE}
            )
            if status not in allowed:
                raise Conflict(f"Cannot '{kind}' instance {server_id} while it is in {status}")
            self._begin(
                server,
                ServerStatus.HARD_REBOOT if hard else ServerStatus.REBOOT,
                ServerStatus.ACTIVE,
            )
            if hard:
                self._clear(FaultKind.SERVER_HUNG, server.id)
                crash = self.fault_on(FaultKind.CRASH_LOOP, server.id)
                if crash is not None and crash.params.get("once") is True:
                    self._clear(FaultKind.CRASH_LOOP, server.id)

    def start(self, server_id: str) -> None:
        with self.reading():
            server = self.server(server_id)
            self.require_active(server.project_id)
            _require_idle(server, "start")
            if server.status is not ServerStatus.SHUTOFF:
                raise Conflict(
                    f"Cannot 'start' instance {server_id} while it is in {server.status}"
                )
            self._clear(FaultKind.SERVER_HUNG, server.id)
            self._begin(server, ServerStatus.SHUTOFF, ServerStatus.ACTIVE)

    def stop(self, server_id: str) -> None:
        with self.reading():
            server = self.server(server_id)
            self.require_active(server.project_id)
            _require_idle(server, "stop")
            status = self.status_of(server)
            if status not in {ServerStatus.ACTIVE, ServerStatus.ERROR}:
                raise Conflict(f"Cannot 'stop' instance {server_id} while it is in {status}")
            self._begin(server, server.status, ServerStatus.SHUTOFF)

    def attach(self, volume_id: str, server_id: str) -> Volume:
        with self.reading():
            volume, server = self.volume(volume_id), self.server(server_id)
            self.require_active(server.project_id)
            if volume.project_id != server.project_id:
                raise Invalid("The volume and the server are in different projects")
            if volume.status is not VolumeStatus.AVAILABLE:
                raise Conflict(f"Volume {volume_id} status must be available, is {volume.status}")
            _require_idle(server, "attach_volume")
            if server.status not in {ServerStatus.ACTIVE, ServerStatus.SHUTOFF}:
                raise Conflict(
                    f"Cannot attach to instance {server_id} while it is in {server.status}"
                )
            taken = {v.device for v in self.volumes_of(server)}
            free = next(
                (f"/dev/vd{c}" for c in _DEVICE_LETTERS if f"/dev/vd{c}" not in taken), None
            )
            if free is None:
                raise Conflict(f"Instance {server_id} has no free device name")
            volume.server_id, volume.status, volume.device = server.id, VolumeStatus.IN_USE, free
            return volume

    def detach(self, volume_id: str, server_id: str) -> None:
        with self.reading():
            volume = self.volume(volume_id)
            server = self.server(server_id)
            self.require_active(server.project_id)
            if volume.server_id != server_id:
                raise NotFound("Volume attachment", volume_id)
            if volume.status is not VolumeStatus.IN_USE:
                raise Conflict(f"Volume {volume_id} status must be in-use, is {volume.status}")
            _require_idle(server, "detach_volume")
            volume.status, volume.settles_at = VolumeStatus.DETACHING, self.now() + self._transition

    def add_rule(self, group_id: str, values: dict[str, Any]) -> Rule:
        with self.reading():
            group = self.security_group(group_id)
            self.require_active(group.project_id)
            rule = Rule(
                id=str(uuid.uuid4()),
                group_id=group.id,
                project_id=group.project_id,
                direction=values.get("direction", ""),
                protocol=values.get("protocol"),
                port_min=values.get("port_range_min"),
                port_max=values.get("port_range_max"),
                remote_ip_prefix=values.get("remote_ip_prefix"),
                ethertype=values.get("ethertype", "IPv4"),
            )
            rule.check()
            if any(rule.same_as(r) for r in group.rules):
                raise Conflict(f"Security group rule already exists in group {group.id}")
            group.rules.append(rule)
            return rule

    def remove_rule(self, rule_id: str) -> None:
        with self.reading():
            rule = self.rule(rule_id)
            self.require_active(rule.project_id)
            group = self.security_groups[rule.group_id]
            group.rules = [r for r in group.rules if r.id != rule_id]

    def add_fault(self, kind: FaultKind, target_id: str | None, params: dict[str, Any]) -> Fault:
        with self.reading():
            target = TARGETS[kind]
            if target is Target.API:
                target_id = None
            elif target_id is None:
                raise Invalid(f"{kind} needs a {target} id")
            else:
                finders: dict[Target, Callable[[str], object]] = {
                    Target.SERVER: self.server,
                    Target.VOLUME: self.volume,
                    Target.NETWORK: self.network,
                    Target.HOST: lambda name: self._find(self.hosts, name, "Host"),
                    Target.DOMAIN: lambda id: self._find(self.domains, id, "Domain"),
                }
                finders[target](target_id)
            if kind is FaultKind.API_SLOW and not _is_number(params.get("delay_sec"), low=0):
                raise Invalid("api_slow needs a delay_sec of 0 or more")
            if (
                kind is FaultKind.PACKET_LOSS
                and "ratio" in params
                and not _is_number(params["ratio"], low=0, high=1)
            ):
                raise Invalid("packet_loss's ratio must be a number from 0 to 1")
            fault = Fault(str(uuid.uuid4()), kind, target_id, self.now(), dict(params))
            self.faults[fault.id] = fault
            return fault

    def remove_fault(self, fault_id: str) -> None:
        with self._lock:
            if self.faults.pop(fault_id, None) is None:
                raise NotFound("Fault", fault_id)

    def settle(self) -> None:
        """Applies every change whose time has come."""
        with self._lock:
            now = self.now()
            for server in self.servers.values():
                if server.settles_at is not None and server.settles_at <= now:
                    assert server.settles_to is not None
                    server.status, server.updated = server.settles_to, server.settles_at
                    server.settles_to = server.settles_at = None
            for volume in self.volumes.values():
                if (
                    volume.status is VolumeStatus.DETACHING
                    and volume.settles_at is not None
                    and volume.settles_at <= now
                ):
                    volume.status, volume.server_id, volume.device = (
                        VolumeStatus.AVAILABLE,
                        None,
                        None,
                    )
                    volume.settles_at = None

    def reset(self) -> None:
        """Puts the cloud back to its seed, with no faults and an empty audit log."""
        with self._lock:
            self._load(self._seed)
            self.events.clear()

    # --- internals ---

    def _begin(self, server: Server, during: ServerStatus, after: ServerStatus) -> None:
        server.status, server.settles_to = during, after
        server.settles_at = self.now() + self._transition
        server.updated = self.now()
        if not self._transition:
            self.settle()

    def _clear(self, kind: FaultKind, target_id: str) -> None:
        for fault_id in [
            f.id for f in self.faults.values() if f.kind is kind and f.target_id == target_id
        ]:
            del self.faults[fault_id]

    def _find[T](self, table: dict[str, T], id: str, kind: str) -> T:
        try:
            return table[id]
        except KeyError:
            raise NotFound(kind, id) from None

    def _load(self, seed: Seed) -> None:
        now = self.now()
        self.hosts = {h.name: Host(h.name, h.zone, h.vcpus, h.ram_mb) for h in seed.hosts}
        self.domains = {d.id: Domain(d.id, d.name) for d in seed.domains}
        domain_by_name = {d.name: d.id for d in seed.domains}
        self.projects = {
            p.id: Project(
                p.id, p.name, domain_by_name[p.domain], p.environment, DEFAULT_QUOTAS | p.quotas
            )
            for p in seed.projects
        }
        project_by_name = {p.name: p.id for p in seed.projects}
        service = User(
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, "cloud-sim:service")),
            name=self._service[0],
            domain_id="default",
            subject=None,
            password=self._service[1],
            system_admin=True,
        )
        self.users = {service.id: service}
        self.members: dict[str, list[str]] = {}
        for u in seed.users:
            self.users[u.id] = User(
                u.id,
                u.name,
                domain_by_name[u.domain],
                u.subject,
                role=u.role,
                credentials=[
                    Credential(
                        c.id,
                        c.name,
                        datetime.fromisoformat(c.expires_at) if c.expires_at else None,
                    )
                    for c in u.credentials
                ],
            )
            self.members[u.id] = [project_by_name[name] for name in u.member_of]
        self.networks = {
            n.id: Network(
                n.id,
                n.name,
                project_by_name[n.project],
                str(uuid.uuid5(uuid.UUID(n.id), "subnet")),
                n.cidr,
            )
            for n in seed.networks
        }
        self.security_groups = {
            g.id: SecurityGroup(
                g.id,
                g.name,
                project_by_name[g.project],
                [
                    Rule(
                        r.id,
                        g.id,
                        project_by_name[g.project],
                        r.direction,
                        r.protocol,
                        r.port_min,
                        r.port_max,
                        r.remote_ip_prefix,
                    )
                    for r in g.rules
                ],
            )
            for g in seed.security_groups
        }
        network_by_name = {n.name: n.id for n in seed.networks}
        self.servers = {}
        for s in seed.servers:
            if s.host not in self.hosts:
                raise ValueError(f"{s.name}'s host {s.host} is not in the seed's hosts")
            flavor = seed.flavors[s.flavor]
            port = uuid.uuid5(uuid.UUID(s.id), "port")
            project_id = project_by_name[s.project]
            if s.network is None:
                network_id = next(
                    n.id for n in self.networks.values() if n.project_id == project_id
                )
            else:
                network_id = network_by_name[s.network]
                if self.networks[network_id].project_id != project_id:
                    raise ValueError(f"{s.name}'s network {s.network} is in another project")
            self.servers[s.id] = Server(
                id=s.id,
                name=s.name,
                project_id=project_id,
                host=s.host,
                flavor=Flavor(s.flavor, flavor.vcpus, flavor.ram_mb, flavor.disk_gb),
                workload=s.workload,
                security_groups=s.security_groups,
                port_id=str(port),
                network_id=network_id,
                ip=s.ip,
                mac="fa:16:3e:" + ":".join(port.hex[i : i + 2] for i in (0, 2, 4)),
                created=now,
                calls=s.calls,
                status=ServerStatus(s.status),
            )
        server_by_name = {s.name: s.id for s in seed.servers}
        self.volumes = {}
        for v in seed.volumes:
            volume = Volume(v.id, v.name, project_by_name[v.project], v.size_gb, v.iops_quota, now)
            if v.attached_to is not None:
                volume.server_id, volume.status = server_by_name[v.attached_to], VolumeStatus.IN_USE
                volume.device = "/dev/vdb"
            self.volumes[v.id] = volume
        self.faults: dict[str, Fault] = {}


def new_request_id() -> str:
    """A request id in OpenStack's shape."""
    return f"req-{uuid.uuid4()}"


def _require_idle(server: Server, action: str) -> None:
    """Refuses an action while another one is still running on the server."""
    if server.task_state is not None:
        raise Conflict(
            f"Cannot '{action}' instance {server.id} while it is in task_state {server.task_state}"
        )


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object, *, low: float, high: float | None = None) -> bool:
    if not isinstance(value, int | float) or isinstance(value, bool):
        return False
    return low <= value and (high is None or value <= high)
