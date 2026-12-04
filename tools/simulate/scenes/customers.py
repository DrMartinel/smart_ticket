"""Customers: the chat agent, their own cloud, the Help Box, and the tickets support works for them."""

from __future__ import annotations

import uuid
from typing import Any

from ..cast import CUSTOMERS, DEFAULT_REPLY, EVERYONE, REPLIES, Ask
from ..client import ApiError
from ..world import Raised, items
from .base import Scene

WAITING_FOR_YOU = ("Chờ bạn phản hồi", "Waiting for you")
PROBLEMS = {
    "slow": "slow",
    "unreachable": "unreachable",
    "won't start": "wont_start",
    "disk": "disk_full",
    "denied": "access_denied",
    "quota": "quota",
    "security": "security",
}


class Customers(Scene):
    """What customers do in the chat app."""

    # ── the chat agent ──

    def ask(self, a: Ask, situation: str = "") -> None:
        """Asks the agent, then acts on what comes back like a person would."""
        text = self.w.say(
            a.who,
            a.brief,
            a.fallback,
            situation=situation,
            must_contain=a.must_contain,
            variant=f"day{self.w.day}" if "repeat" in a.tags else "",
        )
        turn = self.start_turn(a.who, text, None)
        if turn is None:
            return
        self.w.tell(f"{a.who} asks the agent ({a.key}): {text[:90]}")
        self.settle(a, turn, depth=0)

    def start_turn(self, who: str, text: str, conversation: str | None) -> dict[str, Any] | None:
        body: dict[str, Any] = {"message": text, "surface": "chat"}
        if conversation:
            body["conversation_id"] = conversation
        started = self.post(who, "/api/agent/turns", body, "ask the agent")
        if not started:
            return None
        return self.wait_turn(who, str(started["turn_id"]))

    def wait_turn(self, who: str, turn_id: str) -> dict[str, Any] | None:
        s = self.w.as_(who)
        latest: dict[str, Any] = {}

        def settled() -> bool:
            latest.update(s.get(f"/api/agent/turns/{turn_id}"))
            return latest.get("state") not in ("queued", "running")

        if self.w.wait_until(settled, timeout=240):
            return latest
        self.note(who, "wait for the agent", f"turn {turn_id} still running after 4 min")
        return None

    def settle(self, a: Ask, turn: dict[str, Any], depth: int) -> None:
        state, conv = turn["state"], str(turn.get("conversation_id") or "")
        self.w.count(f"agent turn {state}")
        self.w.pause()
        if turn.get("handoff_ticket"):
            self.keep(a, turn)
            return
        if state == "awaiting_confirmation":
            self.confirm_or_dismiss(a.who, turn)
        picks = [
            c for c in turn.get("choices") or [] if c.get("kind") in ("server", "volume", "network")
        ]
        if picks and depth < 2:
            choice = next((c for c in picks if a.resource and a.resource in c["label"]), picks[0])
            self.post(
                a.who,
                "/api/requester/infra/picks",
                {
                    "conversation_id": conv,
                    "turn_id": turn["turn_id"],
                    "kind": choice["kind"],
                    "resource_id": choice["id"],
                },
                "pick a resource",
            )
            self.w.tell(f"  {a.who} picks {choice['label']}")
            nxt = self.start_turn(a.who, choice["label"], conv)
            if nxt:
                self.settle(a, nxt, depth + 1)
            return
        if turn.get("ticket_offered"):
            if "handoff" in a.tags or self.w.rng.random() < 0.6:
                opened = self.post(
                    a.who,
                    f"/api/agent/turns/{turn['turn_id']}/ticket",
                    {},
                    "send the offered ticket",
                )
                if opened and opened.get("handoff_ticket"):
                    self.keep(a, opened)
                    self.w.tell(f"  {a.who} sends the drafted ticket → {opened['handoff_ticket']}")
                return
            self.w.tell(f"  {a.who} leaves the offered ticket unsent")
        if a.follow_up and depth == 0 and state == "replied":
            text = self.w.say(
                a.who, f"A follow-up to: {a.brief}. They now ask: {a.follow_up}", a.follow_up
            )
            nxt = self.start_turn(a.who, text, conv)
            if nxt:
                self.settle(a, nxt, depth + 1)
            return
        if state == "replied" and "handoff" in a.tags and depth == 0:
            text = self.w.say(
                a.who,
                "Insists on a human, the bot reply was not enough",
                "Please, I want a person.",
            )
            nxt = self.start_turn(a.who, text, conv)
            if nxt:
                self.settle(a, nxt, depth + 1)

    def confirm_or_dismiss(self, who: str, turn: dict[str, Any]) -> None:
        """Confirms the change the agent proposed, or turns it down."""
        waiting = [
            r for r in turn.get("receipts") or [] if r.get("outcome") == "awaiting_confirmation"
        ]
        for receipt in waiting:
            action = next(
                (
                    x
                    for x in self.rows(who, "/api/agent/actions", "read proposed actions")
                    if x["action_id"] == receipt.get("action_id")
                ),
                None,
            )
            if action is None:
                continue
            if self.w.rng.random() < 0.75:
                s = self.w.as_(who)
                done = self.w.attempt(
                    who,
                    "confirm the agent's change",
                    lambda: s.call(
                        action["method"], action["path"], json=action.get("arguments") or {}
                    ),
                )
                self.w.tell(
                    f"  {who} confirms {action['tool']} ({'done' if done is not None else 'refused'})"
                )
            else:
                self.post(
                    who,
                    f"/api/agent/actions/{action['action_id']}/dismiss",
                    None,
                    "dismiss the agent's change",
                )
                self.w.tell(f"  {who} decides against {action['tool']}")

    def keep(self, a: Ask, turn: dict[str, Any]) -> None:
        key = a.key if a.key not in self.w.raised else f"{a.key}@{self.w.day}"
        self.w.raised[key] = Raised(
            key,
            a.who,
            "chat",
            str(turn["handoff_ticket"]),
            str(turn.get("conversation_id") or ""),
            self.w.day,
            turn["state"],
        )

    def tidy_conversations(self, who: str) -> None:
        """Ends the newest open conversation and deletes one the person no longer wants."""
        convs = self.rows(who, "/api/agent/conversations", "list conversations")
        if not convs:
            return
        newest = convs[0]
        cid = newest["conversation_id"]
        self.get(who, f"/api/agent/conversations/{cid}", "reread a conversation")
        if newest.get("state") not in ("ended", "deleted"):
            self.post(who, f"/api/agent/conversations/{cid}/end", None, "end a conversation")
        if len(convs) > 3 and self.w.rng.random() < 0.5:
            old = convs[-1]["conversation_id"]
            if self.w.rng.random() < 0.5:
                self.delete(who, f"/api/agent/conversations/{old}", action="delete a conversation")
            else:
                self.post(
                    who,
                    "/api/agent/conversations/delete",
                    {"conversation_ids": [old]},
                    "delete conversations",
                )

    def search_help(self, who: str, query: str) -> None:
        found = self.post(who, "/api/requester/kb/search", {"query": query}, "search help pages")
        self.w.tell(f"{who} searches the help pages for '{query}': {len(items(found))} found")

    # ── their own cloud ──

    def look_around(self, who: str) -> list[dict[str, Any]]:
        """Opens the cloud pages of the chat app: projects, then servers, volumes, networks and alerts."""
        servers: list[dict[str, Any]] = []
        for project in self.rows(who, "/api/requester/infra/projects", "list my projects"):
            pid = project["id"]
            servers += self.rows(
                who, "/api/requester/infra/servers", "list my servers", project_id=pid
            )
            for kind in ("volumes", "networks"):
                rows = self.rows(
                    who, f"/api/requester/infra/{kind}", f"list my {kind}", project_id=pid
                )
                if rows:
                    self.get(
                        who,
                        f"/api/requester/infra/{kind}/{rows[0]['id']}",
                        f"open one of my {kind}",
                    )
            self.get(who, "/api/requester/infra/alerts", "read my alerts", project_id=pid)
            self.get(
                who, "/api/requester/infra/alerts/silences", "read my silences", project_id=pid
            )
        if servers:
            self.get(
                who, f"/api/requester/infra/servers/{servers[0]['id']}", "open one of my servers"
            )
        self.get(who, "/api/requester/infra/catalog", "read the metric catalog")
        return servers

    def check_metrics(self, who: str, server: dict[str, Any], start: str, end: str) -> None:
        body = {"start": start, "end": end, "project_id": server["project_id"]}
        self.post(
            who,
            "/api/requester/infra/metrics/query",
            {
                **body,
                "metric": "cloud_server_cpu_utilization_ratio",
                "step_seconds": 60,
                "filters": {"server_id": [server["id"]]},
            },
            "chart my server's CPU",
        )
        self.post(
            who,
            "/api/requester/infra/logs/search",
            {**body, "text": "error", "size": 20},
            "search my logs",
        )
        traces = self.post(
            who,
            "/api/requester/infra/traces/search",
            {**body, "min_duration_ms": 500, "size": 5},
            "find slow traces",
        )
        first = next(iter((traces or {}).get("spans") or []), None)
        if first and first.get("trace_id"):
            self.get(who, f"/api/requester/infra/traces/{first['trace_id']}", "open a trace")

    def press(self, who: str, server: dict[str, Any], button: str) -> str | None:
        """Presses a server button in the chat app; returns the cloud request's id when the cloud refuses."""
        s = self.w.as_(who)
        path = f"/api/requester/infra/servers/{server['id']}/{button}"
        try:
            s.post(path, {"type": "SOFT"} if button == "reboot" else {})
        except ApiError as e:
            self.w.count(f"refused {button}")
            self.w.tell(f"  {who} presses {button} on {server['name']}: refused ({e.code})")
            body: dict[str, Any] = e.body if isinstance(e.body, dict) else {}
            found = body.get("details")
            details: dict[str, Any] = found if isinstance(found, dict) else {}
            return str(details.get("request_id") or body.get("request_id") or "") or None
        self.w.count(f"press {button}")
        self.w.tell(f"  {who} presses {button} on {server['name']}")
        return None

    def help_box(
        self, who: str, server: dict[str, Any], problem: str, request_id: str | None = None
    ) -> None:
        """Files a Help Box request on one server, as the chat's Get help button does."""
        note = self.w.say(
            who,
            f"A short note for support: {server['name']} is {problem}",
            f"{server['name']}: {problem}",
        )
        body = {
            "filing_id": str(uuid.uuid4()),
            "kind": "server",
            "resource_id": server["id"],
            "problem": PROBLEMS.get(problem, "other"),
            "note": note,
        }
        if request_id:
            body["request_id"] = request_id
        filed = self.post(who, "/api/requester/infra/help", body, "file a Help Box request")
        if filed and filed.get("ticket"):
            key = f"help-{server['name']}-{self.w.day}"
            self.w.raised[key] = Raised(key, who, "help_box", filed["ticket"], None, self.w.day)
            self.w.tell(f"  {who} files a Help Box request on {server['name']} → {filed['ticket']}")

    # ── tickets support works ──

    def check_in(self) -> None:
        """Each customer opens 'My tickets': replies when support waits, rates what was resolved, reopens a poor fix."""
        for p in CUSTOMERS:
            mine = [r for r in self.w.raised.values() if r.who == p.username]
            if not mine:
                continue
            listing = self.get(p.username, "/api/requester/tickets", "open my tickets") or {}
            for row in listing.get("open", []) + listing.get("recent", []):
                raised = next((r for r in mine if r.public_id == row["public_id"]), None)
                if raised is None:
                    continue
                detail = self.get(
                    p.username, f"/api/requester/tickets/{row['public_id']}", "read my ticket"
                )
                if not detail:
                    continue
                self.w.pause(0.5)
                label = detail.get("status_label") or row.get("status_label")
                waiting = detail.get("can_reply") and label in WAITING_FOR_YOU
                if waiting and not (p.replies_slowly and self.w.rng.random() < 0.6):
                    base = raised.key.split("@")[0]
                    reply = self.w.say(
                        p.username,
                        f"Answers support's question about: {base}",
                        REPLIES.get(base, DEFAULT_REPLY),
                    )
                    self.post(
                        p.username,
                        f"/api/requester/tickets/{row['public_id']}/replies",
                        {"body": reply},
                        "reply to support",
                    )
                    raised.replied += 1
                    self.w.tell(f"{p.username} replies on {row['public_id']}")
                if detail.get("can_rate") and not raised.rated:
                    self.rate(p.username, raised, row)

    def rate(self, who: str, raised: Raised, row: dict[str, Any]) -> None:
        score = self.w.rng.choices([1, 2, 3, 4, 5], weights=[4, 6, 12, 33, 45])[0]
        temper = (
            "unhappy, the problem came back"
            if score <= 2
            else "satisfied"
            if score >= 4
            else "lukewarm"
        )
        comment = self.w.say(
            who,
            f"A one-line rating comment, {temper}",
            "Thanks." if score >= 4 else "It happened again.",
        )
        self.put(
            who,
            f"/api/requester/tickets/{row['public_id']}/rating",
            {"score": score, "comment": comment},
            "rate a ticket",
        )
        raised.rated = True
        self.w.tell(f"{who} rates {row['public_id']} {score}/5")
        if score <= 2 and row.get("can_reopen_until") and not raised.reopened:
            reason = self.w.say(
                who,
                "Why they reopen: the fix did not hold",
                "The problem is back since this morning.",
            )
            self.post(
                who,
                f"/api/requester/tickets/{row['public_id']}/reopen",
                {"reason": reason},
                "reopen a ticket",
            )
            raised.reopened = True
            self.w.tell(f"{who} reopens {row['public_id']}")

    def read_ticket_in_chat(self, who: str) -> None:
        mine = [r for r in self.w.raised.values() if r.who == who]
        if mine:
            self.get(who, f"/api/chat/tickets/{mine[-1].public_id}", "open a ticket from chat")


def customer_of(company: str) -> list[str]:
    return [p.username for p in CUSTOMERS if p.company == company]


def company_of(who: str) -> str:
    return EVERYONE[who].company
