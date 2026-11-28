"""The cue overview set as one person or their agent reads it, over a window they choose
(ADR-0056)."""

from __future__ import annotations

from django.conf import settings
from django.utils import timezone

from apps.accounts.permissions import Caller
from apps.infra.clients.backends import alertmanager, elasticsearch, openstack, prometheus
from apps.infra.domain.catalog import Catalog, Surface
from apps.infra.domain.cues import Clock, CueTemplate, failed
from apps.infra.domain.queries import Window
from apps.infra.domain.resources import Server
from apps.infra.domain.vocabulary import InfraError, QueryRefused
from apps.infra.models import InfraBackend, InfraQueryKind
from apps.infra.services.cues import CueReads, Part
from apps.infra.services.inventory import Inventory
from apps.infra.services.observability import Observability
from apps.infra.services.recording import QueryLog
from apps.infra.services.scope import InfraScope
from apps.sla.models import Calendar


class Overview:
    """Reads the overview set over every project a caller may see."""

    def __init__(self, log: QueryLog, inventory: Inventory, observability: Observability) -> None:
        self.log = log
        self.inventory = inventory
        self.observability = observability

    @classmethod
    def for_all(cls, caller: Caller) -> Overview:
        """Staff overview across every cloud project."""
        return cls.over(QueryLog.of(caller), InfraScope.all(), Surface.STAFF)

    @classmethod
    def for_own(cls, caller: Caller) -> Overview:
        """Customer overview narrowed to the caller's Keystone projects."""
        log = QueryLog.of(caller)
        return cls.over(log, log.own_scope(openstack()), Surface.CUSTOMER)

    @classmethod
    def over(cls, log: QueryLog, scope: InfraScope, surface: Surface) -> Overview:
        cloud = openstack()
        return cls(
            log,
            Inventory(log, scope, cloud, alertmanager()),
            Observability(log, scope, Catalog(surface), cloud, prometheus(), elasticsearch()),
        )

    def of(self, window: Window) -> list[Part]:
        """Each part of the overview set over `window`; refuses a window the query checks refuse
        with `infra_query_refused`."""
        self.check(window)
        before = len(self.log.recorded)
        servers: list[Server] = []
        error: InfraError | None = None
        try:
            servers = self.inventory.servers(None)
        except InfraError as e:
            error = e
        servers_read = next(iter(self.log.recorded[before:]), None)
        clock = Clock(Calendar.objects.default_zone())
        reads = CueReads(self.log, self.inventory, self.observability, clock, window)
        parts = reads.overview(servers, servers_read)
        if error is None:
            return parts
        down = CueTemplate.OVERVIEW_NOT_RUNNING
        return [
            Part(p.template, failed(p.template, error), p.query) if p.template is down else p
            for p in parts
        ]

    def check(self, window: Window) -> None:
        """Refuses, and records as refused, a window that does not end by now (ADR-0054 R4),
        ends before it starts or is longer than the range cap."""
        caps = settings.THRESHOLDS.infra
        try:
            window.check_against(timezone.now(), caps)
            window.check(caps)
        except QueryRefused:
            wanted = self.inventory.scope.narrowed_to(None)
            kind = InfraQueryKind.STRUCTURED
            with self.log.read(InfraBackend.PROMETHEUS, kind, wanted) as read:
                read.calls.append("overview")
                raise
