"""Setting the vendor up and keeping it configured: people, customers, SLA, workflows, runbooks, notifications, rollout."""

from __future__ import annotations

import datetime as dt

from ..cast import (
    COMPANIES,
    CUSTOMERS,
    EVERYONE,
    INCIDENT_MANAGER,
    KB_EDITOR,
    LEAVER,
    NEW_HIRE,
    STAFF,
    WORKFLOW_ADMIN,
    Persona,
)
from ..idp import Directory, DirectoryAccount
from .base import Scene

MANAGER = "huy.pq"
HEAD = "quang.nv"
SIM_WORKFLOW = "Billing disputes"
HOLIDAYS = [
    ("2027-01-01", "New Year's Day"),
    ("2027-02-16", "Tet holiday"),
    ("2027-04-30", "Reunification Day"),
]
PEOPLE_HEADER = [
    "username",
    "email",
    "first_name",
    "last_name",
    "department_code",
    "line_manager",
    "job_title",
    "location",
    "phone",
    "employee_id",
]


ADD_ONS = {
    WORKFLOW_ADMIN: "urn:smart-ticket:role:system:workflow-admin",
    KB_EDITOR: "urn:smart-ticket:role:system:kb-editor",
    INCIDENT_MANAGER: "urn:smart-ticket:role:system:incident-manager",
}


def csv_rows(header: list[str], rows: list[list[str]]) -> str:
    return "\n".join([",".join(header), *(",".join(r) for r in rows)])


class Admin(Scene):
    """What managers and the workflow admin set up and change."""

    # ── accounts and the org ──

    def create_accounts(self, directory: Directory | None, people: list[Persona]) -> None:
        """IT creates sign-in accounts; a customer's id is the subject Keystone federates from."""
        if directory is None:
            self.w.tell("IT: no directory admin credentials, people must already have accounts")
            return
        for p in people:
            created = directory.ensure(
                DirectoryAccount(
                    p.username,
                    p.first_name,
                    p.last_name,
                    "change-me",
                    p.keycloak_id if p.is_customer else "",
                    "example.test" if p.is_customer else "congty.vn",
                )
            )
            if created:
                self.w.tell(f"IT creates a sign-in account for {p.username}")
            if p.is_customer and directory.id_of(p.username) != p.keycloak_id:
                self.note(
                    p.username,
                    "link to Keystone",
                    f"Keycloak id is {directory.id_of(p.username)}, Keystone expects {p.keycloak_id}: their cloud pages will be empty",
                )

    def import_staff(self, people: list[Persona], reason: str) -> None:
        """HR's export, checked then applied."""
        text = csv_rows(
            PEOPLE_HEADER,
            [
                [
                    p.username,
                    f"{p.username}@congty.vn",
                    p.first_name,
                    p.last_name,
                    p.department,
                    "",
                    p.job_title,
                    "Ho Chi Minh City",
                    "",
                    "",
                ]
                for p in people
            ],
        )
        check = self.post(
            MANAGER,
            "/api/org/import/people?dry_run=true",
            {"csv": text, "reason": reason},
            "check the people import",
        )
        failed = [r for r in (check or {}).get("rows", []) if r.get("error")]
        if check is None or failed:
            if failed:
                self.note(MANAGER, "check the people import", str(failed[0]))
            return
        self.post(
            MANAGER,
            "/api/org/import/people?dry_run=false",
            {"csv": text, "reason": reason},
            "apply the people import",
        )
        self.w.tell(f"{MANAGER} applies HR's import ({len(people)} people)")

    def onboard_customers(self) -> None:
        """Customer people get a record, and each company a tier."""
        on_file = {
            r.get("username") for r in self.rows(MANAGER, "/api/accounts/people", "list people")
        }
        for p in CUSTOMERS:
            if p.username in on_file:
                continue
            self.post(
                MANAGER,
                "/api/accounts/people",
                {
                    "username": p.username,
                    "email": f"{p.username}@example.test",
                    "first_name": p.first_name,
                    "last_name": p.last_name,
                    "job_title": p.job_title,
                    "reason": f"Customer contact at {p.company}",
                },
                "add a customer contact",
            )
        listing = self.get(MANAGER, "/api/infra/customers", "read customers") or {}
        if listing.get("domains_unavailable"):
            self.note(
                MANAGER, "read customers", "Keystone unreachable: is cloud-sim (infra profile) up?"
            )
        known = {c["name"] for c in listing.get("customers") or []}
        for domain in listing.get("unclaimed_domains") or []:
            name = domain.get("name")
            if name in COMPANIES and name not in known:
                self.post(
                    MANAGER,
                    "/api/infra/customers",
                    {
                        "domain_id": domain["id"],
                        "name": name,
                        "tier": COMPANIES[name],
                        "reason": "Signed contract",
                    },
                    "add a customer company",
                )
                self.w.tell(f"{MANAGER} adds {name} as a {COMPANIES[name]} customer")

    def upgrade_tier(self, company: str, tier: str) -> None:
        listing = self.get(MANAGER, "/api/infra/customers", "read customers") or {}
        row = next((c for c in listing.get("customers") or [] if c["name"] == company), None)
        if row and row.get("tier") != tier:
            self.patch(
                MANAGER,
                f"/api/infra/customers/{row['id']}",
                {"tier": tier, "reason": "Contract upgraded"},
                "change a customer's tier",
            )
            self.w.tell(f"{MANAGER} moves {company} to {tier}")

    def place_staff(self) -> None:
        """Makes sure each staff member sits in their department with their base role."""
        hired = [NEW_HIRE] if self.w.memo.get("hired") else []
        for p in [*STAFF, *hired]:
            if p.department and p.department != "IT":
                self.post(
                    MANAGER,
                    f"/api/org/departments/{p.department}/people",
                    {"username": p.username, "reason": "Per HR org chart"},
                    "place someone in a department",
                )
            if p.base_role != "employee":
                self.put(
                    MANAGER,
                    f"/api/accounts/people/{p.username}/base-role",
                    {"role": p.base_role, "reason": f"{p.job_title}"},
                    "set a base role",
                )

    def grant_add_ons(self) -> None:
        """Gives the workflow admin, KB editor and incident manager their add-on roles."""
        for who, role in ADD_ONS.items():
            held = self.rows(
                MANAGER, f"/api/access/people/{who}/assignments", "list someone's grants"
            )
            if any(a.get("role") == role and not a.get("ended_at") for a in held):
                continue
            if self.post(
                MANAGER,
                f"/api/access/people/{who}/assignments",
                {"role": role, "reason": f"{EVERYONE[who].job_title}"},
                "grant an add-on role",
            ):
                self.w.tell(f"{MANAGER} grants {role.rsplit(':', 1)[1]} to {who}")

    def hire(self, directory: Directory | None) -> None:
        self.create_accounts(directory, [NEW_HIRE])
        self.import_staff([NEW_HIRE], "New starter")
        self.put(
            MANAGER,
            f"/api/accounts/people/{NEW_HIRE.username}/base-role",
            {"role": "technician", "reason": "Joined as compute engineer"},
            "set a base role",
        )
        self.get(MANAGER, f"/api/accounts/people/{NEW_HIRE.username}", "read a person")
        self.w.tell(f"{NEW_HIRE.username} joins {NEW_HIRE.department}")

    def leave(self) -> None:
        self.patch(
            MANAGER,
            f"/api/accounts/people/{LEAVER}",
            {"job_title": "Compute engineer (leaving)", "reason": "Resigned, last day Friday"},
            "update a person",
        )
        self.post(
            MANAGER,
            f"/api/accounts/people/{LEAVER}/deactivate",
            {"reason": "Left the company"},
            "deactivate a leaver",
        )
        self.w.tell(f"{LEAVER} leaves the company; their open tickets go back to the team")

    # ── SLA ──

    def tune_sla(self) -> None:
        """A support manager adds holidays, drafts a policy for enterprise compute outages and activates it."""
        calendars = self.rows(MANAGER, "/api/sla/calendars", "read SLA calendars")
        cal = next(iter(calendars), None)
        if cal:
            have = {
                h.get("date")
                for h in self.rows(
                    MANAGER, f"/api/sla/calendars/{cal['id']}/holidays", "read holidays"
                )
            }
            for date, name in HOLIDAYS:
                if date not in have:
                    self.post(
                        MANAGER,
                        f"/api/sla/calendars/{cal['id']}/holidays",
                        {"date": date, "name": name},
                        "add a holiday",
                    )
            self.patch(
                MANAGER,
                f"/api/sla/calendars/{cal['id']}",
                {
                    "working_hours": {
                        d: [["08:00", "17:30"]] for d in ("mon", "tue", "wed", "thu", "fri")
                    }
                    | {"sat": [["08:00", "12:00"]]}
                },
                "change working hours",
            )
        policies = self.rows(MANAGER, "/api/sla/policies", "read SLA policies")
        if any(p["name"] == "Compute P2 (tightened)" for p in policies):
            return
        self.post(
            MANAGER,
            "/api/sla/preview",
            {
                "category": "compute",
                "priority": "P2",
                "start_at": dt.datetime.now(dt.UTC).isoformat(),
            },
            "preview an SLA",
        )
        old = next(
            (
                p
                for p in policies
                if p.get("category") == "compute"
                and p.get("priority") == "P2"
                and p["state"] == "active"
            ),
            None,
        )
        draft = self.post(
            MANAGER,
            "/api/sla/policies",
            {
                "name": "Compute P2 (tightened)",
                "order": 15,
                "category": "compute",
                "priority": "P2",
                "response_minutes": 20,
                "resolution_minutes": 360,
                "calendar_id": cal["id"] if cal else None,
            },
            "draft an SLA policy",
        )
        if draft:
            self.post(
                HEAD,
                f"/api/sla/policies/{draft['id']}/activate",
                {"reason": "Enterprise customers asked for faster compute response"},
                "activate an SLA policy",
            )
            self.w.tell(f"{HEAD} activates 'Compute P2 (tightened)'")
        if old and draft:
            self.post(
                HEAD,
                f"/api/sla/policies/{old['id']}/retire",
                {"reason": "Compute has its own P2 policy now"},
                "retire an SLA policy",
            )

    def read_breaches(self, who: str) -> None:
        self.get(who, "/api/sla/breaches", "read SLA breaches")

    # ── workflows ──

    def build_workflow(self) -> None:
        """The workflow admin builds a billing-dispute workflow, previews and adds its trigger."""
        who = WORKFLOW_ADMIN
        flows = self.rows(who, "/api/lifecycle/workflows", "list workflows")
        self.get(who, "/api/lifecycle/catalog", "read the action catalog")
        if any(f["name"] == SIM_WORKFLOW for f in flows):
            return
        flow = self.post(
            who,
            "/api/lifecycle/workflows",
            {
                "name": SIM_WORKFLOW,
                "description": "Invoice and payment disputes from customers.",
                "transition_policy": "strict",
            },
            "create a workflow",
        )
        if not flow:
            return
        wid = flow["id"]
        made: dict[str, str] = {}
        for name, kind in (
            ("New", "backlog"),
            ("Assigned", "active"),
            ("In progress", "active"),
            ("Waiting on requester", "active"),
            ("Resolved", "completed"),
        ):
            status = self.post(
                who,
                f"/api/lifecycle/workflows/{wid}/statuses",
                {"name": name, "kind": kind},
                "add a status",
            )
            if status and status.get("id"):
                made[name] = status["id"]
        if len(made) < 5:
            detail = self.get(who, f"/api/lifecycle/workflows/{wid}", "read a workflow") or {}
            made |= {s["name"]: s["id"] for s in detail.get("statuses") or [] if s.get("id")}
        steps = [
            ("New", "Assigned", "Assign"),
            ("Assigned", "In progress", "Start"),
            ("In progress", "Waiting on requester", "Ask the customer"),
            ("Waiting on requester", "In progress", "Customer answered"),
            ("In progress", "Resolved", "Resolve"),
        ]
        for a, b, label in steps:
            if a in made and b in made:
                self.post(
                    who,
                    f"/api/lifecycle/workflows/{wid}/transitions",
                    {"from_status_id": made[a], "to_status_id": made[b], "name": label},
                    "add a transition",
                )
        self.post(
            who,
            f"/api/lifecycle/workflows/{wid}/fields",
            {"name": "Invoice number", "field_type": "text", "order": 1},
            "add a field",
        )
        self.post(
            who,
            "/api/lifecycle/fields/validate",
            {"workflow_id": wid, "values": {}},
            "validate fields",
        )
        self.get(
            who,
            "/api/lifecycle/triggers/preview",
            "preview triggers",
            category="billing",
            branch="auto_route",
            priority="P4",
        )
        self.post(
            who,
            f"/api/lifecycle/workflows/{wid}/triggers",
            {
                "category": "billing",
                "branch": "auto_route",
                "priority": "P4",
                "is_active": True,
                "reason": "Low-priority billing questions follow the dispute steps",
            },
            "add a workflow trigger",
        )
        self.w.tell(f"{who} builds the '{SIM_WORKFLOW}' workflow and its trigger")

    def automate(self) -> None:
        """Adds an event rule and an idle timer to the default workflow."""
        who = WORKFLOW_ADMIN
        flows = self.rows(who, "/api/lifecycle/workflows", "list workflows")
        default = next((f for f in flows if f.get("is_default")), None)
        if default is None:
            return
        wid = default["id"]
        rules = self.rows(who, f"/api/lifecycle/workflows/{wid}/event-rules", "list event rules")
        catalog = (
            self.get(who, "/api/lifecycle/event-rules/conditions", "read event conditions") or {}
        )
        events = {e["code"] for e in catalog.get("events") or []}
        if "sla.warning" in events and not any(
            r.get("name") == "Nudge the owner before breach" for r in rules
        ):
            self.post(
                who,
                f"/api/lifecycle/workflows/{wid}/event-rules",
                {
                    "name": "Nudge the owner before breach",
                    "event": "sla.warning",
                    "actions": [
                        {
                            "action": "add_comment",
                            "params": {
                                "visibility": "internal",
                                "body": "SLA warning: this ticket is close to its target.",
                            },
                        }
                    ],
                    "is_active": True,
                    "reason": "Owners miss the bell",
                },
                "add an event rule",
            )
        self.get(who, f"/api/lifecycle/workflows/{wid}/event-rule-runs", "read event rule runs")
        timers = self.rows(who, f"/api/lifecycle/workflows/{wid}/idle-timers", "list idle timers")
        if not any(t.get("status_key") == "waiting_on_requester" for t in timers):
            self.post(
                who,
                f"/api/lifecycle/workflows/{wid}/idle-timers",
                {
                    "status_key": "waiting_on_requester",
                    "business_minutes": 960,
                    "repeat": False,
                    "reason": "Customers who go quiet for two days",
                },
                "add an idle timer",
            )
        self.w.tell(
            f"{who} adds an SLA-warning rule and a two-day idle timer to '{default['name']}'"
        )

    # ── runbooks and categories ──

    def maintain_runbooks(self) -> None:
        books = self.rows(WORKFLOW_ADMIN, "/api/itsm/runbooks", "list runbooks")
        if not any(b["code"] == "RB-RESTART-SERVICE" for b in books):
            self.post(
                WORKFLOW_ADMIN,
                "/api/itsm/runbooks",
                {
                    "code": "RB-RESTART-SERVICE",
                    "title": "Restart a managed service",
                    "executor": "mock",
                    "config": {},
                    "required_fields": ["service"],
                    "target_rule": "any",
                    "risk": "low",
                    "is_active": True,
                },
                "add a runbook",
            )
            self.post(
                HEAD, "/api/itsm/runbooks/RB-RESTART-SERVICE/activate", None, "approve a runbook"
            )
        elif books:
            self.patch(
                WORKFLOW_ADMIN,
                f"/api/itsm/runbooks/{books[0]['code']}",
                {"title": books[0]["title"]},
                "edit a runbook",
            )

    def refine_category(self) -> None:
        """A manager sharpens a category description after a week of wrong routes."""
        cats = self.rows(MANAGER, "/api/categories", "read categories")
        billing = next((c for c in cats if c["slug"] == "billing"), None)
        if billing and "refund" not in billing["description"]:
            self.patch(
                MANAGER,
                "/api/categories/billing",
                {
                    "description": billing["description"].rstrip(".")
                    + ". Refunds, credits and disputed charges belong here too.",
                    "reason": "Refund questions were going to the service desk",
                },
                "change a category description",
            )

    def tune_team(self) -> None:
        self.get(MANAGER, "/api/teams", "list teams")
        self.get(MANAGER, "/api/teams/compute", "read a team")
        self.patch(
            MANAGER,
            "/api/teams/compute",
            {
                "strategy": "least_loaded",
                "max_open_per_member": 12,
                "reason": "Spread compute tickets by load",
            },
            "change a team's assignment",
        )
        self.get(MANAGER, "/api/teams/workload", "read workload")
        self.get(MANAGER, "/api/teams/overview", "read the teams overview")

    # ── notifications ──

    def configure_notifications(self) -> None:
        """Adds a webhook for the vendor's chat-ops channel, adjusts the matrix and a template."""
        self.get(MANAGER, "/api/notifications/events", "read notification events")
        matrix = self.rows(MANAGER, "/api/notifications/matrix", "read the notification matrix")
        breached = next(
            (m for m in matrix if m["event"] == "sla.breached" and m["channel"] == "email"), None
        )
        if breached and not breached["default_on"]:
            self.put(
                MANAGER,
                "/api/notifications/matrix",
                {
                    "changes": [
                        {
                            "event": "sla.breached",
                            "recipient_kind": breached["recipient_kind"],
                            "channel": "email",
                            "default_on": True,
                        }
                    ],
                    "reason": "Leads want breach email",
                },
                "change the notification matrix",
            )
        hooks = self.rows(MANAGER, "/api/notifications/webhooks", "list webhooks")
        if not hooks:
            hook = self.post(
                MANAGER,
                "/api/notifications/webhooks",
                {
                    "name": "Ops chat",
                    "url": "http://localhost:9/ops-chat",
                    "events": ["incident.broadcast", "sla.breached"],
                    "secret": "sim-webhook-secret-0001",
                },
                "add a webhook",
            )
            if hook:
                self.patch(
                    MANAGER,
                    f"/api/notifications/webhooks/{hook['id']}",
                    {"is_active": True},
                    "edit a webhook",
                )
        template = self.get(
            MANAGER, "/api/notifications/templates/ticket.resolved/email/en", "read a template"
        )
        if template:
            self.put(
                MANAGER,
                "/api/notifications/templates/ticket.resolved/email/en",
                {
                    "subject_template": template.get("subject_template")
                    or "Your ticket is resolved",
                    "body_template": template.get("body_template") or "Your ticket is resolved.",
                },
                "save a template",
            )

    def retry_deliveries(self) -> None:
        failed = self.rows(
            MANAGER, "/api/notifications/deliveries", "read deliveries", state="failed"
        )
        if failed:
            self.post(
                MANAGER,
                "/api/notifications/deliveries/retry",
                {"ids": [d["id"] for d in failed[:5]]},
                "retry deliveries",
            )
            self.w.tell(f"{MANAGER} retries {min(5, len(failed))} failed notifications")

    # ── rollout ──

    def pause_and_resume(self, branch: str, reason: str) -> None:
        """Holds a branch back during trouble and turns it back on after."""
        self.get(HEAD, "/api/rollout", "read rollout")
        self.get(HEAD, "/api/thresholds/current", "read thresholds")
        if self.post(HEAD, f"/api/rollout/{branch}/off", {"reason": reason}, "turn a branch off"):
            self.w.tell(f"{HEAD} turns {branch} off: {reason}")
            self.w.memo.setdefault("held", []).append(branch)

    def resume(self) -> None:
        for branch in self.w.memo.pop("held", []):
            if self.post(
                HEAD,
                f"/api/rollout/{branch}/on",
                {"reason": "Incident over", "gate_override_reason": "R&D stage, ADR-0051"},
                "turn a branch on",
            ):
                self.w.tell(f"{HEAD} turns {branch} back on")

    def tighten_gate(self) -> None:
        state = self.get(HEAD, "/api/rollout", "read rollout") or {}
        gate = next(iter(state.get("gates") or []), None)
        if gate:
            self.patch(
                HEAD,
                f"/api/rollout/gates/{gate['id']}",
                {
                    "threshold": gate["threshold"],
                    "window_days": gate["window_days"],
                    "reason": "Reviewed, unchanged",
                },
                "review a rollout gate",
            )
