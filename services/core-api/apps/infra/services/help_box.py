"""Filing a ticket from the cloud console's Help Box (ADR-0066): the person's resource checked
against their own projects, the ticket's text written by code from what they chose, the ticket
opened through intake, and its report-time cues queued."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.permissions import Caller
from apps.infra.domain.resources import Network, Server, Volume
from apps.infra.domain.vocabulary import HelpProblem, InfraError, InfraRefusal, ResourceKind
from apps.infra.models import HelpRequest
from apps.infra.request_schema import HelpBoxIn
from apps.infra.services.cues import cues
from apps.infra.services.inventory import Inventory
from apps.tickets.models import TicketSource
from apps.tickets.request_schema import TicketIn
from apps.tickets.services.intake import ticket_intake

logger = logging.getLogger(__name__)

PROBLEMS = {
    HelpProblem.UNREACHABLE: "can't be reached",
    HelpProblem.SLOW: "is slow",
    HelpProblem.WONT_START: "won't start",
    HelpProblem.DISK_FULL: "is out of disk space",
    HelpProblem.ACCESS_DENIED: "refuses the reporter's requests",
    HelpProblem.QUOTA: "is blocked by a quota",
    HelpProblem.SECURITY: "shows activity the reporter doesn't recognise",
    HelpProblem.OTHER: "has a problem",
}


class HelpBox:
    """Files Help Box tickets."""

    def file(self, caller: Caller, body: HelpBoxIn) -> HelpRequest:
        """Opens one ticket per `request_id`: a resent filing gets the ticket the first opened.
        Refuses a resource outside the person's projects with `infra_not_found`, a filing past
        `help_box.max_per_hour` with `help_box_limit`, and a resent filing whose first is still
        opening with `help_box_in_progress`; files unconfirmed when the cloud can't answer."""
        person = caller.user
        earlier = self.earlier(person.id, body)
        if earlier is not None:
            return earlier
        hour_ago = timezone.now() - timedelta(hours=1)
        if HelpRequest.objects.filed_since(person.id, hour_ago) >= (
            settings.THRESHOLDS.help_box.max_per_hour
        ):
            raise InfraError(InfraRefusal.HELP_BOX_LIMIT, "too many Help Box tickets this hour")
        resource = self.confirmed(caller, body.kind, body.resource_id)
        failed = body.failed
        try:
            with transaction.atomic():
                filed = HelpRequest.objects.create(
                    person=person,
                    request_id=body.request_id,
                    problem=body.problem.value,
                    kind=body.kind.value,
                    resource_id=body.resource_id,
                    project_id=resource.project_id if resource else None,
                    resource_name=resource.name if resource else None,
                    failed_request_id=failed.request_id if failed else None,
                    failed_status=failed.status if failed else None,
                    failed_action=failed.action if failed else None,
                    failed_at=failed.at if failed else None,
                )
        except IntegrityError:
            raced = self.earlier(person.id, body)
            if raced is None:
                raise
            return raced
        try:
            ticket = ticket_intake.submit(
                reporter=person,
                ticket_in=self.ticket_in(filed, body.note),
                trace_id=None,
                source=TicketSource.HELP_BOX,
            )
        except Exception:
            filed.delete()
            raise
        filed.ticket = ticket
        filed.save(update_fields=["ticket"])
        cues.on_report(ticket)
        return filed

    def earlier(self, person_id: uuid.UUID, body: HelpBoxIn) -> HelpRequest | None:
        """The filing already made with `body.request_id`; refuses one still opening."""
        filed = (
            HelpRequest.objects.select_related("ticket")
            .filter(person_id=person_id, request_id=body.request_id)
            .first()
        )
        if filed is not None and filed.ticket is None:
            raise InfraError(InfraRefusal.HELP_BOX_IN_PROGRESS, "that filing is still opening")
        return filed

    def confirmed(
        self, caller: Caller, kind: ResourceKind, resource_id: str
    ) -> Server | Volume | Network | None:
        """The resource as the person's projects hold it; None when the cloud can't say."""
        try:
            return Inventory.for_own(caller).resource(kind, resource_id)
        except InfraError as e:
            if e.code is InfraRefusal.NOT_FOUND:
                raise
            logger.warning("infra: Help Box can't confirm %s %s: %s", kind, resource_id, e)
            return None

    def ticket_in(self, filed: HelpRequest, note: str) -> TicketIn:
        """The ticket's subject and body, written from what the person chose."""
        problem = PROBLEMS[HelpProblem(filed.problem)]
        name = filed.resource_name or filed.resource_id
        lines = [
            "Filed from the cloud console's Help Box.",
            f"Resource: {filed.kind} {name} ({filed.resource_id})"
            + ("" if filed.is_verified() else ", not confirmed in the reporter's projects"),
            f"Problem: the {filed.kind} {problem}",
        ]
        if filed.failed_request_id:
            assert filed.failed_at is not None
            lines.append(
                f"Failed request: {filed.failed_action} answered {filed.failed_status} "
                f"at {filed.failed_at.isoformat()} ({filed.failed_request_id})"
            )
        if note:
            lines += ["", note]
        subject = f"{filed.kind.capitalize()} {name} {problem}"
        return TicketIn(subject=subject[:200], body="\n".join(lines))


help_box = HelpBox()
