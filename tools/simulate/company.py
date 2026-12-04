"""One simulated day at the cloud vendor, acted out through the API calls the console and the chat app make."""

from __future__ import annotations

from typing import Any

from . import schedule as sched
from .cast import (
    CUSTOMERS,
    EVERYDAY,
    EVERYONE,
    INCIDENT_MANAGER,
    LEADS,
    LEAVER,
    MANAGERS,
    NEW_HIRE,
    SECURITY,
    SENSITIVE,
    STAFF,
    TECHNICIANS,
    Ask,
)
from .idp import Directory
from .scenes.admin import Admin
from .scenes.customers import Customers
from .scenes.desk import Desk, window
from .scenes.incidents import Incidents, Security
from .scenes.knowledge import Knowledge
from .scenes.oversight import Oversight
from .scenes.people import People
from .world import World

KB_TOPICS = [
    (
        "raising a server quota in a project",
        "Raising your project's server quota",
        "raise-project-server-quota",
        "compute",
    ),
    (
        "restricting SSH in a security group to an office range",
        "Restricting SSH to your office",
        "restrict-ssh-to-office-range",
        "network",
    ),
]


class Company:
    """The vendor and its customers, day after day."""

    def __init__(self, world: World, directory: Directory | None) -> None:
        self.w = world
        self.directory = directory
        self.admin = Admin(world)
        self.customers = Customers(world)
        self.desk = Desk(world)
        self.incidents = Incidents(world)
        self.security = Security(world)
        self.kb = Knowledge(world)
        self.people = People(world)
        self.oversight = Oversight(world)

    # ── the day ──

    def run_day(self, day: sched.Day) -> None:
        w = self.w
        w.day, w.label = day.number, day.label
        w.tell(
            f"════ day {day.number}: {day.label}{' (weekend)' if day.is_weekend else ''} {', '.join(day.events)} ════"
        )
        if sched.SETUP in day.events:
            self.set_up()
        if sched.STAFFING in day.events:
            self.admin.hire(self.directory)
            self.people.new_hire_first_day()
            self.w.memo["hired"] = True
        on_duty = self.on_duty(day)
        w.tell("── 08:30 morning ──")
        asks = self.todays_asks(day)
        morning, afternoon = asks[: len(asks) // 2 + 1], asks[len(asks) // 2 + 1 :]
        for a in morning:
            self.customers.ask(a, situation=day.label)
        if sched.SECURITY in day.events:
            for a in SENSITIVE:
                self.customers.ask(a)
        if day.events and any(e in sched.OUTAGES for e in day.events):
            self.outage(next(e for e in day.events if e in sched.OUTAGES))
        if sched.CLOUD_CHANGES in day.events:
            self.cloud_changes()
        self.wait_for_triage()
        w.tell("── 10:00 the desk ──")
        if not day.is_weekend:
            self.security.triage(SECURITY[0], SECURITY[1])
        self.desk.work_reviews(on_duty)
        self.desk.work_queues(on_duty)
        for who in on_duty[:2]:
            self.desk.investigate(
                who, self.w.rng.choice(["saomai-prod", "hbr-web", "pnp-prod", "klm-stream"])
            )
        w.tell("── 11:30 customers check their tickets ──")
        self.customers.check_in()
        w.tell("── 13:30 afternoon ──")
        for a in afternoon:
            self.customers.ask(a, situation=day.label)
        self.wait_for_triage()
        self.desk.work_reviews(on_duty)
        self.desk.work_queues(on_duty, take=1)
        if not day.is_weekend:
            self.afternoon_chores(day)
        self.customers.check_in()
        self.desk.work_queues(on_duty, take=0)
        w.tell("── 17:00 wrap up ──")
        if not day.is_weekend:
            self.oversight.end_of_day(MANAGERS[1])
            self.admin.read_breaches(MANAGERS[1])
        if sched.WEEK_END in day.events or sched.WRAP_UP in day.events:
            self.oversight.end_of_week(MANAGERS[0])
        if sched.WRAP_UP in day.events:
            self.wrap_up()
        self.oversight.read_notifications()
        for c in CUSTOMERS[: 2 + day.number % 3]:
            self.customers.tidy_conversations(c.username)
        w.sign_everyone_out()

    def on_duty(self, day: sched.Day) -> list[str]:
        """Who works today: everyone on weekdays, the on-call pair at weekends, never the leaver after they left."""
        if day.is_weekend:
            return [INCIDENT_MANAGER, "hoa.lb"]
        people = list(TECHNICIANS)
        if self.w.memo.get("left"):
            people = [p for p in people if p != LEAVER]
        if self.w.memo.get("hired"):
            people.append(NEW_HIRE.username)
        return people

    def todays_asks(self, day: sched.Day) -> list[Ask]:
        """Draws the day's questions: enterprise customers on weekends, billing heavier at month end."""
        pool = list(EVERYDAY)
        if day.is_weekend:
            pool = [a for a in pool if a.who in ("lan.nt", "hai.pnp")]
        if day.date.day >= 28 or day.date.day <= 2:
            pool += [a for a in EVERYDAY if "billing" in a.tags]
        self.w.rng.shuffle(pool)
        seen: set[str] = set()
        picked = []
        for a in pool:
            if a.key not in seen:
                seen.add(a.key)
                picked.append(a)
        return picked[: day.asks]

    def wait_for_triage(self) -> None:
        """Waits until the pipeline has decided every ticket raised today, read from the ticket page."""
        manager = MANAGERS[1]
        pending = [
            r
            for r in self.w.raised.values()
            if r.day == self.w.day and not r.branch and not r.key.startswith("_")
        ]

        def decided() -> bool:
            s = self.w.as_(manager)
            for r in list(pending):
                detail = s.get(f"/api/tickets/{r.public_id}/detail")
                if detail.get("routing"):
                    latest = max(detail["routing"], key=lambda d: d.get("decided_at") or "")
                    r.branch, r.reason = latest["branch"], latest["reason_code"]
                    pending.remove(r)
                    self.w.tell(f"  triage: {r.key} → {r.branch} ({r.reason})")
            return not pending

        if pending and not self.w.wait_until(decided, timeout=600, every=6):
            self.desk.note(manager, "wait for triage", f"still pending: {[r.key for r in pending]}")

    # ── special days ──

    def set_up(self) -> None:
        self.w.tell("── 07:30 the vendor sets itself up ──")
        self.admin.create_accounts(self.directory, [*STAFF, *CUSTOMERS])
        self.admin.place_staff()
        self.admin.grant_add_ons()
        self.admin.onboard_customers()
        self.admin.tune_sla()
        self.admin.build_workflow()
        self.admin.automate()
        self.admin.maintain_runbooks()
        self.admin.configure_notifications()
        self.admin.tune_team()
        self.people.look_up()

    def outage(self, event: str) -> None:
        scenario, title, category, service, reporters = sched.OUTAGES[event]
        if self.incidents.stage(scenario) is None:
            return
        story = self.incidents.scenario_story(scenario)
        self.incidents.wait_for_alerts(2.5)
        keys = []
        companies = {EVERYONE[r].company for r in reporters}
        affected = [c.username for c in CUSTOMERS if c.company in companies]
        for who in reporters + [u for u in affected if u not in reporters]:
            key = f"outage-{scenario}-{who}"
            self.customers.ask(
                Ask(
                    key,
                    who,
                    f"Reports the symptom they see from this outage, in their own words: {story or title}",
                    f"Something is wrong with our service: {title}. Is there an outage?",
                    "",
                    "",
                    "",
                    frozenset({"outage"}),
                ),
                situation="many customers are affected at once",
            )
            keys.append(key)
        self.admin.pause_and_resume("auto_route", f"Outage: {title}")
        self.wait_for_triage()
        pid = self.incidents.run(title, category, service, keys)
        self.desk.ask_console_agent(
            INCIDENT_MANAGER, f"What is wrong with {service}? Check alerts, metrics and logs."
        )
        self.desk.investigate(INCIDENT_MANAGER, service.split()[0])
        self.incidents.wait_for_alerts(2)
        self.incidents.stop_stage()
        if pid:
            self.incidents.unlink_stray(pid)
            self.incidents.resolve(pid, f"Root cause found and fixed: {title}.")
            if event == sched.SECOND_OUTAGE:
                self.incidents.reopen_if_back(pid)
                self.incidents.resolve(pid, "Second fix held for an hour; closing.")
        self.admin.resume()

    def cloud_changes(self) -> None:
        """Customers press buttons on their own servers; a refusal opens the Help Box; support changes things on tickets."""
        lan, hai = "lan.nt", "hai.pnp"
        servers = {s["name"]: s for s in self.customers.look_around(lan)}
        start, end = window(60)
        if "app-01" in servers:
            self.customers.check_metrics(lan, servers["app-01"], start, end)
        if "db-01" in servers:
            request_id = self.customers.press(lan, servers["db-01"], "start")
            self.customers.help_box(lan, servers["db-01"], "won't start", request_id)
        if "stg-app-01" in servers:
            self.customers.press(lan, servers["stg-app-01"], "reboot")
            self.customers.help_box(lan, servers["stg-app-01"], "quota")
        pnp = {s["name"]: s for s in self.customers.look_around(hai)}
        if "batch-worker-02" in pnp:
            self.customers.press(hai, pnp["batch-worker-02"], "start")
        if "lims-01" in pnp:
            self.customers.press(hai, pnp["lims-01"], "stop")
            self.customers.press(hai, pnp["lims-01"], "start")
        self.customers.search_help(lan, "raise quota")
        self.staff_changes()

    def staff_changes(self) -> None:
        """Support works today's cloud tickets with confirmed changes."""
        tech = LEADS.get("IT-COMPUTE", TECHNICIANS[0])
        net = LEADS.get("IT-NETWORK", TECHNICIANS[0])
        servers = {s["name"]: s for s in self.desk.rows(tech, "/api/infra/servers", "list servers")}
        todays = [
            r for r in self.w.raised.values() if r.day == self.w.day and not r.key.startswith("_")
        ]
        for r in todays:
            base = r.key.split("@")[0]
            if base == "report-worker" and "report-worker-01" in servers:
                self.desk.change_cloud(tech, r.public_id, servers["report-worker-01"], "start")
            elif base.startswith("help-stg-app-01") and "stg-app-01" in servers:
                self.desk.change_cloud(tech, r.public_id, servers["stg-app-01"], "reboot")
            elif base == "ssh-open" and "web-03" in servers:
                for group in self.desk.group_ids(net, servers["web-03"]):
                    self.desk.restrict_ssh(net, r.public_id, group)
            elif base.startswith("help-db-01") and "db-01" in servers:
                self.desk.change_cloud(tech, r.public_id, servers["db-01"], "reboot")
        if todays and "cache-01" in servers:
            self.desk.change_cloud(tech, todays[0].public_id, servers["cache-01"], "hard-reboot")
        volumes = self.desk.rows(tech, "/api/infra/volumes", "list volumes")
        spare = next((v for v in volumes if v["name"] == "vol-backup-01"), None)
        if todays and spare and "app-02" in servers:
            self.desk.change_volume(tech, todays[0].public_id, spare, servers["app-02"])
            self.desk.change_volume(
                tech,
                todays[0].public_id,
                self.desk.get(tech, f"/api/infra/volumes/{spare['id']}", "open a volume") or spare,
                servers["app-02"],
            )
        for r in todays[:2]:
            self.desk.run_runbook(tech, r.public_id)

    def afternoon_chores(self, day: sched.Day) -> None:
        self.desk.read_board(MANAGERS[1])
        self.desk.rebalance(MANAGERS[1])
        self.desk.wrong_team(self.w.rng.choice(TECHNICIANS))
        if day.number % 3 == 0:
            self.desk.put_one_back(self.w.rng.choice(TECHNICIANS))
        self.desk.retry_failed_transfers("tu.dv")
        self.admin.retry_deliveries()
        self.people.leave_and_availability(self.w.rng.choice(TECHNICIANS))
        if sched.KNOWLEDGE in day.events:
            topic = KB_TOPICS[(day.number // 7) % len(KB_TOPICS)]
            self.kb.write_from_gap(*topic)
            self.kb.authority()
            slug = self.kb.first_page_slug()
            if slug:
                self.kb.tend_graph(slug)
            self.kb.abandon_a_draft()
            self.kb.fewshot()
        if sched.ACCESS in day.events:
            self.people.custom_role()
            self.people.access_review()
            self.people.head_delegates(LEADS.get("IT-COMPUTE", "hoa.vp"), "IT-COMPUTE", "viet.pv")
            self.admin.leave()
            self.w.memo["left"] = True
        if sched.ORG in day.events:
            self.people.org_change()
            self.admin.upgrade_tier("Kim Long Media", "business")
            self.admin.refine_category()
            self.people.suspend_and_return("my.dg")
            self.people.lead_sets_availability(
                LEADS.get("IT-STORAGE", "khoi.nt"), "storage", "my.dg"
            )
            self.admin.tighten_gate()
        if sched.WEEK_END in day.events:
            self.security.second_look(SECURITY[0])
            self.oversight.head_reads_department(LEADS.get("IT-DESK", "hoa.lb"))

    def wrap_up(self) -> None:
        self.people.retire_audit_role()
        self.people.org_change()
        self.people.sessions(MANAGERS[0])
        for c in CUSTOMERS[:2]:
            self.customers.read_ticket_in_chat(c.username)


def stats(world: World) -> dict[str, Any]:
    return {
        "raised": len(world.raised),
        "findings": len(world.findings),
        "calls": len(world.log.rows),
    }
