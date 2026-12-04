"""Managers reading how support is doing: the dashboard, every report and its CSV, notifications."""

from __future__ import annotations

import datetime as dt

from .base import Scene

REPORTS = [
    "sla",
    "sla/tickets",
    "reviewers",
    "kb",
    "csat",
    "rollout",
    "security",
    "incidents",
    "notifications",
]


class Oversight(Scene):
    """What managers read at the end of the day and the end of the week."""

    def end_of_day(self, manager: str) -> None:
        self.get(manager, "/api/metrics/dashboard", "read the dashboard", window_days=7)
        self.get(manager, "/api/reports/sla", "read the SLA report")
        self.get(manager, "/api/reports/csat", "read the CSAT report")
        self.get(manager, "/api/tickets/board", "open the board", view="open")

    def end_of_week(self, manager: str) -> None:
        month = dt.date.today().strftime("%Y-%m")
        start = (dt.date.today() - dt.timedelta(days=7)).isoformat()
        for report in REPORTS:
            params = (
                {"month": month}
                if report in ("sla", "sla/tickets", "csat", "security", "incidents")
                else {}
            )
            self.get(manager, f"/api/reports/{report}", f"read the {report} report", **params)
            self.get(manager, f"/api/reports/{report}.csv", f"export the {report} report", **params)
        for team in ("compute", "billing", "network"):
            self.get(manager, f"/api/reports/teams/{team}", "read a team report", **{"from": start})
            self.get(
                manager, f"/api/reports/teams/{team}.csv", "export a team report", **{"from": start}
            )
        self.w.tell(f"{manager} reads the week's reports")

    def read_notifications(self) -> None:
        for who, _ in list(self.w.sessions):
            page = self.get(who, "/api/notifications", "read notifications", unread="true") or {}
            rows = page.get("items") or []
            if not rows:
                continue
            if len(rows) == 1 or self.w.rng.random() < 0.3:
                self.post(
                    who, f"/api/notifications/{rows[0]['id']}/read", None, "read a notification"
                )
            else:
                self.post(who, "/api/notifications/read-all", None, "mark all read")

    def head_reads_department(self, head: str) -> None:
        self.get(
            head,
            "/api/requester/department-tickets",
            "read the department's tickets",
            open_only=True,
        )
