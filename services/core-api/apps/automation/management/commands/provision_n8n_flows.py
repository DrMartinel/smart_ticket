"""Sets up the n8n flows a manifest on stdin names: each flow's automation account, its grants, a
new token, its webhook subscription and its idle timers; prints the n8n credentials to import
(F18, infra/n8n/README.md). Safe to run again."""

from __future__ import annotations

import json
import sys
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.accounts.models import User
from apps.automation.models import AutomationIdleTimer, AutomationPrincipal
from apps.automation.services.idle import idle_timers
from apps.automation.services.principals import automation_principals
from apps.lifecycle.models import Workflow
from apps.notifications.models import WebhookSubscription
from apps.notifications.services.configuration import config

REASON = "Provisioned from infra/n8n/flows/manifest.json"


class Command(BaseCommand):
    help = "Sets up the n8n flows of the manifest read on stdin; prints n8n credentials as JSON."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--actor", required=True, help="a manager who grants and subscribes")

    def handle(self, *args: Any, **options: Any) -> None:
        actor = User.objects.filter(username=options["actor"], is_active=True).first()
        if actor is None:
            raise CommandError(f"no active user {options['actor']!r}")
        manifest = json.load(sys.stdin)
        secret, base = manifest["webhook_secret"], manifest["n8n_url"].rstrip("/")
        credentials = []
        for flow in manifest["flows"]:
            account = flow["account"]
            principal = AutomationPrincipal.objects.filter(name=account).first()
            if principal is None:
                principal = automation_principals.create(
                    actor,
                    name=account,
                    description=flow["description"],
                    permissions=flow["permissions"],
                    reason=REASON,
                )
            else:
                automation_principals.set_permissions(
                    actor, principal.id, flow["permissions"], REASON
                )
            token = automation_principals.issue_token(actor, principal.id, REASON)
            self.subscribe(actor, f"n8n {account}", f"{base}/webhook/{flow['path']}", flow, secret)
            for timer in flow["idle_timers"]:
                self.timers(actor, timer)
            credentials.append(
                {
                    "id": f"st-{account}",
                    "name": f"Smart Ticket {account}",
                    "type": "httpHeaderAuth",
                    "data": {"name": "Authorization", "value": f"Automation {token.secret}"},
                }
            )
            self.stderr.write(f"provisioned {account}")
        self.stdout.write(json.dumps(credentials))

    def subscribe(
        self, actor: User, name: str, url: str, flow: dict[str, Any], secret: str
    ) -> None:
        existing = WebhookSubscription.objects.filter(name=name).first()
        data = {"name": name, "url": url, "events": flow["events"], "is_active": True}
        if existing is None:
            config.subscribe(actor, {**data, "secret": secret})
        else:
            config.update_subscription(actor, existing.id, data)

    def timers(self, actor: User, timer: dict[str, Any]) -> None:
        for workflow in Workflow.objects.filter(statuses__key=timer["status"]).distinct():
            if AutomationIdleTimer.objects.filter(
                workflow=workflow,
                status_key=timer["status"],
                business_minutes=timer["business_minutes"],
            ).exists():
                continue
            idle_timers.create(
                actor,
                workflow_id=workflow.id,
                status_key=timer["status"],
                business_minutes=timer["business_minutes"],
                reason=REASON,
            )
