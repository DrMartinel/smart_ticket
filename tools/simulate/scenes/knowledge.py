"""The knowledge base: gaps, drafts and their review, authority, risk tiers and the entity graph."""

from __future__ import annotations

from ..cast import KB_EDITOR
from ..world import items
from .base import Scene

REVIEWERS = ("huy.pq", "quang.nv")


class Knowledge(Scene):
    """What KB editors and their reviewers do."""

    def write_from_gap(self, topic: str, title: str, slug: str, category: str) -> None:
        """Reads the gap report, drafts a page, gets changes asked, edits and gets it approved."""
        gaps = self.get(KB_EDITOR, "/api/kb/gaps", "read the KB gap report") or {}
        clusters = gaps.get("clusters") or []
        self.w.tell(f"{KB_EDITOR} reads the gap report: {len(clusters)} clusters")
        open_clusters = [c for c in clusters if c.get("state") == "open"]
        for c in open_clusters[3:4]:
            self.post(
                KB_EDITOR,
                f"/api/kb/gaps/{c['id']}/dismiss",
                {"reason": "Covered by an existing page"},
                "dismiss a gap",
            )
        found = self.get(KB_EDITOR, "/api/kb", "search the KB", q=slug) or {}
        exists = any(a.get("slug") == slug for a in items(found))
        body = self.w.say(
            KB_EDITOR,
            f"A short help page (5-8 numbered steps, plain text) for customers about: {topic}",
            f"Steps to handle {topic}:\n\n1. Check the resource on the Cloud page.\n2. Open a ticket if it persists.",
        )
        draft = self.post(
            KB_EDITOR,
            "/api/kb/drafts",
            {
                "kind": "edit" if exists else "create",
                "slug": slug,
                "title": title,
                "body": body,
                "category": category,
                "proposed_risk_tier": "low",
                "change_note": "From this week's tickets.",
                **({"gap_cluster_id": open_clusters[0]["id"]} if open_clusters else {}),
            },
            "draft a KB page",
        )
        if not draft:
            return
        did = draft["id"]
        self.post(KB_EDITOR, f"/api/kb/drafts/{did}/submit", None, "submit a draft")
        self.w.tell(f"{KB_EDITOR} drafts '{title}' and submits it")
        self.post(
            REVIEWERS[0],
            f"/api/kb/drafts/{did}/review",
            {"decision": "request_changes", "comment": "Say how long it usually takes."},
            "review a draft",
        )
        current = self.get(KB_EDITOR, f"/api/kb/drafts/{did}", "read a draft") or {}
        self.get(KB_EDITOR, f"/api/kb/drafts/{did}/diff", "read a draft's diff")
        self.patch(
            KB_EDITOR,
            f"/api/kb/drafts/{did}",
            {
                "body": (current.get("body") or body) + "\n\nThis usually takes a few minutes.",
                "change_note": "Timing added.",
            },
            "edit a draft",
        )
        if exists:
            self.post(KB_EDITOR, f"/api/kb/drafts/{did}/rebase", None, "rebase a draft")
        self.post(KB_EDITOR, f"/api/kb/drafts/{did}/submit", None, "resubmit a draft")
        self.post(
            REVIEWERS[1],
            f"/api/kb/drafts/{did}/review",
            {"decision": "approve", "comment": "Clear."},
            "approve a draft",
        )
        self.w.tell(f"  {REVIEWERS[0]} asks for changes; {REVIEWERS[1]} approves")

    def abandon_a_draft(self) -> None:
        mine = items(
            self.get(KB_EDITOR, "/api/kb/drafts", "list my drafts", state="draft", author=KB_EDITOR)
        )
        if mine:
            self.post(
                KB_EDITOR, f"/api/kb/drafts/{mine[0]['id']}/withdraw", None, "withdraw a draft"
            )

    def authority(self) -> None:
        """A manager works the authority queue and sets a risk tier."""
        queue = self.rows(REVIEWERS[1], "/api/kb/authority-queue", "open the authority queue")
        for entry in queue[:3]:
            article = entry["article"]
            self.post(
                REVIEWERS[1],
                f"/api/kb/{article['slug']}/auto-reply-allowed",
                {"allowed": True, "reason": "Reviewed the new text"},
                "allow a page to answer",
            )
        batch = [e for e in queue[3:] if e["article"].get("risk_tier") != "high"][:3]
        if batch:
            self.post(
                REVIEWERS[1],
                "/api/kb/auto-reply-allowed/bulk",
                {
                    "slugs": [e["article"]["slug"] for e in batch],
                    "allowed": True,
                    "reason": "Reviewed as a batch",
                },
                "allow pages in bulk",
            )
        pages = items(
            self.get(REVIEWERS[1], "/api/kb", "list KB pages", category="security", limit=5)
        )
        if pages:
            self.post(
                REVIEWERS[1],
                f"/api/kb/{pages[0]['slug']}/risk-tier",
                {"risk_tier": "high", "reason": "Security steps need a person"},
                "set a risk tier",
            )
        self.get(REVIEWERS[1], "/api/kb/authority-log", "read the authority log")
        self.get(REVIEWERS[1], "/api/kb/authority-log.csv", "export the authority log")

    def tend_graph(self, slug: str) -> None:
        """An editor reads a page's links, confirms one, hides a wrong one, and asks for a rebuild."""
        graph = self.get(KB_EDITOR, f"/api/kb/{slug}/graph", "read a page's graph") or {}
        out = graph.get("outgoing") or []
        if out:
            self.post(
                KB_EDITOR,
                f"/api/kb/{slug}/graph/edges/{out[0]['target']}/confirm",
                None,
                "confirm a graph link",
            )
        if len(out) > 1:
            target = out[-1]["target"]
            self.post(
                KB_EDITOR,
                f"/api/kb/{slug}/graph/overrides",
                {"reason": "Unrelated service", "target": target, "action": "hide"},
                "hide a graph link",
            )
            self.delete(
                KB_EDITOR,
                f"/api/kb/{slug}/graph/overrides/{target}",
                {"reason": "Was related after all"},
                "undo a graph override",
            )
        self.post(KB_EDITOR, f"/api/kb/{slug}/graph/rebuild", None, "ask for a graph rebuild")
        self.post(KB_EDITOR, f"/api/kb/{slug}/reingest", None, "reingest a page")

    def first_page_slug(self) -> str:
        rows = items(self.get(KB_EDITOR, "/api/kb", "list KB pages", limit=1))
        return rows[0]["slug"] if rows else ""

    def fewshot(self) -> None:
        self.get(KB_EDITOR, "/api/fewshot/category/compute", "read few-shot examples")
