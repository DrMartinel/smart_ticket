"""A ticket's cues (F17 §o, ADR-0048 decision 10): queued on commit at handoff while
`ticket_cues` is live, collected over the reporter's own Keystone projects from what they picked
in the chat and what the ticket names, linked by a person as their own read, and read by the
ticket page. Cues change nothing about the ticket (BR-F17-18)."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from functools import partial
from datetime import timedelta

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import Caller
from apps.agent.domain.vocabulary import AgentError, AgentRefusal
from apps.agent.models import AgentConversation, AgentSurface
from apps.infra.clients.backends import (
    BackendUnavailable,
    alertmanager,
    cue_alertmanager,
    cue_elasticsearch,
    cue_openstack,
    cue_prometheus,
    openstack,
)
from apps.infra.domain.catalog import Catalog, Surface
from apps.infra.domain.context import (
    COMPUTE_BINARY,
    Change,
    Service,
    access_finding,
    account_finding,
    changes_finding,
    console_finding,
    fault_finding,
    firewall_finding,
    health_finding,
    history_finding,
    placement_finding,
    power_finding,
    ports_finding,
    quota_finding,
    request_finding,
    security_finding,
    volume_state_finding,
)
from apps.infra.domain.cues import (
    OVERVIEW,
    OVERVIEW_GROUP,
    RANKED,
    RESOURCE_CONTEXT,
    TEMPLATES,
    TICKET_WIDE,
    USAGE,
    Clock,
    CueTemplate,
    Finding,
    Ranked,
    Ratios,
    about,
    alerts_finding,
    cut_short,
    error_counts,
    error_lines,
    failed,
    iops_finding,
    iops_queries,
    iops_ratios,
    log_finding,
    most_errors,
    nearest_quota,
    not_running,
    overview_alerts,
    state_finding,
    step_for,
    templates_for,
)
from apps.infra.domain.enrichment import Holdings, linked
from apps.infra.domain.observations import Series
from apps.infra.domain.queries import MetricQuery, Window
from apps.infra.domain.verdicts import compare
from apps.infra.domain.vocabulary import (
    CueRunOutcome,
    HelpProblem,
    InfraError,
    InfraRefusal,
    ResourceKind,
    ResourceSource,
)
from apps.infra.models import (
    CueRun,
    HelpRequest,
    InfraQuery,
    InfraVia,
    ResourcePick,
    TicketCue,
    TicketResource,
)
from apps.infra.services.context import Context
from apps.infra.services.cue_profiles import cue_profiles
from apps.infra.services.inventory import Inventory
from apps.infra.services.observability import Observability
from apps.infra.services.recording import QueryLog
from apps.infra.services.scope import InfraScope, member_projects
from apps.lifecycle.models import Transfer
from apps.rollout.domain.vocabulary import FlagBranch
from apps.rollout.services.rollout import rollout
from apps.sla.models import Calendar
from apps.tickets.domain.patterns import PIILevel
from apps.tickets.models import Incident, Ticket

logger = logging.getLogger(__name__)


class Enrichment:
    """Links a cue run to the resources its ticket is about, found among the projects its
    inventory reaches (BR-F17-14, BR-F17-24, FR-F17-018)."""

    def __init__(self, inventory: Inventory) -> None:
        self.inventory = inventory

    def holdings(self) -> Holdings:
        """The servers, volumes and networks the inventory reaches, each listing one read."""
        return Holdings(
            self.inventory.servers(None),
            self.inventory.volumes(None),
            self.inventory.networks(None),
        )

    def link(self, run: CueRun, ticket: Ticket, holdings: Holdings) -> list[TicketResource]:
        """Stores the resource the ticket was filed about from the Help Box, then those the
        reporter picked in the chat, then those the ticket's masked subject and body name, or every server, in the order they are taken; a ticket whose
        masking failed names none."""
        filed = HelpRequest.objects.filter(ticket=ticket).first()
        picked = [(ResourceKind(filed.kind), filed.resource_id)] if filed else []
        picked += [
            (ResourceKind(p.kind), p.resource_id) for p in ResourcePick.objects.of_ticket(ticket)
        ]
        text = (
            None
            if ticket.pii_level == PIILevel.MASK_FAILED.value
            else f"{ticket.subject_masked}\n{ticket.body_masked}"
        )
        found = linked(holdings, picked, text, settings.THRESHOLDS.cues.max_resources)
        return TicketResource.objects.bulk_create(
            TicketResource(
                run=run,
                seq=seq,
                project_id=f.resource.project_id,
                kind=f.resource.kind.value,
                resource_id=f.resource.id,
                name=f.resource.name,
                source=f.source.value,
                token=f.token,
            )
            for seq, f in enumerate(found)
        )


class Collector:
    """Runs one cue run's templates through its reads and stores each cue, in order."""

    def __init__(
        self,
        run: CueRun,
        log: QueryLog,
        inventory: Inventory,
        observability: Observability,
        clock: Clock,
        context: Context,
        ticket: Ticket,
        filed: HelpRequest | None = None,
        baseline: frozenset[str] | None = None,
    ) -> None:
        assert run.window_start is not None and run.window_end is not None
        self.run = run
        self.log = log
        self.inventory = inventory
        self.observability = observability
        self.clock = clock
        self.context = context
        self.ticket = ticket
        self.filed = filed
        self.baseline = baseline
        self.problem = HelpProblem(filed.problem) if filed else None
        self.request_id = filed.cloud_request_id if filed else None
        self.caps = settings.THRESHOLDS.cues
        self.limits = settings.THRESHOLDS.enrichment
        self.window = Window(run.window_start, run.window_end)
        self.step = step_for(self.window, self.caps.step_seconds, self.caps.max_points)
        self.since = ticket.created_at - timedelta(minutes=self.limits.changes_lookback_minutes)
        self.seq = 0
        self.cut = False
        self.zone: str | None = None
        self.health: list[Service] | None = None
        self.recent: list[Change] | None = None
        self.request_read: tuple[Change | InfraError | None, InfraQuery | None] | None = None

    def store(
        self,
        template: CueTemplate,
        resource: TicketResource | None,
        finding: Callable[[], Finding],
        query: InfraQuery | None = None,
    ) -> TicketCue:
        """Stores the cue `finding` makes, the one its failed read leaves, or the one an answer
        cut to the result cap leaves, with the first query it ran."""
        before = len(self.log.recorded)
        self.cut = False
        try:
            found = finding()
        except InfraError as e:
            found = failed(template, e)
        else:
            if self.cut:
                found = cut_short(template, found)
        query = query or next(iter(self.log.recorded[before:]), None)
        cue = TicketCue.objects.create(
            run=self.run,
            resource=resource,
            seq=self.seq,
            template=template.value,
            status=found.status.value,
            summary=found.summary,
            evidence=found.evidence,
            query=query,
            link=(query.link or None) if query else None,
        )
        self.seq += 1
        return cue

    def collect(
        self,
        resources: list[TicketResource],
        holdings: Callable[[], tuple[Holdings, InfraQuery | None]],
    ) -> int:
        """Runs `templates_for` each resource, or the overview when there are none and the
        run's baseline holds it, then the ticket-wide templates once; returns how many cues it
        stored."""
        for resource in resources:
            for template in self.templates(ResourceKind(resource.kind)):
                if template not in TICKET_WIDE:
                    self.store(template, resource, partial(self.finding, template, resource))
        if not resources and (self.baseline is None or OVERVIEW_GROUP in self.baseline):
            self.overview(*holdings())
        first = resources[0] if resources else None
        for template in self.templates(ResourceKind(first.kind) if first else None):
            if template in TICKET_WIDE:
                query = self.request()[1] if template is CueTemplate.CONTEXT_REQUEST else None
                self.store(template, None, partial(self.finding, template, first), query)
        return self.seq

    def repeat(
        self,
        source: CueRun,
        fresh: dict[uuid.UUID, TicketResource],
        holdings: Callable[[], tuple[Holdings, InfraQuery | None]],
    ) -> None:
        """Reads again each cue of `source`, in its order, about the resource `fresh` holds for
        it, then records how each stands against the one it repeats."""
        overview_read = False
        for old in source.cues.order_by("seq"):
            try:
                template = CueTemplate(old.template)
            except ValueError:
                logger.warning("infra: cue %s names unknown template %r", old.id, old.template)
                continue
            resource = fresh.get(old.resource_id) if old.resource_id else None
            if old.resource_id and resource is None:
                continue
            if resource is not None:
                self.store(template, resource, partial(self.finding, template, resource))
            elif template in OVERVIEW:
                if not overview_read:
                    self.overview(*holdings())
                    overview_read = True
            else:
                query = self.request()[1] if template is CueTemplate.CONTEXT_REQUEST else None
                self.store(template, None, partial(self.finding, template, None), query)
        self.compare(source)

    def compare(self, source: CueRun) -> None:
        """Sets each cue of this run's `change` and `before` against the cue of `source` about
        the same template and resource."""
        earlier = {
            (c.template, c.resource.resource_id if c.resource else None): c
            for c in source.cues.select_related("resource")
        }
        for cue in self.run.cues.select_related("resource"):
            old = earlier.get((cue.template, cue.resource.resource_id if cue.resource else None))
            if old is None:
                continue
            change = compare(
                (old.template, old.status, old.evidence), (cue.template, cue.status, cue.evidence)
            )
            cue.change = change.value if change else None
            cue.before = old.summary
            cue.save(update_fields=["change", "before"])

    def templates(self, kind: ResourceKind | None) -> tuple[CueTemplate, ...]:
        return templates_for(
            kind, self.problem, self.request_id, self.request_status(), self.baseline
        )

    def about(self, resource: TicketResource) -> None:
        """Runs only the templates of `resource`'s kind."""
        for template in TEMPLATES[ResourceKind(resource.kind)]:
            self.store(template, resource, partial(self.finding, template, resource))

    def finding(self, template: CueTemplate, resource: TicketResource | None) -> Finding:
        if template in TICKET_WIDE:
            return self.ticket_finding(template)
        assert resource is not None
        if template in RESOURCE_CONTEXT:
            return self.resource_finding(template, resource)
        kind = ResourceKind(resource.kind)
        if template in USAGE:
            usage = USAGE[template]
            query = usage.query(resource.resource_id, self.window, self.step)
            series = self.metrics(query, resource.project_id)
            return usage.finding(resource.name, series, self.clock, self.step)
        if template is CueTemplate.SERVER_STATE:
            return state_finding(self.inventory.server(resource.resource_id), timezone.now())
        if template is CueTemplate.SERVER_ERROR_LOGS:
            search = error_lines(resource.resource_id, self.window, self.caps.log_lines)
            answer = self.observability.logs(search, resource.project_id)
            self.cut = self.cut or answer.truncated
            return log_finding(resource.name, answer.total, answer.lines)
        if template is CueTemplate.VOLUME_IOPS_QUOTA:
            ratios = self.ratios(resource.project_id, resource.resource_id, self.step)
            return iops_finding(resource.name, ratios, self.clock, self.step)
        alerts = self.inventory.alerts(resource.project_id)
        return alerts_finding(resource.name, about(alerts, kind, resource.resource_id), self.clock)

    def resource_finding(self, template: CueTemplate, resource: TicketResource) -> Finding:
        """A finding about `resource` beyond its kind's metrics, logs and alerts."""
        name, resource_id = resource.name, resource.resource_id
        if template is CueTemplate.SERVER_PLACEMENT:
            placement = self.context.placement(resource_id)
            self.zone = self.zone or placement.zone
            up = next(
                (
                    s.up
                    for s in self.services()
                    if s.binary == COMPUTE_BINARY and s.host == placement.host
                ),
                None,
            )
            return placement_finding(name, placement, up)
        if template is CueTemplate.SERVER_FAULT:
            return fault_finding(name, self.context.placement(resource_id))
        if template is CueTemplate.SERVER_POWER:
            days = settings.THRESHOLDS.plans.stop_lookback_days
            last, complete = self.context.last_power_change(
                resource_id,
                self.ticket.created_at - timedelta(days=days),
                self.limits.max_events,
            )
            self.cut = not complete
            return power_finding(name, last, days)
        if template is CueTemplate.SERVER_CONSOLE:
            return console_finding(
                name, self.context.console(resource_id, self.limits.console_lines)
            )
        if template is CueTemplate.SERVER_FIREWALL:
            return firewall_finding(name, self.context.security_groups(resource_id))
        if template is CueTemplate.NETWORK_PORTS:
            return ports_finding(name, self.inventory.network(resource_id).ports or [])
        if template is CueTemplate.VOLUME_STATE:
            status, zone = self.context.volume(resource_id)
            self.zone = self.zone or zone
            return volume_state_finding(name, status, zone, self.services())
        minutes = self.limits.changes_lookback_minutes
        if template is CueTemplate.CONTEXT_CHANGES:
            found = self.context.changes(resource_id, self.since, self.limits.max_changes)
            return changes_finding(name, found, minutes, self.clock)
        if template is CueTemplate.CONTEXT_HISTORY:
            days = self.limits.history_days
            earlier = HelpRequest.objects.earlier(
                self.ticket, resource_id, resource.project_id, days
            )
            return history_finding(name, earlier, days)
        assert template is CueTemplate.CONTEXT_QUOTA
        quotas = self.context.quotas(resource.project_id)
        headroom = self.context.headroom(self.zone)
        return quota_finding(name, quotas, self.limits.quota_near_ratio, headroom)

    def ticket_finding(self, template: CueTemplate) -> Finding:
        """A finding about the ticket as a whole: its reporter, the platform and its request."""
        minutes = self.limits.changes_lookback_minutes
        reporter = self.ticket.reporter
        if template is CueTemplate.CONTEXT_ACCOUNT:
            return account_finding(self.context.account(reporter))
        if template is CueTemplate.CONTEXT_HEALTH:
            incidents = [
                (i.public_id, i.title) for i in Incident.objects.open().order_by("created_at")
            ]
            return health_finding(self.services(), self.zone, incidents)
        if template is CueTemplate.CONTEXT_REQUEST:
            assert self.request_id is not None
            read, _ = self.request()
            if isinstance(read, InfraError):
                raise read
            return request_finding(self.request_id, read, self.clock)
        if template is CueTemplate.CONTEXT_ACCESS:
            refused = [c for c in self.events() if c.refused_access()]
            access = self.context.access(reporter)
            return access_finding(access, refused, self.ticket.created_at, minutes, self.clock)
        assert template is CueTemplate.CONTEXT_SECURITY
        return security_finding(self.events(), self.limits.failure_burst, minutes)

    def request(self) -> tuple[Change | InfraError | None, InfraQuery | None]:
        """The change the cloud recorded for the ticket's request, or the error its read gave,
        and the query that read it, read once per run; records the change's status, action and
        time on the filing."""
        if self.request_read is None:
            if self.request_id is None:
                self.request_read = (None, None)
                return self.request_read
            before = len(self.log.recorded)
            found: Change | InfraError | None
            try:
                found = self.context.request(self.request_id)
            except InfraError as e:
                found = e
            self.request_read = (found, next(iter(self.log.recorded[before:]), None))
            if isinstance(found, Change) and self.filed is not None:
                self.filed.request_status = found.status
                self.filed.request_action = found.action
                self.filed.request_at = found.at
                self.filed.save(update_fields=["request_status", "request_action", "request_at"])
        return self.request_read

    def request_status(self) -> int | None:
        found, _ = self.request()
        return found.status if isinstance(found, Change) else None

    def services(self) -> list[Service]:
        """The control plane's services, read once per run."""
        if self.health is None:
            self.health = self.context.services()
        return self.health

    def events(self) -> list[Change]:
        """Every change in the reporter's projects in the lookback, read once per run."""
        if self.recent is None:
            self.recent = self.context.events(self.since, self.limits.max_events)
        return self.recent

    def metrics(self, query: MetricQuery, project_id: str | None) -> list[Series]:
        """The series `query` answers, noting when the answer was cut to the result cap."""
        answer = self.observability.metrics(query, project_id)
        self.cut = self.cut or answer.truncated
        return answer.series

    def ratios(self, project_id: str | None, volume_id: str | None, step: int) -> list[Ratios]:
        """Each volume's IOPS rate over its quota, from two queries divided here."""
        rate, quota = iops_queries(self.window, step, volume_id)
        return iops_ratios(self.metrics(rate, project_id), self.metrics(quota, project_id))

    def overview(self, holdings: Holdings, servers_read: InfraQuery | None) -> None:
        """Runs the overview set over every project the reads reach (BR-F17-24)."""
        top = self.caps.overview_top
        names = {s.id: s.name for s in holdings.servers}
        iops_step = step_for(self.window, self.caps.step_seconds, self.caps.overview_points)
        self.store(
            CueTemplate.OVERVIEW_ALERTS,
            None,
            lambda: overview_alerts(self.inventory.alerts(None), top, self.clock),
        )
        self.store(
            CueTemplate.OVERVIEW_NOT_RUNNING,
            None,
            lambda: not_running(holdings.servers, top, self.clock),
            servers_read,
        )

        def errors() -> Finding:
            answer = self.observability.log_counts(error_counts(self.window, top), None)
            return most_errors(answer.counts, names)

        self.store(CueTemplate.OVERVIEW_ERROR_LOGS, None, errors)
        self.store(
            CueTemplate.OVERVIEW_IOPS_QUOTA,
            None,
            lambda: nearest_quota(self.ratios(None, None, iops_step), top, iops_step),
        )
        for template, ranked in RANKED.items():
            self.store(template, None, partial(self.ranked, ranked, top))

    def ranked(self, ranked: Ranked, top: int) -> Finding:
        """The resources `ranked` lists highest over the run's window."""
        return ranked.finding(self.metrics(ranked.query(self.window), None), top)


class Cues:
    """Queues, collects, links and reads a ticket's cue runs, and records the resources a person
    picks in the chat for them."""

    # ── at handoff (BR-F17-13) ──

    def on_status_entered(self, ticket: Ticket, transfer: Transfer) -> None:
        """Queues the ticket's cues on commit when `transfer` hands it off and `ticket_cues` is
        live."""
        try:
            with transaction.atomic():
                due = Transfer.objects.is_handoff(transfer) and rollout.is_live(
                    FlagBranch.TICKET_CUES
                )
        except Exception:  # noqa: BLE001 — cues never undo the move they follow
            logger.exception("infra: queueing cues for %s failed", ticket.public_id)
            return
        if not due:
            return
        from apps.infra import tasks

        ticket_id, transfer_id = str(ticket.id), str(transfer.id)
        transaction.on_commit(lambda: tasks.ticket_cues.delay(ticket_id, transfer_id), robust=True)

    def collect(self, ticket_id: uuid.UUID, transfer_id: uuid.UUID) -> None:
        """Runs the handoff's cues once, while `ticket_cues` is live; leaves a run that already
        exists as it is."""
        if not rollout.is_live(FlagBranch.TICKET_CUES):
            return
        run, created = CueRun.objects.get_or_create(
            transfer_id=transfer_id, defaults={"ticket_id": ticket_id}
        )
        if created:
            self.finish(run, lambda: self.handoff_outcome(run))
            from apps.plans.services.intentions import intentions

            intentions.on_handoff_cues(run)

    def handoff_outcome(self, run: CueRun) -> CueRunOutcome:
        """Links the resources the ticket names among its reporter's Keystone projects and runs
        their templates, or runs the overview set when it links none."""
        ticket = Ticket.objects.select_related("reporter").get(pk=run.ticket_id)
        log, cloud = QueryLog.of_cues(ticket), cue_openstack()
        started = time.monotonic()
        try:
            projects = member_projects(ticket.reporter, cloud)
        except BackendUnavailable as e:
            logger.warning("infra: cue scope for %s unavailable: %s", ticket.public_id, e)
            log.scope_unavailable(started)
            return CueRunOutcome.SCOPE_UNAVAILABLE
        if not projects:
            return CueRunOutcome.NO_CLOUD_USER
        self.open_window(run, ticket)
        scope = InfraScope(everything=False, project_ids=projects)
        inventory = Inventory(log, scope, cloud, cue_alertmanager())
        observability = Observability(
            log, scope, Catalog(Surface.CUSTOMER), cloud, cue_prometheus(), cue_elasticsearch()
        )
        enrichment = Enrichment(inventory)
        before = len(log.recorded)
        holdings = enrichment.holdings()
        servers_read = log.recorded[before]
        resources = enrichment.link(run, ticket, holdings)
        collector = Collector(
            run,
            log,
            inventory,
            observability,
            Clock(Calendar.objects.default_zone()),
            Context(log, scope, cloud),
            ticket,
            HelpRequest.objects.filter(ticket=ticket).first(),
            cue_profiles.baseline_many(ticket.tag_slugs),
        )
        stored = collector.collect(resources, lambda: (holdings, servers_read))
        if resources:
            return CueRunOutcome.DONE
        return CueRunOutcome.OVERVIEW if stored else CueRunOutcome.NOT_CONFIGURED

    # ── when a ticket is filed from the Help Box (ADR-0069) ──

    def on_report(self, ticket: Ticket) -> None:
        """Queues the ticket's report-time cues on commit while `ticket_cues` is live."""
        if not rollout.is_live(FlagBranch.TICKET_CUES):
            return
        from apps.infra import tasks

        ticket_id = str(ticket.id)
        transaction.on_commit(lambda: tasks.report_cues.delay(ticket_id), robust=True)

    def collect_report(self, ticket_id: uuid.UUID) -> None:
        """Runs the ticket's report-time cues once, while `ticket_cues` is live."""
        if not rollout.is_live(FlagBranch.TICKET_CUES):
            return
        run, created = CueRun.objects.get_or_create(ticket_id=ticket_id, at_report=True)
        if created:
            self.finish(run, lambda: self.report_outcome(run))

    def report_outcome(self, run: CueRun) -> CueRunOutcome:
        """Links the resource the ticket was filed about when it is in the reporter's own
        projects, runs its templates and the report's, then the context set."""
        ticket = Ticket.objects.select_related("reporter").get(pk=run.ticket_id)
        filed = HelpRequest.objects.get(ticket=ticket)
        log, cloud = QueryLog.of_cues(ticket), cue_openstack()
        started = time.monotonic()
        try:
            projects = member_projects(ticket.reporter, cloud)
        except BackendUnavailable as e:
            logger.warning("infra: cue scope for %s unavailable: %s", ticket.public_id, e)
            log.scope_unavailable(started)
            return CueRunOutcome.SCOPE_UNAVAILABLE
        if not projects:
            return CueRunOutcome.NO_CLOUD_USER
        self.open_window(run, ticket)
        scope = InfraScope(everything=False, project_ids=projects)
        inventory = Inventory(log, scope, cloud, cue_alertmanager())
        collector = Collector(
            run,
            log,
            inventory,
            Observability(
                log, scope, Catalog(Surface.CUSTOMER), cloud, cue_prometheus(), cue_elasticsearch()
            ),
            Clock(Calendar.objects.default_zone()),
            Context(log, scope, cloud),
            ticket,
            filed,
        )
        resource = self.filed_resource(run, filed, inventory)

        def holdings() -> tuple[Holdings, InfraQuery | None]:
            before = len(log.recorded)
            found = Enrichment(inventory).holdings()
            return found, next(iter(log.recorded[before:]), None)

        collector.collect([resource] if resource else [], holdings)
        return CueRunOutcome.DONE if resource else CueRunOutcome.OVERVIEW

    def filed_resource(
        self, run: CueRun, filed: HelpRequest, inventory: Inventory
    ) -> TicketResource | None:
        """Links the resource the ticket was filed about; none when the reporter's projects
        don't hold it or the cloud can't say."""
        try:
            found = inventory.resource(ResourceKind(filed.kind), filed.resource_id)
        except InfraError:
            return None
        return TicketResource.objects.create(
            run=run,
            seq=0,
            project_id=found.project_id,
            kind=filed.kind,
            resource_id=found.id,
            name=found.name,
            source=ResourceSource.HELP_BOX.value,
        )

    # ── a person links a resource (BR-F17-25) ──

    def link(self, ticket: Ticket, caller: Caller, kind: ResourceKind, resource_id: str) -> CueRun:
        """Queues a run of one resource's templates, started by `caller` and read as theirs;
        refuses a resource the cloud doesn't have with `infra_not_found`."""
        inventory = Inventory(
            QueryLog.of(caller, ticket), InfraScope.all(), openstack(), alertmanager()
        )
        resource = inventory.resource(kind, resource_id)
        with transaction.atomic():
            run = CueRun.objects.create(ticket=ticket, started_by=caller.user)
            TicketResource.objects.create(
                run=run,
                seq=0,
                project_id=resource.project_id,
                kind=kind.value,
                resource_id=resource.id,
                name=resource.name,
                source=ResourceSource.LINKED.value,
            )
            from apps.infra import tasks

            run_id = str(run.id)
            transaction.on_commit(lambda: tasks.linked_cues.delay(run_id), robust=True)
        return run

    def collect_linked(self, run_id: uuid.UUID) -> None:
        """Runs a person's run once; leaves one past `running`, or with cues, as it is."""
        run = (
            CueRun.objects.select_related("ticket__reporter", "started_by")
            .filter(pk=run_id, outcome=CueRunOutcome.RUNNING.value, started_by__isnull=False)
            .first()
        )
        if run is not None and not run.cues.exists():
            self.finish(run, lambda: self.linked_outcome(run))

    def linked_outcome(self, run: CueRun) -> CueRunOutcome:
        """Runs the linked resource's templates as the person who linked it, across every
        project as their `infra:read` reaches; fails a run whose person is no longer active,
        holds `infra:read` no more or no longer reaches the ticket."""
        person = run.started_by
        assert person is not None
        access = Access.of(person)
        if not (
            person.is_active
            and access.holds(Permission.INFRA_READ)
            and access.covers_ticket(Permission.TICKETS_READ, run.ticket)
        ):
            logger.warning("infra: %s can no longer read run %s", person, run.id)
            return CueRunOutcome.FAILED
        self.open_window(run, run.ticket)
        log, cloud = QueryLog(person, InfraVia.HUMAN, ticket=run.ticket), cue_openstack()
        scope = InfraScope.all()
        collector = Collector(
            run,
            log,
            Inventory(log, scope, cloud, cue_alertmanager()),
            Observability(
                log, scope, Catalog(Surface.STAFF), cloud, cue_prometheus(), cue_elasticsearch()
            ),
            Clock(Calendar.objects.default_zone()),
            Context(log, scope, cloud),
            run.ticket,
        )
        for resource in run.resources.all():
            collector.about(resource)
        return CueRunOutcome.DONE

    # ── a person re-checks a ticket's cues (ADR-0075) ──

    def recheck(self, ticket: Ticket, caller: Caller) -> CueRun:
        """Queues a run that reads again every cue of the ticket's latest handoff, report or
        re-check run, as `caller`; refuses a ticket with none, and one re-checked within
        `cues.recheck_cooldown_seconds` or still being re-checked."""
        cooldown = timedelta(seconds=settings.THRESHOLDS.cues.recheck_cooldown_seconds)
        with transaction.atomic():
            Ticket.objects.select_for_update().get(pk=ticket.pk)
            source = CueRun.objects.recheckable(ticket.id)
            if source is None:
                raise InfraError(
                    InfraRefusal.NOTHING_TO_RECHECK, "this ticket has no cues to check again"
                )
            if CueRun.objects.rechecking(ticket.id, timezone.now() - cooldown):
                raise InfraError(
                    InfraRefusal.RECHECK_TOO_SOON, "the cues were checked again a moment ago"
                )
            run = CueRun.objects.create(ticket=ticket, started_by=caller.user, rechecks=source)
            from apps.infra import tasks

            run_id = str(run.id)
            transaction.on_commit(lambda: tasks.recheck_cues.delay(run_id), robust=True)
        return run

    def collect_recheck(self, run_id: uuid.UUID) -> None:
        """Runs a person's re-check once; leaves one past `running`, or with cues, as it is."""
        run = (
            CueRun.objects.select_related("ticket__reporter", "started_by", "rechecks")
            .filter(
                pk=run_id,
                outcome=CueRunOutcome.RUNNING.value,
                started_by__isnull=False,
                rechecks__isnull=False,
            )
            .first()
        )
        if run is not None and not run.cues.exists():
            self.finish(run, lambda: self.recheck_outcome(run))

    def recheck_outcome(self, run: CueRun) -> CueRunOutcome:
        """Reads again the cues of the run `run` repeats, as the person who started it, across
        every project as their `infra:read` reaches; fails a run whose person is no longer
        active, holds `infra:read` no more or no longer reaches the ticket."""
        person, source = run.started_by, run.rechecks
        assert person is not None and source is not None
        access = Access.of(person)
        if not (
            person.is_active
            and access.holds(Permission.INFRA_READ)
            and access.covers_ticket(Permission.TICKETS_READ, run.ticket)
        ):
            logger.warning("infra: %s can no longer read run %s", person, run.id)
            return CueRunOutcome.FAILED
        log = QueryLog(person, InfraVia.HUMAN, ticket=run.ticket)
        return self.repeat_run(run, source, log, InfraScope.all(), Surface.STAFF)

    def plan_recheck(self, ticket: Ticket, source: CueRun) -> CueRun:
        """Queues a run with no person that reads again the cues of the handoff run `source`
        over the reporter's own projects, for a plan's goal check (ADR-0079)."""
        run = CueRun.objects.create(ticket=ticket, rechecks=source)
        from apps.infra import tasks

        run_id = str(run.id)
        transaction.on_commit(lambda: tasks.plan_recheck_cues.delay(run_id), robust=True)
        return run

    def collect_plan_recheck(self, run_id: uuid.UUID) -> None:
        """Runs a plan's re-check once; leaves one past `running`, or with cues, as it is."""
        run = (
            CueRun.objects.select_related("ticket__reporter", "rechecks")
            .filter(
                pk=run_id,
                outcome=CueRunOutcome.RUNNING.value,
                started_by__isnull=True,
                rechecks__isnull=False,
            )
            .first()
        )
        if run is not None and not run.cues.exists():
            self.finish(run, lambda: self.plan_recheck_outcome(run))
            from apps.plans.services.intentions import intentions

            intentions.on_recheck_done(run)

    def plan_recheck_outcome(self, run: CueRun) -> CueRunOutcome:
        """Reads again the cues of the run `run` repeats over the reporter's Keystone projects,
        as a cue read with no actor."""
        source = run.rechecks
        assert source is not None
        ticket = run.ticket
        log = QueryLog.of_cues(ticket)
        started = time.monotonic()
        try:
            projects = member_projects(ticket.reporter, cue_openstack())
        except BackendUnavailable as e:
            logger.warning("infra: plan re-check scope for %s unavailable: %s", ticket.public_id, e)
            log.scope_unavailable(started)
            return CueRunOutcome.SCOPE_UNAVAILABLE
        if not projects:
            return CueRunOutcome.NO_CLOUD_USER
        scope = InfraScope(everything=False, project_ids=projects)
        return self.repeat_run(run, source, log, scope, Surface.CUSTOMER)

    def repeat_run(
        self, run: CueRun, source: CueRun, log: QueryLog, scope: InfraScope, surface: Surface
    ) -> CueRunOutcome:
        """Reads again every cue of `source` into `run`, within `scope`."""
        self.open_window(run, run.ticket)
        cloud = cue_openstack()
        inventory = Inventory(log, scope, cloud, cue_alertmanager())
        collector = Collector(
            run,
            log,
            inventory,
            Observability(
                log, scope, Catalog(surface), cloud, cue_prometheus(), cue_elasticsearch()
            ),
            Clock(Calendar.objects.default_zone()),
            Context(log, scope, cloud),
            run.ticket,
            HelpRequest.objects.filter(ticket=run.ticket).first(),
        )
        fresh = {
            old.pk: TicketResource.objects.create(
                run=run,
                seq=old.seq,
                project_id=old.project_id,
                kind=old.kind,
                resource_id=old.resource_id,
                name=old.name,
                source=old.source,
                token=old.token,
            )
            for old in source.resources.order_by("seq")
        }

        def holdings() -> tuple[Holdings, InfraQuery | None]:
            before = len(log.recorded)
            found = Enrichment(inventory).holdings()
            return found, next(iter(log.recorded[before:]), None)

        collector.repeat(source, fresh, holdings)
        return CueRunOutcome.DONE if fresh else CueRunOutcome.OVERVIEW

    # ── a person picks a resource in the chat (BR-F17-26) ──

    def pick(
        self,
        caller: Caller,
        conversation_id: uuid.UUID,
        turn_id: uuid.UUID,
        kind: ResourceKind,
        resource_id: str,
    ) -> ResourcePick:
        """Records a resource `caller` pressed on a choice card in their chat conversation, on the
        turn the press sent, once however often it is pressed; refuses another person's
        conversation, or a turn not in it, with `conversation_not_found`, an ended conversation
        with `conversation_ended`, and a resource outside their own projects with
        `infra_not_found`."""
        conversation = (
            AgentConversation.objects.of_user(caller.user)
            .filter(id=conversation_id, surface=AgentSurface.CHAT.value)
            .first()
        )
        if conversation is None:
            raise AgentError(404, AgentRefusal.CONVERSATION_NOT_FOUND, "no such conversation")
        if not conversation.is_active():
            raise AgentError(409, AgentRefusal.CONVERSATION_ENDED, "the conversation has ended")
        turn = conversation.turns.filter(id=turn_id).first()
        if turn is None:
            raise AgentError(404, AgentRefusal.CONVERSATION_NOT_FOUND, "no such turn")
        resource = Inventory.for_own(caller).resource(kind, resource_id)
        pick, _ = ResourcePick.objects.get_or_create(
            turn=turn,
            resource_id=resource.id,
            defaults={
                "conversation": conversation,
                "person": caller.user,
                "project_id": resource.project_id,
                "kind": kind.value,
                "name": resource.name,
            },
        )
        return pick

    # ── how a run runs ──

    def open_window(self, run: CueRun, ticket: Ticket) -> None:
        """Sets the run's window: from `cues.lookback_minutes` before the ticket was opened, or
        `infra.max_range_hours` before now when that is later, until now; a re-check's is the
        last `cues.recheck_window_minutes`."""
        now, caps = timezone.now(), settings.THRESHOLDS
        if run.rechecks_id:
            run.window_start = now - timedelta(minutes=caps.cues.recheck_window_minutes)
            run.window_end = now
            run.save(update_fields=["window_start", "window_end"])
            return
        run.window_start = max(
            ticket.created_at - timedelta(minutes=caps.cues.lookback_minutes),
            now - timedelta(hours=caps.infra.max_range_hours),
        )
        run.window_end = now
        run.save(update_fields=["window_start", "window_end"])

    def finish(self, run: CueRun, work: Callable[[], CueRunOutcome]) -> None:
        """Runs `work` and records the outcome it gives, or `failed` when it raises or the time
        limit stops it, saving the outcome included."""
        try:
            outcome = work()
        except Exception:  # noqa: BLE001 — a run that raised is failed, never left running
            logger.exception("infra: cue run %s failed", run.id)
            outcome = CueRunOutcome.FAILED
        run.outcome, run.finished_at = outcome.value, timezone.now()
        try:
            run.save(update_fields=["outcome", "finished_at"])
        except SoftTimeLimitExceeded:
            logger.warning("infra: the time limit stopped saving cue run %s", run.id)
            if not connection.is_usable():
                connection.close()
            run.outcome = CueRunOutcome.FAILED.value
            run.save(update_fields=["outcome", "finished_at"])

    # ── the ticket page ──

    def of(self, ticket: Ticket) -> list[CueRun]:
        """The runs the Cues panel shows (§o.3)."""
        return list(CueRun.objects.shown_for(ticket.id))


cues = Cues()
