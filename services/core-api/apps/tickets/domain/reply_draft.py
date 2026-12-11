"""What a reply draft reads, the lines of it that are kept, and how far a sent reply moved from it
(F22, ADR-0078)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from rapidfuzz.distance import Levenshtein

from apps.tickets.domain.masking import regex_scan
from infrastructure.dtos import ReplyDraftItem, ReplyDraftLine, ReplyDraftResponse

PieceKind = Literal["ticket", "comment", "kb", "cue", "similar"]
SOURCES = ("kb", "cues", "similar")
_PREFIX: dict[PieceKind, str] = {
    "ticket": "T",
    "comment": "C",
    "kb": "K",
    "cue": "Q",
    "similar": "S",
}


@dataclass(frozen=True)
class Piece:
    """One thing a draft may read: the ticket, a visible comment, a KB passage, a cue or a similar
    ticket's resolution, with the id a kept line cites it by."""

    kind: PieceKind
    id: str
    label: str
    text: str
    at: datetime | None = None


@dataclass(frozen=True)
class DraftInput:
    """The items sent to ai-engine and each ref's piece."""

    items: list[ReplyDraftItem]
    pieces: dict[str, Piece]
    truncated: bool

    @classmethod
    def of(
        cls,
        thread: Sequence[Piece],
        ticked: Sequence[Piece],
        *,
        max_items: int,
        head_items: int,
        max_chars: int,
    ) -> DraftInput:
        """The thread oldest first, past `max_items` its first `head_items` and the newest rest,
        then the ticked sources' pieces, each text cut to `max_chars`."""
        ordered = sorted(thread, key=lambda p: (p.kind != "ticket", p.at or datetime.min))
        truncated = len(ordered) > max_items
        chosen = (
            [*ordered[:head_items], *ordered[len(ordered) - (max_items - head_items) :]]
            if truncated
            else ordered
        )
        counts: dict[PieceKind, int] = dict.fromkeys(_PREFIX, 0)
        items: list[ReplyDraftItem] = []
        pieces: dict[str, Piece] = {}
        for piece in [*chosen, *ticked]:
            ref = f"{_PREFIX[piece.kind]}{counts[piece.kind]}"
            counts[piece.kind] += 1
            pieces[ref] = piece
            items.append(
                ReplyDraftItem(
                    ref=ref, kind=piece.kind, label=piece.label, text=piece.text[:max_chars]
                )
            )
        return cls(items=items, pieces=pieces, truncated=truncated)

    def kept(
        self, line: ReplyDraftLine, withheld: set[str], max_chars: int, *, must_cite: bool
    ) -> dict[str, Any] | None:
        """The line as stored when every ref it names was sent and not withheld, it names one when
        `must_cite`, it fits `max_chars` and the regex tier finds nothing in it; else None."""
        text = line.text.strip()
        refs = list(dict.fromkeys(line.refs))
        if not text or len(text) > max_chars or (must_cite and not refs):
            return None
        if any(ref not in self.pieces or ref in withheld for ref in refs):
            return None
        if regex_scan(text):
            return None
        return {
            "text": text,
            "refs": [{"kind": self.pieces[r].kind, "id": self.pieces[r].id} for r in refs],
        }


@dataclass(frozen=True)
class KeptDraft:
    """The statements and questions that passed, with refs as stored, and how many were dropped."""

    statements: list[dict[str, Any]] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    dropped: int = 0

    def is_empty(self) -> bool:
        return not self.statements and not self.questions

    def text(self) -> str:
        """The draft as it fills the box: the statements, a blank line, then one question a line."""
        parts = [" ".join(s["text"] for s in self.statements)] if self.statements else []
        if self.questions:
            parts.append("\n".join(f"- {q['text']}" for q in self.questions))
        return "\n\n".join(parts)


def keep_draft(
    response: ReplyDraftResponse,
    sent: DraftInput,
    *,
    max_statements: int,
    max_questions: int,
    max_chars: int,
) -> KeptDraft:
    """The statements that cite only sent, unwithheld refs and the questions whose refs (if any)
    are, each fitting `max_chars` with nothing the regex tier finds, at most `max_statements` and
    `max_questions`."""
    withheld = set(response.withheld_refs)
    dropped = 0

    def keep(lines: list[ReplyDraftLine], cap: int, must_cite: bool) -> list[dict[str, Any]]:
        nonlocal dropped
        kept: list[dict[str, Any]] = []
        for line in lines:
            stored = sent.kept(line, withheld, max_chars, must_cite=must_cite)
            if stored is None or len(kept) >= cap:
                dropped += 1
                continue
            kept.append(stored)
        return kept

    statements = keep(response.statements, max_statements, True)
    questions = keep(response.questions, max_questions, False)
    return KeptDraft(statements=statements, questions=questions, dropped=dropped)


def edit_distance(offered: str, sent: str) -> float:
    """The character Levenshtein distance between the offered and the sent text over the longer
    length: 0 when sent as offered, 1 when nothing was kept."""
    return float(Levenshtein.normalized_distance(offered.strip(), sent.strip()))
