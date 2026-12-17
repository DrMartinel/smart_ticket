"""
Root URLconf. core-api is the source of truth (spec §1) so every business
endpoint is mounted here, under one Django Ninja API, JWT-secured by
default (spec's "REST (JWT, RBAC)" arrow from web → core-api).
"""

from django.http import HttpRequest, HttpResponse
from django.urls import path
from ninja_extra import NinjaExtraAPI

from apps.accounts.permissions import gate_authentication
from apps.accounts.views import access_router, auth_router, org_router
from apps.agent.services.actions import AgentActionPending
from apps.agent.views import router as agent_router
from apps.core.errors import CodedError
from apps.accounts.views import router as accounts_router
from apps.tickets.views import pii_router
from apps.tickets.views import router as tickets_router
from apps.kb.views import router as kb_router
from apps.review.views import router as review_router
from apps.fewshot.views import router as fewshot_router
from apps.infra.views import requester_router as requester_infra_router
from apps.infra.views import router as infra_router
from apps.infra.views import ticket_router as infra_ticket_router
from apps.itsm_mock.views import router as itsm_router
from apps.metrics.views import router as metrics_router
from apps.reports.views import router as reports_router
from apps.chat.views import router as chat_router
from apps.lifecycle.views import router as lifecycle_router
from apps.notifications.views import router as notifications_router
from apps.requester.views import router as requester_router
from apps.rollout.views import router as rollout_router
from apps.rollout.views import thresholds_router
from apps.incidents.views import router as incidents_router
from apps.security.views import router as security_router
from apps.sla.views import router as sla_router
from apps.categories.views import router as categories_router
from apps.plans.views import router as plans_router
from apps.teams.views import me_router
from apps.teams.views import router as teams_router

api = NinjaExtraAPI(title="Smart Ticket Triage — core-api", version="1.0.0")

api.add_router("/auth", auth_router)
api.add_router("/accounts", accounts_router)
api.add_router("/access", access_router)
api.add_router("/org", org_router)
api.add_router("/tickets", tickets_router)
api.add_router("/tickets", infra_ticket_router)
api.add_router("/pii", pii_router)
api.add_router("/kb", kb_router)
api.add_router("/review", review_router)
api.add_router("/fewshot", fewshot_router)
api.add_router("/itsm", itsm_router)
api.add_router("/infra", infra_router)
api.add_router("/metrics", metrics_router)
api.add_router("/reports", reports_router)
api.add_router("/chat", chat_router)
api.add_router("/lifecycle", lifecycle_router)
api.add_router("/notifications", notifications_router)
api.add_router("/teams", teams_router)
api.add_router("/categories", categories_router)
api.add_router("/tags", categories_router, url_name_prefix="tags")
api.add_router("/me", me_router)
api.add_router("/sla", sla_router)
api.add_router("/requester", requester_router)
api.add_router("/requester/infra", requester_infra_router)
api.add_router("/security", security_router)
api.add_router("/incidents", incidents_router)
api.add_router("/rollout", rollout_router)
api.add_router("/thresholds", thresholds_router)
api.add_router("/agent", agent_router)
api.add_router("/plans", plans_router)
gate_authentication(api._routers)


@api.exception_handler(CodedError)
def refused(request: HttpRequest, exc: CodedError) -> HttpResponse:
    response = api.create_response(
        request,
        {"code": exc.code.value, "message": exc.message, "details": exc.details},
        status=exc.status,
    )
    response["Cache-Control"] = "no-store"
    return response


@api.exception_handler(AgentActionPending)
def awaiting_confirmation(request: HttpRequest, exc: AgentActionPending) -> HttpResponse:
    response = api.create_response(
        request,
        {
            "action_id": str(exc.action.id),
            "state": "awaiting_confirmation",
            "expires_at": exc.action.expires_at.isoformat(),
        },
        status=202,
    )
    response["Cache-Control"] = "no-store"
    return response


urlpatterns = [
    path("api/", api.urls),
]
