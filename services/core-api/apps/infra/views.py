"""The infra routes (F17 §h.1), split into two routers so every endpoint carries one
permission: `/api/infra/*` for staff (`infra:read` and `infra:operate`, every project) and
`/api/requester/infra/*` for customers (`infra:read:own` and `infra:operate:own`, only their
Keystone projects, where a person also records a resource they picked in the chat); the customer
routes (`infra:customers:manage`, F17 §o.9); and a ticket's cue routes under `/api/tickets/*`
(`infra:read`, for a ticket the caller reaches, F17 §o.9)."""

import uuid
from typing import Any

from django.conf import settings
from ninja import Router, Status
from ninja.errors import HttpError

from apps.accounts.permissions import AgentTier, AuthedRequest, SessionAuth, require
from apps.accounts.domain.catalog import Permission
from apps.agent.models import AgentTargetKind
from apps.infra.domain.catalog import Catalog, Listing, Surface
from apps.infra.models import CueRun, Customer, ResourcePick
from apps.infra.request_schema import (
    AttachVolumeIn,
    CategoryCuesIn,
    CueResourceIn,
    CustomerIn,
    CustomerPatch,
    HelpBoxIn,
    LogSearchIn,
    MetricQueryIn,
    MySoftRebootIn,
    PromQLIn,
    ResourcePickIn,
    SecurityRuleIn,
    SecurityRuleRemoveIn,
    SoftRebootIn,
    StaffChangeIn,
    TraceSearchIn,
)
from apps.infra.response_schema import (
    AlertOut,
    CatalogOut,
    CategoryCuesOut,
    CueProfilesOut,
    CueRunOut,
    CustomerListingOut,
    CustomerOut,
    HelpBoxOut,
    InfraChangeOut,
    LogAnswerOut,
    MetricAnswerOut,
    NetworkDetailOut,
    NetworkOut,
    OwnLogAnswerOut,
    OwnMetricAnswerOut,
    OwnTraceAnswerOut,
    ProjectOut,
    ResourcePickOut,
    SecurityGroupDetailOut,
    ServerDetailOut,
    ServerOut,
    SilenceOut,
    TicketCuesOut,
    TraceAnswerOut,
    VolumeOut,
)
from apps.infra.services.changes import ChangeDone, InfraChanges
from apps.infra.services.cue_profiles import cue_profiles
from apps.infra.services.cues import cues
from apps.infra.services.customers import CustomerListing, customers
from apps.infra.services.help_box import help_box
from apps.infra.services.inventory import Inventory
from apps.infra.services.observability import (
    LogAnswer,
    MetricAnswer,
    Observability,
    TraceAnswer,
)
from apps.infra.domain.resources import (
    Alert,
    AlertResource,
    Network,
    Project,
    SecurityGroup,
    Server,
    Silence,
    Volume,
)
from apps.tickets.models import Ticket

router = Router(tags=["infra"])
requester_router = Router(tags=["requester-infra"])
ticket_router = Router(tags=["infra"])


# ── staff / console (`/api/infra/*`) ──


@router.get("/projects", auth=SessionAuth(), response=list[ProjectOut])
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def list_projects(request: AuthedRequest) -> list[Project]:
    return Inventory.for_all(request.auth).projects()


@router.get("/servers", auth=SessionAuth(), response=list[ServerOut])
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def list_servers(request: AuthedRequest, project_id: str | None = None) -> list[Server]:
    return Inventory.for_all(request.auth).servers(project_id)


@router.get("/servers/{server_id}", auth=SessionAuth(), response=ServerDetailOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def get_server(request: AuthedRequest, server_id: str) -> Server:
    return Inventory.for_all(request.auth).server(server_id)


@router.get("/volumes", auth=SessionAuth(), response=list[VolumeOut])
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def list_volumes(request: AuthedRequest, project_id: str | None = None) -> list[Volume]:
    return Inventory.for_all(request.auth).volumes(project_id)


@router.get("/volumes/{volume_id}", auth=SessionAuth(), response=VolumeOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def get_volume(request: AuthedRequest, volume_id: str) -> Volume:
    return Inventory.for_all(request.auth).volume(volume_id)


@router.get("/networks", auth=SessionAuth(), response=list[NetworkOut])
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def list_networks(request: AuthedRequest, project_id: str | None = None) -> list[Network]:
    return Inventory.for_all(request.auth).networks(project_id)


@router.get("/networks/{network_id}", auth=SessionAuth(), response=NetworkDetailOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def get_network(request: AuthedRequest, network_id: str) -> Network:
    return Inventory.for_all(request.auth).network(network_id)


@router.get("/security-groups/{group_id}", auth=SessionAuth(), response=SecurityGroupDetailOut)
@require(Permission.INFRA_READ, agent=AgentTier.NONE)
def get_security_group(request: AuthedRequest, group_id: str) -> SecurityGroup:
    return Inventory.for_all(request.auth).security_group(group_id)


@router.get("/alerts", auth=SessionAuth(), response=list[AlertOut])
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def list_alerts(
    request: AuthedRequest,
    project_id: str | None = None,
    resource_kind: AlertResource | None = None,
    resource_id: str | None = None,
) -> list[Alert]:
    return Inventory.for_all(request.auth).alerts(project_id, resource_kind, resource_id)


@router.get("/alerts/silences", auth=SessionAuth(), response=list[SilenceOut])
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def list_silences(request: AuthedRequest, project_id: str | None = None) -> list[Silence]:
    return Inventory.for_all(request.auth).silences(project_id)


@router.get("/catalog", auth=SessionAuth(), response=CatalogOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def get_catalog(request: AuthedRequest) -> Listing:
    return Catalog(Surface.STAFF).listing(settings.THRESHOLDS.infra)


@router.post("/metrics/query", auth=SessionAuth(), response=MetricAnswerOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def query_metrics(request: AuthedRequest, body: MetricQueryIn) -> MetricAnswer:
    return Observability.for_all(request.auth).metrics(body.query(), body.project_id)


@router.post("/metrics/promql", auth=SessionAuth(), response=MetricAnswerOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def run_promql(request: AuthedRequest, body: PromQLIn) -> MetricAnswer:
    return Observability.for_all(request.auth).promql(body.query(), body.project_id)


@router.post("/logs/search", auth=SessionAuth(), response=LogAnswerOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def search_logs(request: AuthedRequest, body: LogSearchIn) -> LogAnswer:
    return Observability.for_all(request.auth).logs(body.query(), body.project_id)


@router.post("/traces/search", auth=SessionAuth(), response=TraceAnswerOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def search_traces(request: AuthedRequest, body: TraceSearchIn) -> TraceAnswer:
    return Observability.for_all(request.auth).traces(body.query(), body.project_id)


@router.get("/traces/{trace_id}", auth=SessionAuth(), response=TraceAnswerOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def get_trace(request: AuthedRequest, trace_id: str) -> TraceAnswer:
    return Observability.for_all(request.auth).trace(trace_id)


@router.post("/servers/{server_id}/reboot", auth=SessionAuth(), response=InfraChangeOut)
@require(Permission.INFRA_OPERATE, agent=AgentTier.CONFIRM, target=AgentTargetKind.SERVER)
def reboot_server(request: AuthedRequest, server_id: str, payload: SoftRebootIn) -> ChangeDone:
    return InfraChanges.for_all(request.auth).reboot(
        server_id, hard=False, public_id=payload.public_id
    )


@router.post("/servers/{server_id}/hard-reboot", auth=SessionAuth(), response=InfraChangeOut)
@require(Permission.INFRA_OPERATE, agent=AgentTier.HUMAN_ONLY, target=AgentTargetKind.SERVER)
def hard_reboot_server(
    request: AuthedRequest, server_id: str, payload: StaffChangeIn
) -> ChangeDone:
    return InfraChanges.for_all(request.auth).reboot(
        server_id, hard=True, public_id=payload.public_id
    )


@router.post("/servers/{server_id}/start", auth=SessionAuth(), response=InfraChangeOut)
@require(Permission.INFRA_OPERATE, agent=AgentTier.CONFIRM, target=AgentTargetKind.SERVER)
def start_server(request: AuthedRequest, server_id: str, payload: StaffChangeIn) -> ChangeDone:
    return InfraChanges.for_all(request.auth).start(server_id, payload.public_id)


@router.post("/servers/{server_id}/stop", auth=SessionAuth(), response=InfraChangeOut)
@require(Permission.INFRA_OPERATE, agent=AgentTier.CONFIRM, target=AgentTargetKind.SERVER)
def stop_server(request: AuthedRequest, server_id: str, payload: StaffChangeIn) -> ChangeDone:
    return InfraChanges.for_all(request.auth).stop(server_id, payload.public_id)


@router.post("/volumes/{volume_id}/attach", auth=SessionAuth(), response=InfraChangeOut)
@require(Permission.INFRA_OPERATE, agent=AgentTier.CONFIRM, target=AgentTargetKind.VOLUME)
def attach_volume(request: AuthedRequest, volume_id: str, payload: AttachVolumeIn) -> ChangeDone:
    return InfraChanges.for_all(request.auth).attach(
        volume_id, payload.server_id, payload.public_id
    )


@router.post("/volumes/{volume_id}/detach", auth=SessionAuth(), response=InfraChangeOut)
@require(Permission.INFRA_OPERATE, agent=AgentTier.HUMAN_ONLY, target=AgentTargetKind.VOLUME)
def detach_volume(request: AuthedRequest, volume_id: str, payload: StaffChangeIn) -> ChangeDone:
    return InfraChanges.for_all(request.auth).detach(volume_id, payload.public_id)


@router.post("/security-groups/{group_id}/rules", auth=SessionAuth(), response=InfraChangeOut)
@require(
    Permission.INFRA_OPERATE, agent=AgentTier.HUMAN_ONLY, target=AgentTargetKind.SECURITY_GROUP
)
def add_security_rule(request: AuthedRequest, group_id: str, payload: SecurityRuleIn) -> ChangeDone:
    return InfraChanges.for_all(request.auth).add_rule(group_id, payload.rule(), payload.public_id)


@router.delete("/security-groups/{group_id}/rules", auth=SessionAuth(), response=InfraChangeOut)
@require(
    Permission.INFRA_OPERATE, agent=AgentTier.HUMAN_ONLY, target=AgentTargetKind.SECURITY_GROUP
)
def remove_security_rule(
    request: AuthedRequest, group_id: str, payload: SecurityRuleRemoveIn
) -> ChangeDone:
    return InfraChanges.for_all(request.auth).remove_rule(
        group_id, payload.rule_id, payload.public_id
    )


# ── customers (`/api/infra/customers`) ──


@router.get("/customers", auth=SessionAuth(), response=CustomerListingOut)
@require(Permission.INFRA_CUSTOMERS_MANAGE, agent=AgentTier.NONE)
def list_customers(request: AuthedRequest) -> CustomerListing:
    return customers.listing()


@router.post("/customers", auth=SessionAuth(), response={201: CustomerOut})
@require(Permission.INFRA_CUSTOMERS_MANAGE, agent=AgentTier.NONE)
def create_customer(request: AuthedRequest, payload: CustomerIn) -> Status[Customer]:
    return Status(201, customers.create(request.auth.user, payload.model_dump()))


@router.patch("/customers/{customer_id}", auth=SessionAuth(), response=CustomerOut)
@require(Permission.INFRA_CUSTOMERS_MANAGE, agent=AgentTier.NONE)
def change_customer(
    request: AuthedRequest, customer_id: uuid.UUID, payload: CustomerPatch
) -> Customer:
    return customers.change(request.auth.user, customer_id, payload.model_dump())


# ── the cues a category carries (`/api/infra/cue-templates`) ──


@router.get("/cue-templates", auth=SessionAuth(), response=CueProfilesOut)
@require(Permission.CATEGORIES_READ, agent=AgentTier.NONE)
def cue_templates(request: AuthedRequest) -> dict[str, Any]:
    return cue_profiles.catalog()


@router.put("/categories/{slug}/cue-templates", auth=SessionAuth(), response=CategoryCuesOut)
@require(Permission.CATEGORIES_CUES, agent=AgentTier.NONE)
def change_category_cues(
    request: AuthedRequest, slug: str, payload: CategoryCuesIn
) -> dict[str, Any]:
    templates = cue_profiles.replace(request.auth.user, slug, payload.templates, payload.reason)
    return {"slug": slug, "templates": templates}


# ── a ticket's cues (`/api/tickets/{public_id}/cues`) ──


@ticket_router.get("/{public_id}/cues", auth=SessionAuth(), response=TicketCuesOut)
@require(Permission.INFRA_READ, agent=AgentTier.READ)
def get_cues(request: AuthedRequest, public_id: str) -> dict[str, list[CueRun]]:
    return {"runs": cues.of(_reached_ticket(request, public_id))}


@ticket_router.post("/{public_id}/cues/resources", auth=SessionAuth(), response={202: CueRunOut})
@require(Permission.INFRA_READ, agent=AgentTier.NONE)
def link_cue_resource(
    request: AuthedRequest, public_id: str, payload: CueResourceIn
) -> Status[CueRun]:
    ticket = _reached_ticket(request, public_id)
    return Status(202, cues.link(ticket, request.auth, payload.kind, payload.resource_id))


@ticket_router.post("/{public_id}/cues/recheck", auth=SessionAuth(), response={202: CueRunOut})
@require(Permission.INFRA_READ, agent=AgentTier.CONFIRM, target=AgentTargetKind.TICKET)
def recheck_cues(request: AuthedRequest, public_id: str) -> Status[CueRun]:
    ticket = _reached_ticket(request, public_id)
    return Status(202, cues.recheck(ticket, request.auth))


def _reached_ticket(request: AuthedRequest, public_id: str) -> Ticket:
    try:
        ticket = Ticket.objects.select_related("reporter").get(public_id=public_id)
    except Ticket.DoesNotExist as e:
        raise HttpError(404, "ticket not found") from e
    request.auth.require_covering(Permission.TICKETS_READ, ticket)
    return ticket


# ── customer / chat (`/api/requester/infra/*`) ──


@requester_router.get("/projects", auth=SessionAuth(), response=list[ProjectOut])
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def list_my_projects(request: AuthedRequest) -> list[Project]:
    return Inventory.for_own(request.auth).projects()


@requester_router.get("/servers", auth=SessionAuth(), response=list[ServerOut])
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def list_my_servers(request: AuthedRequest, project_id: str | None = None) -> list[Server]:
    return Inventory.for_own(request.auth).servers(project_id)


@requester_router.get("/servers/{server_id}", auth=SessionAuth(), response=ServerDetailOut)
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def get_my_server(request: AuthedRequest, server_id: str) -> Server:
    return Inventory.for_own(request.auth).server(server_id)


@requester_router.get("/volumes", auth=SessionAuth(), response=list[VolumeOut])
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def list_my_volumes(request: AuthedRequest, project_id: str | None = None) -> list[Volume]:
    return Inventory.for_own(request.auth).volumes(project_id)


@requester_router.get("/volumes/{volume_id}", auth=SessionAuth(), response=VolumeOut)
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def get_my_volume(request: AuthedRequest, volume_id: str) -> Volume:
    return Inventory.for_own(request.auth).volume(volume_id)


@requester_router.get("/networks", auth=SessionAuth(), response=list[NetworkOut])
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def list_my_networks(request: AuthedRequest, project_id: str | None = None) -> list[Network]:
    return Inventory.for_own(request.auth).networks(project_id)


@requester_router.get("/networks/{network_id}", auth=SessionAuth(), response=NetworkDetailOut)
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def get_my_network(request: AuthedRequest, network_id: str) -> Network:
    return Inventory.for_own(request.auth).network(network_id)


@requester_router.get("/alerts", auth=SessionAuth(), response=list[AlertOut])
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def list_my_alerts(request: AuthedRequest, project_id: str | None = None) -> list[Alert]:
    return Inventory.for_own(request.auth).alerts(project_id)


@requester_router.get("/alerts/silences", auth=SessionAuth(), response=list[SilenceOut])
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def list_my_silences(request: AuthedRequest, project_id: str | None = None) -> list[Silence]:
    return Inventory.for_own(request.auth).silences(project_id)


@requester_router.get("/catalog", auth=SessionAuth(), response=CatalogOut)
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def get_my_catalog(request: AuthedRequest) -> Listing:
    return Catalog(Surface.CUSTOMER).listing(settings.THRESHOLDS.infra)


@requester_router.post("/metrics/query", auth=SessionAuth(), response=OwnMetricAnswerOut)
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def query_my_metrics(request: AuthedRequest, body: MetricQueryIn) -> MetricAnswer:
    return Observability.for_own(request.auth).metrics(body.query(), body.project_id)


@requester_router.post("/logs/search", auth=SessionAuth(), response=OwnLogAnswerOut)
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def search_my_logs(request: AuthedRequest, body: LogSearchIn) -> LogAnswer:
    return Observability.for_own(request.auth).logs(body.query(), body.project_id)


@requester_router.post("/traces/search", auth=SessionAuth(), response=OwnTraceAnswerOut)
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def search_my_traces(request: AuthedRequest, body: TraceSearchIn) -> TraceAnswer:
    return Observability.for_own(request.auth).traces(body.query(), body.project_id)


@requester_router.get("/traces/{trace_id}", auth=SessionAuth(), response=OwnTraceAnswerOut)
@require(Permission.INFRA_READ_OWN, agent=AgentTier.READ)
def get_my_trace(request: AuthedRequest, trace_id: str) -> TraceAnswer:
    return Observability.for_own(request.auth).trace(trace_id)


@requester_router.post("/picks", auth=SessionAuth(), response=ResourcePickOut)
@require(Permission.INFRA_READ_OWN, agent=AgentTier.NONE)
def pick_resource(request: AuthedRequest, payload: ResourcePickIn) -> ResourcePick:
    return cues.pick(
        request.auth, payload.conversation_id, payload.turn_id, payload.kind, payload.resource_id
    )


@requester_router.post("/help", auth=SessionAuth(), response=HelpBoxOut)
@require(Permission.REQUESTER_HELP_BOX, agent=AgentTier.NONE)
def file_help_box(request: AuthedRequest, payload: HelpBoxIn) -> dict[str, object]:
    filed = help_box.file(request.auth, payload)
    assert filed.ticket is not None
    return {
        "ticket": filed.ticket.public_id,
        "status": filed.ticket.status,
        "verified": filed.is_verified(),
    }


@requester_router.post("/servers/{server_id}/reboot", auth=SessionAuth(), response=InfraChangeOut)
@require(Permission.INFRA_OPERATE_OWN, agent=AgentTier.CONFIRM, target=AgentTargetKind.SERVER)
def reboot_my_server(request: AuthedRequest, server_id: str, payload: MySoftRebootIn) -> ChangeDone:
    return InfraChanges.for_own(request.auth).reboot(server_id, hard=False)


@requester_router.post("/servers/{server_id}/start", auth=SessionAuth(), response=InfraChangeOut)
@require(Permission.INFRA_OPERATE_OWN, agent=AgentTier.CONFIRM, target=AgentTargetKind.SERVER)
def start_my_server(request: AuthedRequest, server_id: str) -> ChangeDone:
    return InfraChanges.for_own(request.auth).start(server_id)


@requester_router.post("/servers/{server_id}/stop", auth=SessionAuth(), response=InfraChangeOut)
@require(Permission.INFRA_OPERATE_OWN, agent=AgentTier.CONFIRM, target=AgentTargetKind.SERVER)
def stop_my_server(request: AuthedRequest, server_id: str) -> ChangeDone:
    return InfraChanges.for_own(request.auth).stop(server_id)
