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
from datetime import datetime, timedelta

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
    failed_request_finding,
    fault_finding,
    firewall_finding,
    health_finding,
    history_finding,
    no_project_finding,
    placement_finding,
    ports_finding,
    quota_finding,
    security_finding,
    volume_state_finding,
)
from apps.infra.domain.cues import (
    RANKED,
    TEMPLATES,
    USAGE,
    Clock,
    CueTemplate,
    Finding,
    Ranked,
    Ratios,
    about,
    alerts_finding,
    at_report,
    context,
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
)
from apps.infra.domain.enrichment import Holdings, linked
from apps.infra.domain.observations import Series
from apps.infra.domain.queries import MetricQuery, Window
from apps.infra.domain.vocabulary import (
    CueRunOutcome,
    HelpProblem,
    InfraError,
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
    ) -> None:
        assert run.window_start is not None and run.window_end is not None
        self.run = run
        self.log = log
        self.inventory = inventory
        self.observability = observability
        self.clock = clock
        self.caps = settings.THRESHOLDS.cues
        self.window = Window(run.window_start, run.window_end)
        self.step = step_for(self.window, self.caps.step_seconds, self.caps.max_points)
        self.seq = 0
        self.cut = False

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

    def about(self, resource: TicketResource) -> None:
        """Runs the templates of `resource`'s kind."""
        for template in TEMPLATES[ResourceKind(resource.kind)]:
            self.store(template, resource, partial(self.finding, template, resource))

    def finding(self, template: CueTemplate, resource: TicketResource) -> Finding:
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


class ReportCollector(Collector):
    """Runs a Help Box ticket's report-time cues: its resource's templates and those a
    report adds for the problem filed, then its context (ADR-0066)."""

    def __init__(
        self,
        run: CueRun,
        log: QueryLog,
        inventory: Inventory,
        observability: Observability,
        clock: Clock,
        context: Context,
        filed: HelpRequest,
    ) -> None:
        super().__init__(run, log, inventory, observability, clock)
        self.context = context
        self.filed = filed
        self.problem = HelpProblem(filed.problem)
        self.limits = settings.THRESHOLDS.enrichment
        self.zone: str | None = None
        self.health: list[Service] | None = None
        self.recent: list[Change] | None = None

    def about(self, resource: TicketResource) -> None:
        super().about(resource)
        for template in at_report(ResourceKind(resource.kind), self.problem):
            self.store(template, resource, partial(self.at_report, template, resource))

    def at_report(self, template: CueTemplate, resource: TicketResource) -> Finding:
        if template is CueTemplate.SERVER_PLACEMENT:
            placement = self.context.placement(resource.resource_id)
            self.zone = placement.zone
            services = self.services()
            up = next(
                (s.up for s in services if s.binary == COMPUTE_BINARY and s.host == placement.host),
                None,
            )
            return placement_finding(resource.name, placement, up)
        if template is CueTemplate.SERVER_FAULT:
            return fault_finding(resource.name, self.context.placement(resource.resource_id))
        if template is CueTemplate.SERVER_CONSOLE:
            console = self.context.console(resource.resource_id, self.limits.console_lines)
            return console_finding(resource.name, console)
        if template is CueTemplate.SERVER_FIREWALL:
            groups = self.context.security_groups(resource.resource_id)
            return firewall_finding(resource.name, groups)
        if template is CueTemplate.NETWORK_PORTS:
            ports = self.inventory.network(resource.resource_id).ports or []
            return ports_finding(resource.name, ports)
        status, zone = self.context.volume(resource.resource_id)
        self.zone = zone
        return volume_state_finding(resource.name, status, zone, self.services())

    def services(self) -> list[Service]:
        """The control plane's services, read once per run."""
        if self.health is None:
            self.health = self.context.services()
        return self.health

    def events(self, since: datetime) -> list[Change]:
        """Every change in the reporter's projects since `since`, read once per run."""
        if self.recent is None:
            self.recent = self.context.events(since, self.limits.max_events)
        return self.recent

    def context_cues(self, ticket: Ticket, resource: TicketResource | None) -> None:
        """Runs the context set: account, health, changes, the failed request and history, and
        access, quotas and refused requests when the problem filed calls for them."""
        filed = self.filed
        name = resource.name if resource else filed.resource_name or filed.resource_id
        self.store(
            CueTemplate.CONTEXT_ACCOUNT,
            None,
            lambda: account_finding(self.context.account(ticket.reporter)),
        )

        def health() -> Finding:
            incidents = [
                (i.public_id, i.title) for i in Incident.objects.open().order_by("created_at")
            ]
            return health_finding(self.services(), self.zone, incidents)

        self.store(CueTemplate.CONTEXT_HEALTH, None, health)
        minutes = self.limits.changes_lookback_minutes

        def changes() -> Finding:
            since = ticket.created_at - timedelta(minutes=minutes)
            found = self.context.changes(filed.resource_id, since, self.limits.max_changes)
            return changes_finding(name, found, minutes, self.clock)

        self.store(CueTemplate.CONTEXT_CHANGES, resource, changes)

        def failed_request() -> Finding:
            request_id = filed.failed_request_id
            found = self.context.failed_request(request_id) if request_id else None
            return failed_request_finding(request_id, found, self.clock)

        self.store(CueTemplate.CONTEXT_FAILED_REQUEST, None, failed_request)
        days = self.limits.history_days
        self.store(
            CueTemplate.CONTEXT_HISTORY,
            None,
            lambda: history_finding(name, HelpRequest.objects.earlier(filed, days), days),
        )
        since = ticket.created_at - timedelta(minutes=minutes)
        chosen = context(self.problem, filed.failed_status)

        if CueTemplate.CONTEXT_ACCESS in chosen:

            def access() -> Finding:
                found = self.context.access(ticket.reporter)
                refused = [c for c in self.events(since) if c.refused_access()]
                return access_finding(found, refused, ticket.created_at, minutes, self.clock)

            self.store(CueTemplate.CONTEXT_ACCESS, None, access)

        if CueTemplate.CONTEXT_QUOTA in chosen:
            project_id = resource.project_id if resource else filed.project_id

            def quota() -> Finding:
                if project_id is None:
                    return no_project_finding(name)
                quotas = self.context.quotas(project_id)
                headroom = self.context.headroom(self.zone)
                return quota_finding(name, quotas, self.limits.quota_near_ratio, headroom)

            self.store(CueTemplate.CONTEXT_QUOTA, resource, quota)

        if CueTemplate.CONTEXT_SECURITY in chosen:
            self.store(
                CueTemplate.CONTEXT_SECURITY,
                None,
                lambda: security_finding(self.events(since), self.limits.failure_burst, minutes),
            )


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
        resources = enrichment.link(run, ticket, holdings)
        collector = Collector(
            run, log, inventory, observability, Clock(Calendar.objects.default_zone())
        )
        if not resources:
            collector.overview(holdings, log.recorded[before])
            return CueRunOutcome.OVERVIEW
        for resource in resources:
            collector.about(resource)
        return CueRunOutcome.DONE

    # ── when a ticket is filed from the Help Box (ADR-0066) ──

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
        collector = ReportCollector(
            run,
            log,
            inventory,
            Observability(
                log, scope, Catalog(Surface.CUSTOMER), cloud, cue_prometheus(), cue_elasticsearch()
            ),
            Clock(Calendar.objects.default_zone()),
            Context(log, scope, cloud),
            filed,
        )
        resource = self.filed_resource(run, filed, inventory)
        if resource is not None:
            collector.about(resource)
        collector.context_cues(ticket, resource)
        return CueRunOutcome.DONE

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
        )
        for resource in run.resources.all():
            collector.about(resource)
        return CueRunOutcome.DONE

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
        `infra.max_range_hours` before now when that is later, until now."""
        now, caps = timezone.now(), settings.THRESHOLDS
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
