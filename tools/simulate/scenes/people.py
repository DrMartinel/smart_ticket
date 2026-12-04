"""People and access: grants, a custom role, an access review, suspensions, leave, availability, sessions."""

from __future__ import annotations

import datetime as dt

from ..cast import KB_EDITOR, NEW_HIRE
from .base import Scene

MANAGER = "huy.pq"
HEAD = "quang.nv"
ROLE_NAME = "Billing auditor"


class People(Scene):
    """What managers and department heads do about who may do what."""

    def look_up(self) -> None:
        self.get(MANAGER, "/api/accounts/staff", "list staff")
        self.get(MANAGER, "/api/access/permissions", "list permissions")
        self.get(MANAGER, "/api/access/roles", "list roles", include_retired=True)
        self.get(MANAGER, f"/api/access/people/{KB_EDITOR}/access", "read someone's access")
        self.get(
            MANAGER,
            f"/api/access/people/{KB_EDITOR}/explain",
            "explain a permission",
            permission="urn:smart-ticket:perm:kb:drafts:manage",
        )
        self.get(
            MANAGER,
            "/api/access/holders",
            "list who holds a permission",
            permission="urn:smart-ticket:perm:infra:read",
        )
        self.get(MANAGER, "/api/access/me", "read my access")
        self.get(MANAGER, "/api/org/departments/IT-COMPUTE", "read a department")
        self.get(MANAGER, "/api/org/departments/IT-COMPUTE/people", "list a department's people")

    def custom_role(self) -> None:
        """Creates a read-only billing auditor role, adjusts it, grants it for a month."""
        roles = self.rows(MANAGER, "/api/access/roles", "list roles")
        role = next((r for r in roles if r["name"] == ROLE_NAME), None)
        if role is None:
            role = self.post(
                MANAGER,
                "/api/access/roles",
                {
                    "name": ROLE_NAME,
                    "description": "Reads reports for the yearly billing audit.",
                    "permissions": ["urn:smart-ticket:perm:reports:operations:read"],
                    "delegable": True,
                    "reason": "External audit, December",
                },
                "create a role",
            )
            if not role:
                return
            self.patch(
                MANAGER,
                f"/api/access/roles/{role['urn']}",
                {
                    "description": "Reads reports and SLA figures for the yearly billing audit.",
                    "reason": "Audit scope widened",
                },
                "edit a role",
            )
        ends = (dt.date.today() + dt.timedelta(days=30)).isoformat() + "T17:00:00+07:00"
        grant = self.post(
            MANAGER,
            "/api/access/people/cuong.lt/assignments",
            {"role": role["urn"], "reason": "Audit liaison", "ends_at": ends},
            "grant a role",
        )
        if grant:
            aid = grant.get("id") or grant.get("assignment_id")
            self.post(
                MANAGER,
                f"/api/access/assignments/{aid}/extend",
                {
                    "ends_at": (dt.date.today() + dt.timedelta(days=45)).isoformat()
                    + "T17:00:00+07:00",
                    "reason": "Audit runs late",
                },
                "extend a grant",
            )
            self.post(
                MANAGER,
                f"/api/access/assignments/{aid}/confirm",
                {"reason": "Checked with the auditor"},
                "confirm a grant",
            )
            self.w.tell(f"{MANAGER} grants '{ROLE_NAME}' to cuong.lt for the audit")
        self.get(
            MANAGER,
            "/api/access/people/cuong.lt/assignments",
            "list someone's grants",
            include_ended=True,
        )

    def head_delegates(self, head: str, department: str, to: str) -> None:
        """A department head lends a delegable role inside their department, then ends it."""
        roles = self.rows(head, "/api/org/delegable-roles", "list delegable roles")
        role = next(iter(roles), None)
        if role is None:
            return
        grant = self.post(
            head,
            f"/api/org/departments/{department}/grants",
            {
                "username": to,
                "role": role.get("urn") or role.get("role"),
                "reason": "Covering while I am away",
            },
            "delegate a role",
        )
        self.get(head, f"/api/org/departments/{department}/grants", "list department grants")
        if grant:
            self.post(
                head,
                f"/api/org/departments/{department}/grants/{grant.get('id') or grant.get('assignment_id')}/end",
                {"reason": "Back from leave"},
                "end a delegated role",
            )

    def retire_audit_role(self) -> None:
        role = next(
            (
                r
                for r in self.rows(MANAGER, "/api/access/roles", "list roles")
                if r["name"] == ROLE_NAME
            ),
            None,
        )
        if role:
            for a in self.rows(
                MANAGER, "/api/access/people/cuong.lt/assignments", "list someone's grants"
            ):
                if a.get("role") == role["urn"] and not a.get("ended_at"):
                    self.post(
                        MANAGER,
                        f"/api/access/assignments/{a['id']}/end",
                        {"reason": "Audit finished"},
                        "end a grant",
                    )
            self.post(
                MANAGER,
                f"/api/access/roles/{role['urn']}/retire",
                {"reason": "Audit finished"},
                "retire a role",
            )

    def access_review(self) -> None:
        """Opens a review of KB editors; reviewers answer from their inbox; the manager closes it."""
        campaign = self.post(
            MANAGER,
            "/api/access/reviews",
            {
                "name": f"KB editors, {dt.date.today():%B %Y}",
                "fallback_reviewer": HEAD,
                "on_no_answer": "flag",
                "role": "urn:smart-ticket:role:system:kb-editor",
            },
            "open an access review",
        )
        if not campaign:
            return
        self.w.tell(f"{MANAGER} opens an access review of KB editors")
        for reviewer in (HEAD, MANAGER):
            for it in self.rows(
                reviewer, "/api/access/reviews/inbox", "open the access review inbox"
            ):
                decision = "revoke" if it.get("user") == "viet.pv" else "keep"
                self.post(
                    reviewer,
                    f"/api/access/reviews/items/{it['id']}/decide",
                    {
                        "decision": decision,
                        "note": "Still edits help pages."
                        if decision == "keep"
                        else "Left the team.",
                    },
                    "answer an access review",
                )
        self.get(MANAGER, "/api/access/reviews", "list access reviews")
        self.get(MANAGER, f"/api/access/reviews/{campaign['id']}", "read an access review")
        self.post(
            MANAGER, f"/api/access/reviews/{campaign['id']}/close", None, "close an access review"
        )

    def suspend_and_return(self, who: str) -> None:
        if self.post(
            MANAGER,
            f"/api/accounts/people/{who}/suspend",
            {"reason": "Lost laptop, until it is wiped"},
            "suspend someone",
        ):
            self.w.tell(f"{MANAGER} suspends {who} (lost laptop)")
            self.post(
                MANAGER,
                f"/api/accounts/people/{who}/reactivate",
                {"reason": "Laptop wiped and replaced"},
                "reactivate someone",
            )

    def org_change(self) -> None:
        """Creates a sub-team under Compute for GPU servers, gives it a head, then folds it back."""
        departments = {
            d["code"]
            for d in self.rows(
                MANAGER, "/api/org/departments", "list departments", include_archived=True
            )
        }
        if "IT-COMPUTE-GPU" not in departments:
            self.post(
                MANAGER,
                "/api/org/departments",
                {
                    "code": "IT-COMPUTE-GPU",
                    "name": "GPU servers",
                    "parent": "IT-COMPUTE",
                    "reason": "Pilot for GPU customers",
                },
                "create a department",
            )
            self.patch(
                MANAGER,
                "/api/org/departments/IT-COMPUTE-GPU",
                {"head": "hoa.vp", "reason": "Compute lead runs the pilot"},
                "set a department head",
            )
            self.post(
                MANAGER,
                "/api/org/departments/IT-COMPUTE-GPU/move",
                {"parent": "IT-COMPUTE", "reason": "Stays under compute"},
                "move a department",
            )
            self.w.tell(f"{MANAGER} sets up a GPU pilot team under Compute")
        else:
            self.post(
                MANAGER,
                "/api/org/departments/IT-COMPUTE-GPU/archive",
                {"reason": "Pilot over"},
                "archive a department",
            )

    def leave_and_availability(self, who: str) -> None:
        s = self.w.as_(who)
        start = dt.date.today() + dt.timedelta(days=self.w.rng.randint(3, 10))
        leave = self.post(
            who,
            "/api/me/leaves",
            {
                "starts_on": start.isoformat(),
                "ends_on": (start + dt.timedelta(days=1)).isoformat(),
                "note": "Family event",
            },
            "book leave",
        )
        self.get(who, "/api/me/availability", "read my availability")
        self.put(who, "/api/me/availability", {"is_available": False}, "go off duty")
        self.put(who, "/api/me/availability", {"is_available": True}, "go on duty")
        if leave and self.w.rng.random() < 0.3:
            self.delete(who, f"/api/me/leaves/{leave['id']}", action="cancel leave")
        del s

    def lead_sets_availability(self, lead: str, team: str, member: str) -> None:
        self.put(
            lead,
            f"/api/teams/{team}/members/{member}/availability",
            {"is_available": False},
            "take someone off the rota",
        )
        self.put(
            lead,
            f"/api/teams/{team}/members/{member}/availability",
            {"is_available": True},
            "put someone on the rota",
        )

    def sessions(self, who: str) -> None:
        listing = self.rows(who, "/api/auth/sessions", "list my sessions")
        old = [x for x in listing if not x.get("current")]
        if old:
            self.delete(who, f"/api/auth/sessions/{old[0]['family']}", action="end an old session")

    def new_hire_first_day(self) -> None:
        self.get(NEW_HIRE.username, "/api/accounts/me", "read my profile")
        self.put(
            NEW_HIRE.username, "/api/notifications/language", {"language": "en"}, "set my language"
        )
        prefs = self.rows(
            NEW_HIRE.username, "/api/notifications/preferences", "read my notification settings"
        )
        if prefs:
            first = prefs[0]
            self.put(
                NEW_HIRE.username,
                "/api/notifications/preferences",
                [
                    {
                        "event": first["event"],
                        "channel": first.get("channel", "email"),
                        "enabled": False,
                    }
                ],
                "change my notification settings",
            )
