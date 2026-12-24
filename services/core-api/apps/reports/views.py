"""The F10 report endpoints, each with a CSV twin (spec F10 §h)."""

from __future__ import annotations

from django.conf import settings
from django.http import HttpResponse
from ninja import Query, Router

from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import AgentTier, AuthedRequest, SessionAuth, require
from apps.reports.request_schema import (
    CsatFilter,
    DaysFilter,
    MonthFilter,
    ReviewerFilter,
    SlaFilter,
    SlaTicketsFilter,
    TeamFilter,
    WeeksFilter,
)
from apps.reports.response_schema import (
    CsatReportOut,
    IncidentReportOut,
    KbReportOut,
    NotificationReportOut,
    ReviewerReportOut,
    RolloutReportOut,
    RunbookReportOut,
    SecurityReportOut,
    SlaReportOut,
    SlaTicketPageOut,
    TeamReportOut,
)
from apps.reports.services.exports import report_export
from apps.reports.services.reports import (
    CsatReport,
    IncidentReport,
    KbReport,
    NotificationReport,
    Page,
    ReviewerReport,
    RolloutReport,
    SecurityReport,
    SlaReport,
    TeamReport,
    reports,
)
from apps.reports.services.runbooks import RunbookReport, runbook_reports

router = Router(tags=["reports"])


def csv_response(body: str, name: str) -> HttpResponse:
    response = HttpResponse(body, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    return response


# ── SLA ──


def _sla(request: AuthedRequest, f: SlaFilter) -> SlaReport:
    return reports.sla(
        request.auth.user,
        month=f.month,
        team=f.team,
        priority=f.priority,
        category=f.category,
        department=f.department,
    )


@router.get("/sla", auth=SessionAuth(), response=SlaReportOut)
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.READ)
def sla(request: AuthedRequest, filters: Query[SlaFilter]) -> SlaReport:
    return _sla(request, filters)


@router.get("/sla.csv", auth=SessionAuth())
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.NONE)
def sla_csv(request: AuthedRequest, filters: Query[SlaFilter]) -> HttpResponse:
    report = _sla(request, filters)
    body = report_export.write(request.auth.user, "sla", filters.dict(), report_export.sla(report))
    return csv_response(body, f"sla-{report.month}")


def _sla_tickets(request: AuthedRequest, f: SlaTicketsFilter, page: int | None) -> Page:
    return reports.sla_tickets(
        request.auth.user,
        month=f.month,
        team=f.team,
        priority=f.priority,
        category=f.category,
        kind=f.kind,
        state=f.state,
        page=page,
        department=f.department,
    )


@router.get("/sla/tickets", auth=SessionAuth(), response=SlaTicketPageOut)
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.NONE)
def sla_tickets(request: AuthedRequest, filters: Query[SlaTicketsFilter]) -> Page:
    return _sla_tickets(request, filters, filters.page)


@router.get("/sla/tickets.csv", auth=SessionAuth())
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.NONE)
def sla_tickets_csv(request: AuthedRequest, filters: Query[SlaTicketsFilter]) -> HttpResponse:
    body = report_export.write(
        request.auth.user,
        "sla_tickets",
        filters.dict(),
        report_export.sla_tickets(_sla_tickets(request, filters, None)),
    )
    return csv_response(body, "sla-tickets")


# ── teams ──


@router.get("/teams/{slug}.csv", auth=SessionAuth())
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.NONE)
def team_csv(request: AuthedRequest, slug: str, filters: Query[TeamFilter]) -> HttpResponse:
    report = reports.team(request.auth.user, slug, filters.start, filters.end)
    body = report_export.write(
        request.auth.user, "team", {"team": slug, **filters.dict()}, report_export.team(report)
    )
    return csv_response(body, f"team-{slug}")


@router.get("/teams/{slug}", auth=SessionAuth(), response=TeamReportOut)
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.READ)
def team(request: AuthedRequest, slug: str, filters: Query[TeamFilter]) -> TeamReport:
    return reports.team(request.auth.user, slug, filters.start, filters.end)


# ── reviewers ──


def _reviewers(request: AuthedRequest, f: ReviewerFilter) -> ReviewerReport:
    days = f.days or settings.THRESHOLDS.reports.window_days
    return reports.reviewers(request.auth.user, days, f.reviewer)


@router.get("/reviewers", auth=SessionAuth(), response=ReviewerReportOut)
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.NONE)
def reviewers(request: AuthedRequest, filters: Query[ReviewerFilter]) -> ReviewerReport:
    return _reviewers(request, filters)


@router.get("/reviewers.csv", auth=SessionAuth())
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.NONE)
def reviewers_csv(request: AuthedRequest, filters: Query[ReviewerFilter]) -> HttpResponse:
    report = _reviewers(request, filters)
    body = report_export.write(
        request.auth.user, "reviewers", filters.dict(), report_export.reviewers(report)
    )
    return csv_response(body, "reviewers")


# ── KB ──


def _kb(f: WeeksFilter) -> KbReport:
    return reports.kb(f.weeks or settings.THRESHOLDS.reports.kb_weeks)


@router.get("/kb", auth=SessionAuth(), response=KbReportOut)
@require(Permission.REPORTS_KB_READ, agent=AgentTier.NONE)
def kb(request: AuthedRequest, filters: Query[WeeksFilter]) -> KbReport:
    return _kb(filters)


@router.get("/kb.csv", auth=SessionAuth())
@require(Permission.REPORTS_KB_READ, agent=AgentTier.NONE)
def kb_csv(request: AuthedRequest, filters: Query[WeeksFilter]) -> HttpResponse:
    body = report_export.write(
        request.auth.user, "kb", filters.dict(), report_export.kb(_kb(filters))
    )
    return csv_response(body, "kb")


# ── CSAT ──


def _csat(request: AuthedRequest, f: CsatFilter) -> CsatReport:
    return reports.csat(request.auth.user, month=f.month, team=f.team)


@router.get("/csat", auth=SessionAuth(), response=CsatReportOut)
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.READ)
def csat(request: AuthedRequest, filters: Query[CsatFilter]) -> CsatReport:
    return _csat(request, filters)


@router.get("/csat.csv", auth=SessionAuth())
@require(Permission.REPORTS_OPERATIONS_READ, agent=AgentTier.NONE)
def csat_csv(request: AuthedRequest, filters: Query[CsatFilter]) -> HttpResponse:
    report = _csat(request, filters)
    body = report_export.write(
        request.auth.user, "csat", filters.dict(), report_export.csat(report)
    )
    return csv_response(body, f"csat-{report.month}")


# ── rollout ──


def _rollout(f: DaysFilter) -> RolloutReport:
    return reports.rollout(f.days or settings.THRESHOLDS.reports.rollout_days)


@router.get("/rollout", auth=SessionAuth(), response=RolloutReportOut)
@require(Permission.REPORTS_ROLLOUT_READ, agent=AgentTier.NONE)
def rollout(request: AuthedRequest, filters: Query[DaysFilter]) -> RolloutReport:
    return _rollout(filters)


@router.get("/rollout.csv", auth=SessionAuth())
@require(Permission.REPORTS_ROLLOUT_READ, agent=AgentTier.NONE)
def rollout_csv(request: AuthedRequest, filters: Query[DaysFilter]) -> HttpResponse:
    body = report_export.write(
        request.auth.user, "rollout", filters.dict(), report_export.rollout(_rollout(filters))
    )
    return csv_response(body, "rollout")


# ── security ──


@router.get("/security", auth=SessionAuth(), response=SecurityReportOut)
@require(Permission.REPORTS_SECURITY_READ, agent=AgentTier.NONE)
def security(request: AuthedRequest, filters: Query[MonthFilter]) -> SecurityReport:
    return reports.security(request.auth.user, filters.month)


@router.get("/security.csv", auth=SessionAuth())
@require(Permission.REPORTS_SECURITY_READ, agent=AgentTier.NONE)
def security_csv(request: AuthedRequest, filters: Query[MonthFilter]) -> HttpResponse:
    report = reports.security(request.auth.user, filters.month)
    body = report_export.write(
        request.auth.user, "security", filters.dict(), report_export.security(report)
    )
    return csv_response(body, f"security-{report.month}")


# ── incidents ──


@router.get("/incidents", auth=SessionAuth(), response=IncidentReportOut)
@require(Permission.REPORTS_INCIDENTS_READ, agent=AgentTier.NONE)
def incidents(request: AuthedRequest, filters: Query[MonthFilter]) -> IncidentReport:
    return reports.incidents(filters.month)


@router.get("/incidents.csv", auth=SessionAuth())
@require(Permission.REPORTS_INCIDENTS_READ, agent=AgentTier.NONE)
def incidents_csv(request: AuthedRequest, filters: Query[MonthFilter]) -> HttpResponse:
    report = reports.incidents(filters.month)
    body = report_export.write(
        request.auth.user, "incidents", filters.dict(), report_export.incidents(report)
    )
    return csv_response(body, f"incidents-{report.month}")


# ── notifications ──


def _notifications(f: DaysFilter) -> NotificationReport:
    return reports.notifications(f.days or settings.THRESHOLDS.reports.window_days)


@router.get("/notifications", auth=SessionAuth(), response=NotificationReportOut)
@require(Permission.REPORTS_NOTIFICATIONS_READ, agent=AgentTier.NONE)
def notifications(request: AuthedRequest, filters: Query[DaysFilter]) -> NotificationReport:
    return _notifications(filters)


@router.get("/notifications.csv", auth=SessionAuth())
@require(Permission.REPORTS_NOTIFICATIONS_READ, agent=AgentTier.NONE)
def notifications_csv(request: AuthedRequest, filters: Query[DaysFilter]) -> HttpResponse:
    body = report_export.write(
        request.auth.user,
        "notifications",
        filters.dict(),
        report_export.notifications(_notifications(filters)),
    )
    return csv_response(body, "notifications")


# ── runbooks ──


def _runbooks(request: AuthedRequest, f: DaysFilter) -> RunbookReport:
    return runbook_reports.report(
        request.auth.user, f.days or settings.THRESHOLDS.reports.window_days
    )


@router.get("/runbooks", auth=SessionAuth(), response=RunbookReportOut)
@require(Permission.RUNBOOKS_CATALOG_READ, agent=AgentTier.NONE)
def runbooks(request: AuthedRequest, filters: Query[DaysFilter]) -> RunbookReport:
    return _runbooks(request, filters)


@router.get("/runbooks.csv", auth=SessionAuth())
@require(Permission.RUNBOOKS_CATALOG_READ, agent=AgentTier.NONE)
def runbooks_csv(request: AuthedRequest, filters: Query[DaysFilter]) -> HttpResponse:
    body = report_export.write(
        request.auth.user,
        "runbooks",
        filters.dict(),
        report_export.runbooks(_runbooks(request, filters)),
    )
    return csv_response(body, "runbooks")
