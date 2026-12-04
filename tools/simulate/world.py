"""What the simulated company shares during a run: signed-in people, the tickets they raised, and what went wrong."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from .cast import EVERYONE, PASSWORD, Persona
from .client import ApiError, CallLog, Endpoints, Session
from .voice import Voice


@dataclass
class Raised:
    """A request someone made and the ticket it became."""

    key: str
    who: str
    channel: str
    public_id: str
    conversation_id: str | None = None
    day: int = 0
    state: str = ""
    branch: str = ""
    reason: str = ""
    rated: bool = False
    replied: int = 0
    reopened: bool = False


@dataclass
class Finding:
    """Something a persona tried that the system refused or broke on."""

    persona: str
    action: str
    detail: str
    day: int = 0


@dataclass
class World:
    """The run's shared state."""

    ends: Endpoints
    log: CallLog
    rng: random.Random
    think: float
    voice: Voice
    cloud_sim: str = "http://localhost:8090"
    day: int = 0
    label: str = ""
    sessions: dict[tuple[str, str], Session] = field(default_factory=dict)
    raised: dict[str, Raised] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    story: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    memo: dict[str, Any] = field(default_factory=dict)

    def as_(self, username: str, client: str | None = None) -> Session:
        """The persona's session in their frontend, signing them in the first time."""
        persona: Persona = EVERYONE[username]
        key = (username, client or persona.client)
        if key not in self.sessions:
            session = Session(username, PASSWORD, key[1], self.ends, self.log)
            session.sign_in()
            self.sessions[key] = session
            self.tell(f"{username} signs in to the {key[1]} app")
        return self.sessions[key]

    def say(self, who: str, brief: str, fallback: str, **kw: Any) -> str:
        """What `who` writes about `brief`, in their own voice."""
        return self.voice.say(EVERYONE[who], brief, fallback, **kw)

    def tell(self, line: str) -> None:
        stamp = f"D{self.day:02d} {time.strftime('%H:%M:%S')}"
        self.story.append(f"{stamp} {line}")
        print(f"{stamp} {line}", flush=True)

    def count(self, what: str) -> None:
        self.counts[what] = self.counts.get(what, 0) + 1

    def pause(self, scale: float = 1.0) -> None:
        """A person's think time between two actions."""
        if self.think > 0:
            time.sleep(self.rng.uniform(0.3, 1.0) * self.think * scale)

    def attempt(self, persona: str, action: str, fn: Callable[[], Any]) -> Any:
        """Runs one action; a refusal or error becomes a finding instead of stopping the run."""
        try:
            result = fn()
            self.count(action)
            return result
        except ApiError as e:
            self.refused(persona, action, e)
        except Exception as e:  # noqa: BLE001
            self.findings.append(Finding(persona, action, f"{type(e).__name__}: {e}", self.day))
            self.tell(f"  ✗ {persona}: {action} failed ({type(e).__name__}: {str(e)[:160]})")
        return None

    def refused(self, persona: str, action: str, e: ApiError) -> None:
        """Records a refusal as a finding."""
        self.findings.append(Finding(persona, action, f"{e.status} {e.body}", self.day))
        self.tell(f"  ✗ {persona}: {action} refused ({e.status} {str(e.body)[:160]})")

    def wait_until(self, check: Callable[[], bool], timeout: float, every: float = 4.0) -> bool:
        """Polls like someone refreshing the page until `check` holds or `timeout` passes."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if check():
                    return True
            except ApiError as e:
                self.refused("—", "poll", e)
                return False
            time.sleep(every)
        return False

    def cloud(self, method: str, path: str, body: Any = None) -> Any:
        """A call to cloud-sim's own /sim routes, the way an operator stages a scenario."""
        response = httpx.request(method, f"{self.cloud_sim}{path}", json=body, timeout=15.0)
        response.raise_for_status()
        return response.json() if response.content else None

    def sign_everyone_out(self) -> None:
        for (username, _), session in self.sessions.items():
            try:
                session.sign_out()
            except ApiError:
                self.findings.append(Finding(username, "sign out", "refused", self.day))
        self.sessions.clear()


def items(page: Any) -> list[dict[str, Any]]:
    """The rows of a list response, whether a bare list or a page with `items`."""
    if isinstance(page, list):
        return page
    if isinstance(page, dict):
        for key in ("items", "results", "customers", "alerts", "rows"):
            if isinstance(page.get(key), list):
                return list(page[key])
    return []
