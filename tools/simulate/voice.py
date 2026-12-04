"""What people say: DeepSeek writes each message in the persona's voice, cached on disk, scripted text when it can't."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .cast import Persona

MAX_TOKENS = 1200
ATTEMPTS = 2

SYSTEM = (
    "You write one message a real person types into a cloud provider's support chat or "
    "console. Write only the message itself: no quotes, no greeting line on its own, no "
    "signature, no explanation. Stay in character: their job, company, temperament and "
    "language. Keep it as short as a real person would, usually one to four sentences. "
    "Use the resource names given exactly as written. Never invent other resource names."
)


@dataclass
class Voice:
    """Writes messages; counts how often it had to fall back to the script."""

    api_key: str
    base_url: str
    model: str
    cache_path: Path
    cache: dict[str, str] = field(default_factory=dict)
    written: int = 0
    fell_back: int = 0
    reasons: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.cache_path.exists():
            self.cache = json.loads(self.cache_path.read_text(encoding="utf-8"))

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def say(
        self,
        who: Persona,
        brief: str,
        fallback: str,
        *,
        situation: str = "",
        must_contain: str = "",
        variant: str = "",
    ) -> str:
        """The message `who` writes about `brief`; `fallback` when the model can't, or drops `must_contain`."""
        key = hashlib.sha256(
            json.dumps([who.username, brief, situation, must_contain, variant]).encode()
        ).hexdigest()[:24]
        if key in self.cache:
            return self.cache[key]
        if not self.enabled:
            return self.fallback("no key", fallback)
        text = ""
        for _ in range(ATTEMPTS):
            try:
                text = self.generate(who, brief, situation, must_contain)
            except (httpx.HTTPError, KeyError, ValueError) as e:
                return self.fallback(type(e).__name__, fallback)
            if text:
                break
        if not text or (must_contain and must_contain not in text):
            return self.fallback("payload dropped" if text else "empty", fallback)
        self.cache[key] = text
        self.written += 1
        self.save()
        return text

    def generate(self, who: Persona, brief: str, situation: str, must_contain: str) -> str:
        where = (
            f"a customer at {who.company} (projects: {', '.join(who.projects)})"
            if who.is_customer
            else f"on the cloud provider's support staff ({who.department})"
        )
        language = (
            "Vietnamese, the way people type it in chat" if who.language == "vi" else "English"
        )
        prompt = "\n".join(
            line
            for line in (
                f"Person: {who.first_name} {who.last_name}, {who.job_title}, {where}.",
                f"Temperament: {who.temperament}.",
                f"Language: {language}.",
                f"Situation: {situation}" if situation else "",
                f"What they want to say: {brief}",
                f'The message must contain this text exactly: "{must_contain}"'
                if must_contain
                else "",
            )
            if line
        )
        response = httpx.post(
            f"{self.base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.9,
                "max_tokens": MAX_TOKENS,
            },
            timeout=httpx.Timeout(60.0, connect=5.0),
        )
        response.raise_for_status()
        return str(response.json()["choices"][0]["message"]["content"]).strip().strip('"')

    def fallback(self, reason: str, text: str) -> str:
        self.fell_back += 1
        self.reasons[reason] = self.reasons.get(reason, 0) + 1
        return text

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(self.cache, ensure_ascii=False, indent=1), encoding="utf-8"
        )
