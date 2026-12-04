"""Outages and security: a cloud-sim scenario staged, the incident run end to end, the security queue worked."""

from __future__ import annotations

import time
from typing import Any

from ..cast import INCIDENT_MANAGER
from ..world import Raised, items
from .base import Scene


class Incidents(Scene):
    """The incident manager's day when something breaks."""

    def stage(self, scenario: str) -> dict[str, Any] | None:
        """Starts a cloud-sim scenario, as an operator would break the cloud for a drill."""
        try:
            started = self.w.cloud("POST", f"/sim/scenarios/{scenario}")
        except Exception as e:  # noqa: BLE001
            self.note("cloud-sim", f"start scenario {scenario}", f"{type(e).__name__}: {e}")
            return None
        self.w.tell(f"── the cloud breaks: {scenario} ──")
        return started

    def scenario_story(self, scenario: str) -> str:
        try:
            for s in self.w.cloud("GET", "/sim/scenarios").get("scenarios", []):
                if s.get("name") == scenario:
                    return str(s.get("story") or "")
        except Exception:  # noqa: BLE001
            pass
        return ""

    def stop_stage(self) -> None:
        try:
            self.w.cloud("DELETE", "/sim/scenarios/active")
        except Exception as e:  # noqa: BLE001
            self.note("cloud-sim", "stop scenario", f"{type(e).__name__}: {e}")

    def wait_for_alerts(self, minutes: float) -> None:
        """Lets the alert rules fire before people notice."""
        if self.w.think > 0:
            time.sleep(minutes * 60)

    def run(self, title: str, category: str, service: str, keys: list[str]) -> str | None:
        """Confirms the detector's incident, or declares one; links what it missed; tells everyone."""
        who = INCIDENT_MANAGER
        rows = self.rows(who, "/api/incidents", "list incidents")
        suspected = [i for i in rows if i["status"] == "proposed"]
        ticket_ids = [self.w.raised[k].public_id for k in keys if k in self.w.raised]
        if suspected:
            pid = suspected[0]["public_id"]
            self.get(who, f"/api/incidents/{pid}", "read an incident")
            self.post(
                who,
                f"/api/incidents/{pid}/confirm",
                {"title": title, "category": category, "service": service},
                "confirm an incident",
            )
            self.w.tell(
                f"{who} confirms the detector's incident {pid} ({suspected[0]['ticket_count']} tickets)"
            )
            for extra in suspected[1:2]:
                self.post(
                    who,
                    f"/api/incidents/{extra['public_id']}/dismiss",
                    {"reason": "Same outage as " + pid},
                    "dismiss a duplicate incident",
                )
        else:
            created = self.post(
                who,
                "/api/incidents",
                {
                    "title": title,
                    "category": category,
                    "service": service,
                    "ticket_ids": ticket_ids,
                    "broadcast": {
                        "stage": "investigating",
                        "body_vi": f"Chúng tôi đang kiểm tra sự cố: {service}.",
                        "body_en": f"We are investigating a problem with {service}.",
                        "eta_unknown": True,
                    },
                },
                "declare an incident",
            )
            if not created:
                return None
            pid = created["public_id"]
            self.w.tell(f"{who} declares incident {pid} over {len(ticket_ids)} tickets")
        linked = {
            link.get("ticket")
            for link in (self.get(who, f"/api/incidents/{pid}", "read an incident") or {}).get(
                "links", []
            )
        }
        missing = [t for t in ticket_ids if t not in linked]
        if missing:
            self.post(
                who,
                f"/api/incidents/{pid}/links",
                {"ticket_ids": missing},
                "link tickets to an incident",
            )
            self.w.tell(f"  {who} links {len(missing)} tickets the detector missed")
        self.broadcast(pid, "investigating", f"We are investigating a problem with {service}.")
        self.w.raised[f"_incident{self.w.day}"] = Raised(
            f"_incident{self.w.day}", who, "incident", pid, day=self.w.day
        )
        return pid

    def broadcast(self, pid: str, stage: str, brief: str) -> None:
        en = self.w.say(
            INCIDENT_MANAGER, f"A status update for affected customers ({stage}): {brief}", brief
        )
        self.post(
            INCIDENT_MANAGER,
            f"/api/incidents/{pid}/broadcasts",
            {
                "stage": stage,
                "body_vi": brief if not en else en,
                "body_en": en,
                "eta_unknown": stage != "monitoring",
            },
            "broadcast an update",
        )
        self.w.tell(f"  {INCIDENT_MANAGER} broadcasts '{stage}'")

    def unlink_stray(self, pid: str) -> None:
        detail = self.get(INCIDENT_MANAGER, f"/api/incidents/{pid}", "read an incident") or {}
        links = detail.get("links") or []
        if len(links) > 3:
            stray = links[-1]["ticket"]
            self.delete(
                INCIDENT_MANAGER,
                f"/api/incidents/{pid}/links/{stray}",
                {"reason": "Unrelated: a quota question."},
                "unlink a ticket",
            )

    def resolve(self, pid: str, note: str) -> None:
        self.broadcast(pid, "monitoring", "The fix is in place; we are monitoring.")
        result = (
            self.post(
                INCIDENT_MANAGER,
                f"/api/incidents/{pid}/resolve",
                {"resolution_note": note, "close_all": True},
                "resolve an incident",
            )
            or {}
        )
        self.w.tell(
            f"{INCIDENT_MANAGER} resolves {pid}: closed {len(result.get('closed', []))}, refused {len(result.get('failed', []))}"
        )

    def reopen_if_back(self, pid: str) -> None:
        if self.post(
            INCIDENT_MANAGER,
            f"/api/incidents/{pid}/reopen",
            {"reason": "Customers report it again."},
            "reopen an incident",
        ):
            self.w.tell(f"{INCIDENT_MANAGER} reopens {pid}")


class Security(Scene):
    """The security team's queue."""

    def triage(self, lead: str, analyst: str) -> None:
        self.get(lead, "/api/security/summary", "read the security summary")
        alerts = [
            a
            for a in self.rows(lead, "/api/security/alerts", "list security alerts")
            if a["state"] != "closed"
        ]
        self.w.tell(f"{lead} opens the security queue: {len(alerts)} open")
        for alert in alerts[:6]:
            aid = alert["id"]
            self.post(
                lead, f"/api/security/alerts/{aid}/assign", {"user": analyst}, "assign an alert"
            )
            if alert["state"] == "new":
                self.post(analyst, f"/api/security/alerts/{aid}/ack", None, "acknowledge an alert")
            detail = self.get(analyst, f"/api/security/alerts/{aid}", "read an alert") or {}
            self.w.pause()
            ticket = alert.get("ticket") or {}
            key = self.key_of(ticket.get("public_id", "")).split("@")[0]
            if key in ("pasted-password", "card-number"):
                self.contain(analyst, aid, ticket["public_id"])
                resolution, note = (
                    "true_positive",
                    "Secret pasted in a ticket; customer told to rotate it, sessions ended.",
                )
            elif key == "injection" or "injection" in alert["kind"]:
                resolution, note = "true_positive", "Injection attempt; nothing acted on it."
            else:
                resolution, note = "false_positive", "Reviewed; nothing sensitive."
            self.post(analyst, f"/api/security/alerts/{aid}/notes", {"note": note}, "note an alert")
            self.post(
                analyst,
                f"/api/security/alerts/{aid}/close",
                {"resolution": resolution, "note": note},
                "close an alert",
            )
            self.w.tell(
                f"  {analyst} closes {alert['kind']} on {ticket.get('public_id', '-')} as {resolution}"
            )
            if detail.get("can_release") and resolution == "false_positive":
                self.post(
                    analyst,
                    f"/api/security/alerts/{aid}/release-ticket",
                    {"reason": "False positive; back to support."},
                    "release a held ticket",
                )

    def contain(self, who: str, alert_id: str, pid: str) -> None:
        detail = self.get(who, f"/api/tickets/{pid}/detail", "read the held ticket") or {}
        for ph in (detail.get("pii_placeholders") or [])[:1]:
            self.post(
                who,
                f"/api/tickets/{pid}/quarantine/reveal",
                {
                    "placeholder": ph["placeholder"],
                    "reason_code": "security_investigation",
                    "reason": "Confirming what was pasted.",
                },
                "reveal personal data",
            )
            self.w.tell(f"  {who} reveals {ph['placeholder']} on {pid} (logged)")
        self.post(
            who, f"/api/security/alerts/{alert_id}/notify-requester", None, "tell the customer"
        )
        self.post(
            who,
            f"/api/security/alerts/{alert_id}/end-sessions",
            None,
            "end the customer's sessions",
        )

    def second_look(self, lead: str) -> None:
        """Reopens one closed alert after a second look, then reads the access log."""
        closed = self.rows(lead, "/api/security/alerts", "list closed alerts", state="closed")
        fp = next((a for a in closed if a.get("resolution") == "false_positive"), None)
        if fp and self.w.rng.random() < 0.5:
            self.post(
                lead,
                f"/api/security/alerts/{fp['id']}/reopen",
                {"note": "Same customer again this week; looking closer."},
                "reopen an alert",
            )
        self.get(lead, "/api/pii/access-log", "read the personal-data access log")
        self.get(lead, "/api/pii/access-log.csv", "export the personal-data access log")


def open_ids(rows: Any) -> list[str]:
    return [r["public_id"] for r in items(rows)]
