"""Support staff: the review queue, team queues, ticket work, cues, the cloud pages, changes and runbooks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from ..cast import EVERYONE, LEADS, TECHNICIANS
from ..world import items
from .base import Scene

SECURITY_QUEUES = {"injection", "pii_verify"}
EXPECTED_CATEGORY = {
    "quota-staging": "compute",
    "backup-volume": "billing",
    "ssh-open": "network",
    "report-worker": "compute",
    "invoice-question": "billing",
    "dr-test": "compute",
    "lims-slow": "compute",
    "api-key-expired": "access",
    "add-user": "access",
    "transcode-backlog": "compute",
    "cdn-cache": "platform",
    "snapshot-howto": "storage",
    "payment-failed": "billing",
    "need-human": "billing",
}
TEAM_OF = {
    "IT-DESK": "other",
    "IT-COMPUTE": "compute",
    "IT-STORAGE": "storage",
    "IT-NETWORK": "network",
    "IT-PLATFORM": "platform",
    "IT-ACCESS": "access",
    "IT-BILLING": "billing",
    "IT-SECURITY": "security",
}


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat().replace("+00:00", "Z")


def window(minutes: int = 60) -> tuple[str, str]:
    end = datetime.now(UTC)
    return iso(end - timedelta(minutes=minutes)), iso(end)


class Desk(Scene):
    """What the support desk does all day."""

    # ── review ──

    def work_reviews(self, reviewers: list[str], per_person: int = 3) -> None:
        """Reviewers claim items, read the ticket and decide."""
        for who in reviewers:
            queue = self.rows(who, "/api/review/queue", "open the review queue")
            for item in [
                i for i in queue if i["queue"] not in SECURITY_QUEUES and i["state"] == "pending"
            ][:per_person]:
                self.review(who, item)

    def review(self, who: str, item: dict[str, Any]) -> None:
        if not self.post(who, f"/api/review/items/{item['id']}/claim", None, "claim a review"):
            return
        self.get(who, f"/api/review/items/{item['id']}", "read a review")
        pid = item["ticket_public_id"]
        detail = self.get(who, f"/api/tickets/{pid}/detail", "read the ticket") or {}
        self.w.pause()
        if item.get("comment"):
            choice = "show" if self.w.rng.random() < 0.8 else "discard"
            self.post(
                who,
                f"/api/review/items/{item['id']}/comment-decision",
                {"choice": choice},
                "decide a held comment",
            )
            self.w.tell(f"{who} {choice}s a held comment on {pid}")
            return
        body = self.decision(item, detail)
        if item["queue"] == "runbook_approval":
            self.get(
                who, f"/api/itsm/review-items/{item['id']}/runbook", "read the proposed runbook"
            )
            if self.w.rng.random() < 0.6:
                self.execute_runbook_from_review(who, item, detail)
                return
            body = {
                "action_taken": "reject",
                "override_reason": "Doing this one by hand.",
                "time_spent_sec": 140,
            }
        if self.post(who, f"/api/review/items/{item['id']}/decide", body, "decide a review"):
            self.w.tell(f"{who} decides {pid} ({item['queue']}): {body['action_taken']}")

    def decision(self, item: dict[str, Any], detail: dict[str, Any]) -> dict[str, Any]:
        """What a careful reviewer does with the proposal in front of them."""
        key = self.key_of(item["ticket_public_id"]).split("@")[0]
        expected = EXPECTED_CATEGORY.get(key)
        chosen = (detail.get("ai") or {}).get("category") or detail.get("category")
        spent = self.w.rng.randint(45, 420)
        if expected and chosen and chosen != expected:
            return {
                "action_taken": "reroute",
                "category_verdict": "wrong",
                "corrected_category": expected,
                "kb_verdict": "not_applicable",
                "override_reason": self.w.say(
                    TECHNICIANS[0],
                    f"A one-line reason why this ticket belongs to {expected}, not {chosen}",
                    f"This is a {expected} request.",
                ),
                "time_spent_sec": spent,
            }
        roll = self.w.rng.random()
        if roll < 0.08 and detail.get("priority") in ("P1", "P2"):
            return {
                "action_taken": "escalate",
                "category_verdict": "correct",
                "override_reason": "Customer impact is high; lead should see it.",
                "time_spent_sec": spent,
            }
        if roll < 0.75:
            return {
                "action_taken": "approve",
                "category_verdict": "correct",
                "kb_verdict": "not_applicable",
                "time_spent_sec": spent,
            }
        return {
            "action_taken": "reroute",
            "category_verdict": "correct",
            "kb_verdict": "not_applicable",
            "override_reason": "Sending to the team to work by hand.",
            "time_spent_sec": spent,
        }

    # ── team queues and ticket work ──

    def work_queues(self, people: list[str], take: int = 2) -> None:
        for who in people:
            team = TEAM_OF.get(EVERYONE[who].department)
            if team:
                page = (
                    self.get(
                        who, f"/api/teams/{team}/queue", "open the team queue", unassigned=True
                    )
                    or {}
                )
                for row in items(page)[:take]:
                    self.take(who, row)
            self.progress(who)

    def take(self, who: str, row: dict[str, Any]) -> None:
        pid = row["public_id"]
        if not self.post(
            who, f"/api/tickets/{pid}/take", {"expected_version": row["version"]}, "take a ticket"
        ):
            return
        self.w.tell(f"{who} takes {pid}")
        self.get(who, f"/api/tickets/{pid}", "open the ticket")
        self.get(who, f"/api/tickets/{pid}/sla", "read the ticket's SLA")
        self.read_cues(who, pid)
        self.move(who, pid, "in_progress")

    def progress(self, who: str) -> None:
        """Works the person's own tickets: asks for detail, investigates, resolves."""
        page = self.get(who, "/api/tickets", "open my tickets", view="mine") or {}
        for row in items(page):
            pid, status = row["public_id"], row["status"]["key"]
            if row["status"].get("is_completed") or row.get("stage") == "review":
                continue
            raised = next((r for r in self.w.raised.values() if r.public_id == pid), None)
            if status == "waiting_on_requester":
                continue
            if status not in ("in_progress",):
                if not self.move(who, pid, "in_progress"):
                    self.move(who, pid, "assigned")
                    continue
            self.w.pause(0.5)
            if raised is not None and not raised.replied and self.w.rng.random() < 0.4:
                ask = self.w.say(
                    who,
                    "Asks the customer one precise question needed to continue",
                    "Could you tell me when this started and which server it affects?",
                )
                self.comment(who, pid, ask, wait=True)
                continue
            if self.w.rng.random() < 0.5:
                self.comment(
                    who,
                    pid,
                    self.w.say(
                        who,
                        "A short internal note on what they checked",
                        "Checked metrics and logs, nothing unusual on the host.",
                    ),
                    internal=True,
                )
            if self.w.rng.random() < 0.15:
                self.change_priority(who, row)
            fix = self.w.say(
                who,
                "Tells the customer it is fixed and what was done, in two sentences",
                "This is fixed on our side now. Let us know if it comes back.",
            )
            self.comment(who, pid, fix)
            if not self.move(who, pid, "resolved"):
                self.move(who, pid, "done")

    def change_priority(self, who: str, row: dict[str, Any]) -> None:
        current = row.get("priority") or "P3"
        to = {"P4": "P3", "P3": "P2", "P2": "P3", "P1": "P2"}[current]
        self.patch(
            who,
            f"/api/tickets/{row['public_id']}/priority",
            {
                "priority": to,
                "reason": "Impact is different from what the ticket first said.",
                "expected_version": self.version(who, row["public_id"]),
            },
            "change priority",
        )

    def rebalance(self, manager: str) -> None:
        """A manager reads workload and moves a ticket from the busiest person."""
        for team in ("compute", "network", "billing", "other"):
            load = self.get(manager, f"/api/teams/{team}/workload", "read team workload") or {}
            members = load.get("members") or []
            busy = sorted(members, key=lambda m: m["open"], reverse=True)
            free = [m for m in members if m["available"] and not m["on_leave"]]
            if not busy or not free or busy[0]["open"] < 2:
                continue
            page = (
                self.get(
                    manager, "/api/tickets", "list open tickets", view="open", owner=busy[0]["user"]
                )
                or {}
            )
            row = next(iter(items(page)), None)
            to = min(free, key=lambda m: m["open"])["user"]
            if row and to != busy[0]["user"]:
                self.get(
                    manager,
                    f"/api/tickets/{row['public_id']}/reassign-options",
                    "read reassign options",
                )
                if self.post(
                    manager,
                    f"/api/tickets/{row['public_id']}/reassign",
                    {
                        "to_user": to,
                        "reason_code": "workload",
                        "note": "Evening out the queue.",
                        "expected_version": row["version"],
                    },
                    "reassign",
                ):
                    self.w.tell(
                        f"{manager} moves {row['public_id']} from {busy[0]['user']} to {to}"
                    )
                return

    def put_one_back(self, who: str) -> None:
        page = self.get(who, "/api/tickets", "open my tickets", view="mine") or {}
        row = next((r for r in items(page) if not r["status"].get("is_completed")), None)
        if row and self.post(
            who,
            f"/api/tickets/{row['public_id']}/put-back",
            {"expected_version": row["version"]},
            "put a ticket back",
        ):
            self.w.tell(f"{who} puts {row['public_id']} back in the team queue")

    def wrong_team(self, who: str) -> None:
        """Sends a ticket to the team it belongs to."""
        page = self.get(who, "/api/tickets", "open my tickets", view="mine") or {}
        for row in items(page):
            key = self.key_of(row["public_id"]).split("@")[0]
            right = EXPECTED_CATEGORY.get(key)
            if right and row.get("category") and row["category"] != right:
                if self.post(
                    who,
                    f"/api/tickets/{row['public_id']}/reassign",
                    {
                        "to_category": right,
                        "reason_code": "wrong_team",
                        "note": f"Belongs to {right}.",
                        "expected_version": row["version"],
                    },
                    "send to the right team",
                ):
                    self.w.tell(f"{who} sends {row['public_id']} to {right}")
                return

    # ── cues and the cloud pages ──

    def read_cues(self, who: str, pid: str) -> None:
        cues = self.get(who, f"/api/tickets/{pid}/cues", "read the ticket's cues") or {}
        runs = cues.get("runs") or []
        if runs and not runs[-1].get("resources"):
            servers = self.rows(who, "/api/infra/servers", "list servers")
            if servers:
                self.post(
                    who,
                    f"/api/tickets/{pid}/cues/resources",
                    {"kind": "server", "resource_id": self.w.rng.choice(servers)["id"]},
                    "link a resource to a ticket",
                )

    def investigate(self, who: str, project_hint: str = "") -> None:
        """A technician walks the Cloud pages: projects, a server, its metrics, logs and traces."""
        projects = self.rows(who, "/api/infra/projects", "list projects")
        project = next(
            (p for p in projects if p["name"] == project_hint), projects[0] if projects else None
        )
        if project is None:
            return
        pid = project["id"]
        servers = self.rows(who, "/api/infra/servers", "list servers", project_id=pid)
        for kind in ("volumes", "networks"):
            rows = self.rows(who, f"/api/infra/{kind}", f"list {kind}", project_id=pid)
            if rows:
                self.get(who, f"/api/infra/{kind}/{rows[0]['id']}", f"open one of the {kind}")
        if servers:
            server = self.get(who, f"/api/infra/servers/{servers[0]['id']}", "open a server") or {}
            for group in self.group_ids(who, server)[:1]:
                self.get(who, f"/api/infra/security-groups/{group}", "open a security group")
        start, end = window(90)
        self.get(who, "/api/infra/catalog", "read the metric catalog")
        self.get(who, "/api/infra/alerts", "read alerts", project_id=pid)
        self.get(who, "/api/infra/alerts/silences", "read silences", project_id=pid)
        self.post(
            who,
            "/api/infra/metrics/query",
            {
                "metric": "cloud_volume_read_latency_seconds",
                "start": start,
                "end": end,
                "step_seconds": 60,
                "aggregate": "max",
                "by": ["volume_id"],
                "project_id": pid,
            },
            "chart volume latency",
        )
        self.post(
            who,
            "/api/infra/metrics/promql",
            {
                "promql": "max by (server_id) (cloud_server_cpu_utilization_ratio)",
                "start": start,
                "end": end,
                "step_seconds": 120,
                "project_id": pid,
            },
            "run PromQL",
        )
        self.post(
            who,
            "/api/infra/logs/search",
            {"start": start, "end": end, "text": "timeout", "size": 20, "project_id": pid},
            "search logs",
        )
        traces = self.post(
            who,
            "/api/infra/traces/search",
            {"start": start, "end": end, "min_duration_ms": 800, "size": 5, "project_id": pid},
            "search traces",
        )
        first = next(iter((traces or {}).get("spans") or []), None)
        if first and first.get("trace_id"):
            self.get(who, f"/api/infra/traces/{first['trace_id']}", "open a trace")

    def work_on(self, who: str, pid: str) -> bool:
        """Takes the ticket unless the person already works on it."""
        row = self.get(who, f"/api/tickets/{pid}", "open the ticket") or {}
        if not row or row.get("assignee") == who:
            return bool(row)
        took = self.post(
            who, f"/api/tickets/{pid}/take", {"expected_version": row["version"]}, "take a ticket"
        )
        if took is not None:
            self.w.tell(f"{who} takes {pid}")
        return took is not None

    def change_cloud(self, who: str, pid: str, server: dict[str, Any], kind: str) -> None:
        """A confirmed change on a ticket: reboot, hard reboot, start or stop."""
        if not self.work_on(who, pid):
            return
        body: dict[str, Any] = {"public_id": pid}
        if kind == "reboot":
            body["type"] = "soft"
        if self.post(who, f"/api/infra/servers/{server['id']}/{kind}", body, f"{kind} a server"):
            self.w.tell(f"{who} runs {kind} on {server['name']} for {pid}")

    def change_volume(
        self, who: str, pid: str, volume: dict[str, Any], server: dict[str, Any]
    ) -> None:
        if not self.work_on(who, pid):
            return
        if volume.get("attachments") or volume.get("status") == "in-use":
            self.post(
                who,
                f"/api/infra/volumes/{volume['id']}/detach",
                {"public_id": pid},
                "detach a volume",
            )
        else:
            self.post(
                who,
                f"/api/infra/volumes/{volume['id']}/attach",
                {"public_id": pid, "server_id": server["id"]},
                "attach a volume",
            )

    def group_ids(self, who: str, server: dict) -> list[str]:
        """The ids of the security groups a server names, read from its project's networks."""
        named = set(server.get("security_groups") or [])
        ids: list[str] = []
        project = {"project_id": server["project_id"]} if server.get("project_id") else {}
        for net in self.rows(who, "/api/infra/networks", "list networks", **project):
            detail = self.get(who, f"/api/infra/networks/{net['id']}", "open a network") or {}
            for g in detail.get("security_groups") or []:
                if g.get("name") in named and g["id"] not in ids:
                    ids.append(g["id"])
        return ids

    def restrict_ssh(self, who: str, pid: str, group_id: str) -> None:
        """Replaces an open SSH rule with one for the customer's office range."""
        group = (
            self.get(who, f"/api/infra/security-groups/{group_id}", "open a security group") or {}
        )
        added = self.post(
            who,
            f"/api/infra/security-groups/{group_id}/rules",
            {
                "public_id": pid,
                "direction": "ingress",
                "protocol": "tcp",
                "port_range_min": 22,
                "port_range_max": 22,
                "remote_ip_prefix": "198.51.100.0/24",
            },
            "add a security rule",
        )
        wide = next(
            (
                r
                for r in group.get("rules") or []
                if r.get("port_range_min") == 22 and r.get("remote_ip_prefix") == "0.0.0.0/0"
            ),
            None,
        )
        if added and wide:
            self.delete(
                who,
                f"/api/infra/security-groups/{group_id}/rules",
                {"public_id": pid, "rule_id": wide["id"]},
                "remove a security rule",
            )
            self.w.tell(f"{who} restricts SSH on {group.get('name', group_id)} to 198.51.100.0/24")

    def ask_console_agent(self, who: str, question: str) -> None:
        """A staff member asks the console agent, as the Investigate button does."""
        started = self.post(
            who,
            "/api/agent/turns",
            {"message": question, "surface": "console"},
            "ask the console agent",
        )
        if started:
            self.w.tell(f"{who} asks the console agent: {question[:80]}")

    # ── runbooks ──

    def execute_runbook_from_review(
        self, who: str, item: dict[str, Any], detail: dict[str, Any]
    ) -> None:
        proposal = (
            self.get(
                who, f"/api/itsm/review-items/{item['id']}/runbook", "read the proposed runbook"
            )
            or {}
        )
        payload = dict(proposal.get("draft_payload") or {})
        run = self.post(
            who,
            f"/api/itsm/review-items/{item['id']}/execute",
            {"payload": payload},
            "run a runbook from review",
        )
        if run:
            self.w.tell(f"{who} approves and runs the runbook on {item['ticket_public_id']}")
            self.settle_execution(who, run)

    def run_runbook(self, who: str, pid: str) -> None:
        offered = (
            self.get(who, f"/api/itsm/tickets/{pid}/runbooks", "list a ticket's runbooks") or {}
        )
        catalog = [
            r for r in offered.get("catalog") or [] if r.get("runnable") and r.get("risk") == "low"
        ]
        if not catalog:
            return
        rb = catalog[0]
        reporter = (self.get(who, f"/api/tickets/{pid}", "open the ticket") or {}).get("reporter")
        payload = {
            f: reporter if "user" in f else "/apps/vpn-users"
            for f in rb.get("required_fields") or []
        }
        run = self.post(
            who,
            f"/api/itsm/tickets/{pid}/runbooks/{rb['code']}/execute",
            {"payload": payload},
            "run a runbook",
        )
        if run:
            self.w.tell(f"{who} runs {rb['code']} on {pid}")
            self.settle_execution(who, run)

    def settle_execution(self, who: str, run: dict[str, Any]) -> None:
        eid = run.get("id") or run.get("execution_id")
        if eid and run.get("state") in ("needs_attention", "outcome_unknown", "running"):
            self.post(
                who,
                f"/api/itsm/executions/{eid}/resolve",
                {"state": "succeeded", "note": "Checked by hand: the change is in place."},
                "resolve a runbook run",
            )

    # ── lifecycle odds and ends ──

    def retry_failed_transfers(self, who: str) -> None:
        failed = self.rows(who, "/api/lifecycle/transfers/failed", "list failed transfers")
        for row in failed[:2]:
            pid = row.get("ticket_public_id")
            if pid:
                self.get(
                    who, f"/api/lifecycle/tickets/{pid}/transfers", "read a ticket's transfers"
                )
                self.post(who, f"/api/lifecycle/tickets/{pid}/retry", None, "retry a transfer")

    def read_board(self, who: str) -> None:
        self.get(who, "/api/tickets/board", "open the board", view="open")
        self.get(who, "/api/tickets/summary", "read the ticket summary", view="open")
        self.get(who, "/api/tickets", "search tickets", view="all", q="slow")


def leads() -> list[str]:
    return list(LEADS.values())
