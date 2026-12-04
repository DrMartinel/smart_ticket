"""What every scene shares: the world, and the moves and comments a staff member makes on a ticket."""

from __future__ import annotations

from typing import Any

from ..client import ApiError
from ..world import Finding, World, items

REQUIRED_FIELD_TEXT = "Fixed on our side and confirmed with the customer."


class Scene:
    """A group of things people do, acted out against the world."""

    def __init__(self, world: World) -> None:
        self.w = world

    def get(self, who: str, path: str, action: str = "", **params: Any) -> Any:
        """A read by `who`; None when it was refused."""
        s = self.w.as_(who)
        return self.w.attempt(who, action or f"read {path}", lambda: s.get(path, **params))

    def rows(self, who: str, path: str, action: str = "", **params: Any) -> list[dict[str, Any]]:
        return items(self.get(who, path, action, **params))

    def post(self, who: str, path: str, body: Any = None, action: str = "") -> Any:
        s = self.w.as_(who)
        return self.w.attempt(who, action or f"post {path}", lambda: s.post(path, body))

    def patch(self, who: str, path: str, body: Any, action: str = "") -> Any:
        s = self.w.as_(who)
        return self.w.attempt(who, action or f"patch {path}", lambda: s.patch(path, body))

    def put(self, who: str, path: str, body: Any, action: str = "") -> Any:
        s = self.w.as_(who)
        return self.w.attempt(who, action or f"put {path}", lambda: s.put(path, body))

    def delete(self, who: str, path: str, body: Any = None, action: str = "") -> Any:
        s = self.w.as_(who)
        kw = {"json": body} if body is not None else {}
        return self.w.attempt(who, action or f"delete {path}", lambda: s.delete(path, **kw))

    def version(self, who: str, pid: str) -> int | None:
        detail = self.w.as_(who).get(f"/api/tickets/{pid}/detail") or {}
        return detail.get("version")

    def move(self, who: str, pid: str, to: str, reply: str = "") -> bool:
        """Moves the ticket to the status keyed `to`, filling any required field the move names."""
        s = self.w.as_(who)
        options = (
            self.w.attempt(
                who, "list moves", lambda: s.get(f"/api/lifecycle/tickets/{pid}/transitions")
            )
            or []
        )
        target = next((o for o in options if o["status"]["key"] == to), None)
        if target is None:
            return False
        body: dict[str, Any] = {"status_id": target["status"]["id"]}
        if reply:
            body["reply"] = reply
        unmet = [n for n in target.get("needs") or [] if not n.get("is_met")]
        if unmet:
            body["values"] = {n["field_id"]: REQUIRED_FIELD_TEXT for n in unmet}
        try:
            version = s.get(f"/api/lifecycle/tickets/{pid}")["version"]
            s.post(f"/api/lifecycle/tickets/{pid}/move", {**body, "expected_version": version})
        except ApiError as e:
            self.w.refused(who, f"move to {to}", e)
            return False
        self.w.count(f"move to {to}")
        self.w.tell(f"  {who} moves {pid} to {to}")
        return True

    def comment(
        self, who: str, pid: str, body: str, *, internal: bool = False, wait: bool = False
    ) -> bool:
        s = self.w.as_(who)
        done = self.w.attempt(
            who,
            "comment",
            lambda: s.post(
                f"/api/tickets/{pid}/comments",
                {
                    "body": body,
                    "visibility": "internal" if internal else "public",
                    "move_to_waiting": wait,
                    "expected_version": self.version(who, pid),
                },
            ),
        )
        if done:
            kind = "internal note" if internal else "reply"
            self.w.tell(
                f"  {who} adds a {kind} on {pid}{', waiting on the customer' if wait else ''}"
            )
        return bool(done)

    def note(self, who: str, action: str, detail: str) -> None:
        """Records something worth a reader's eye that was not a refusal."""
        self.w.findings.append(Finding(who, action, detail, self.w.day))

    def key_of(self, pid: str) -> str:
        return next((r.key for r in self.w.raised.values() if r.public_id == pid), "")
