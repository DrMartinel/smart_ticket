"""The technician's tools, on the console surface (spec F15 §h.1)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field

from ai_engine.agent.tools.chat import nothing
from ai_engine.agent.tools.projection import MASKED_LEVELS, WITHHELD, handle, person, ref, untrusted
from ai_engine.agent.tools.tool import Context, PublicIdIn, Tier, Tool, ToolInput

StaffView = Literal["review", "mine", "open", "resolved", "all"]
CategorySlug = Annotated[
    str,
    Field(
        min_length=1,
        max_length=20,
        pattern=r"^[-a-zA-Z0-9_]+$",
        description="A category slug from list_categories.",
    ),
]
ReassignReason = Literal[
    "wrong_team", "workload", "skill", "leave", "escalation", "requester_request", "other"
]


def masked(text: str | None, pii_level: str | None) -> dict[str, str] | str | None:
    """A ticket's text, withheld unless its masking succeeded."""
    return untrusted(text) if pii_level in MASKED_LEVELS else WITHHELD


def ticket_row(row: Any, context: Context) -> dict[str, Any]:
    """A staff ticket list row, with its ref labelled by its id alone."""
    public_id = row.get("public_id")
    item = {"ref": ref(context, "ticket", public_id, public_id)} if public_id else {}
    return {
        **item,
        "public_id": public_id,
        "subject_masked": masked(row.get("subject_masked"), row.get("pii_level")),
        "status": (row.get("status") or {}).get("name"),
        "category": row.get("category"),
        "assigned_team": row.get("assigned_team"),
        "assignee": handle(row.get("assignee"), context),
        "source": row.get("source"),
        "pii_level": row.get("pii_level"),
        "created_at": row.get("created_at"),
        "sla_due_at": row.get("sla_due_at"),
        "priority": row.get("priority"),
        "version": row.get("version"),
        "review_queue": (row.get("review") or {}).get("queue"),
    }


def ticket_page(body: Any, context: Context) -> dict[str, Any]:
    """A page of staff tickets."""
    return {
        "items": [ticket_row(r, context) for r in body.get("items", [])],
        "total": body.get("total"),
    }


def ticket_detail(body: Any, context: Context) -> dict[str, Any]:
    """One staff ticket with its routing history."""
    return {
        **ticket_row(body, context),
        "body_masked": masked(body.get("body_masked"), body.get("pii_level")),
        "placeholders": [p.get("placeholder") for p in body.get("pii_placeholders", [])],
        "resolved_at": body.get("resolved_at"),
        "reopened_count": body.get("reopened_count"),
        "routing": [
            {
                "branch": r.get("branch"),
                "reason_code": r.get("reason_code"),
                "decided_at": r.get("decided_at"),
            }
            for r in body.get("routing", [])
        ],
    }


def comments(body: Any, context: Context) -> list[dict[str, Any]]:
    """A ticket's comments."""
    rows = []
    for comment in body:
        held = (
            comment.get("hidden_for_review")
            or comment.get("discarded")
            or comment.get("pii_level") not in MASKED_LEVELS
        )
        rows.append(
            {
                "id": comment.get("id"),
                "author_kind": comment.get("author_kind"),
                "mine": person(comment.get("author"), context.actor_username) == "you",
                "visibility": comment.get("visibility"),
                "body_masked": WITHHELD if held else untrusted(comment.get("body_masked")),
                "created_at": comment.get("created_at"),
            }
        )
    return rows


def sla(body: Any, context: Context) -> dict[str, Any]:
    """A ticket's SLA clocks."""
    return {
        "priority": body.get("priority"),
        "policy": body.get("policy"),
        "clocks": [
            {
                name: clock.get(name)
                for name in (
                    "kind",
                    "state",
                    "due_at",
                    "remaining_minutes",
                    "paused",
                    "breached_at",
                )
            }
            for clock in body.get("clocks", [])
        ],
    }


def proposal_line(draft: dict[str, Any] | None) -> str | None:
    """The model's proposal on a review item, as one line of text."""
    if not draft:
        return None
    intent = draft.get("proposed_intent", "unknown")
    if intent == "runbook":
        args = ", ".join(str(v) for v in (draft.get("draft_payload") or {}).values())
        return f"runbook: {draft.get('runbook_id', '?')}({args})"
    return str(intent)


def review_item(item: Any, context: Context) -> dict[str, Any]:
    """A review queue row, with its ref labelled by its ticket's id and its queue."""
    decisions = item.get("routing_decisions") or []
    item_id, ticket, queue = item.get("id"), item.get("ticket_public_id"), item.get("queue")
    label = " · ".join(str(part) for part in (ticket, queue) if part) or str(item_id)
    pick = {"ref": ref(context, "review_item", str(item_id), label)} if item_id else {}
    return {
        **pick,
        "id": item_id,
        "ticket_public_id": item.get("ticket_public_id"),
        "subject_masked": masked(item.get("subject_masked"), item.get("pii_level")),
        "body_masked": masked(item.get("body_masked"), item.get("pii_level")),
        "queue": item.get("queue"),
        "priority": item.get("priority"),
        "state": item.get("state"),
        "claimed_by": person(item.get("claimed_by"), context.actor_id),
        "created_at": item.get("created_at"),
        "proposal": untrusted(proposal_line(item.get("proposed_draft"))),
        "reason_code": decisions[-1].get("reason_code") if decisions else None,
    }


def review_queue(body: Any, context: Context) -> list[dict[str, Any]]:
    """The review queue."""
    return [review_item(item, context) for item in body]


def review_item_detail(body: Any, context: Context) -> dict[str, Any]:
    """One review item with its routing decisions; the comment it holds is withheld."""
    return {
        **review_item(body, context),
        "routing_decisions": [
            {"branch": d.get("branch"), "reason_code": d.get("reason_code")}
            for d in body.get("routing_decisions", [])
        ],
        "comment": WITHHELD if body.get("comment") else None,
    }


def categories(body: Any, context: Context) -> list[dict[str, Any]]:
    """The active categories, with what each one covers."""
    return [
        {
            "slug": c.get("slug"),
            "name": untrusted(c.get("name")),
            "description": untrusted(c.get("description")),
            "is_security": c.get("is_security"),
        }
        for c in body
        if c.get("is_active")
    ]


class ListTicketsIn(ToolInput):
    view: StaffView = "all"
    q: str = Field("", max_length=200)
    page: int = Field(1, ge=1)
    limit: int = Field(20, ge=1, le=50)


class TakeIn(PublicIdIn):
    expected_version: int


class CommentIn(PublicIdIn):
    body: str = Field(min_length=1, max_length=10_000)
    visibility: Literal["public", "internal"]
    move_to_waiting: bool = False
    expected_version: int | None = None


class QueueIn(ToolInput):
    queue: str | None = Field(None, max_length=30)
    state: str = "pending"


class ItemIn(ToolInput):
    item_id: UUID


class DecisionIn(ItemIn):
    action_taken: str = Field(min_length=1, max_length=40)
    kb_verdict: str | None = None
    category_verdict: str | None = None
    corrected_category: CategorySlug | None = None
    corrected_kb_id: UUID | None = None
    override_reason: str | None = Field(None, max_length=2_000)


class CommentDecisionIn(ItemIn):
    choice: Literal["show", "discard"]


class ReassignIn(PublicIdIn):
    to_user: str | None = Field(
        None,
        max_length=150,
        description="A person handle (such as 'person_1' or 'you') returned earlier in this turn.",
    )
    to_team: str | None = Field(None, max_length=50)
    to_category: CategorySlug | None = None
    reason_code: ReassignReason
    note: str = Field("", max_length=1_000)
    expected_version: int


class PriorityIn(PublicIdIn):
    priority: Literal["P1", "P2", "P3", "P4"]
    reason: str = Field("", max_length=500)
    expected_version: int


def drafted(body: Any, context: Context) -> dict[str, Any]:
    """A human_only route's answer: the draft waits for the person."""
    return {}


def ticket_lifecycle(body: Any, context: Context) -> dict[str, Any]:
    """A ticket's workflow status, custom fields, and current field values."""
    public_id = body.get("public_id")
    item = {"ref": ref(context, "ticket", public_id, public_id)} if public_id else {}
    ws = body.get("workflow_status") or {}
    fields = body.get("fields") or []
    field_types = {f.get("id"): f.get("field_type") for f in fields}

    def project_value(fv: Any) -> Any:
        val = fv.get("value")
        if field_types.get(fv.get("field_id")) == "user":
            return person(val, context.actor_username) if val is not None else None
        return untrusted(val) if isinstance(val, str) else val

    return {
        **item,
        "public_id": public_id,
        "status": body.get("status"),
        "workflow_name": untrusted(body.get("workflow_name")),
        "workflow_status": {
            "id": ws.get("id"),
            "name": untrusted(ws.get("name")),
            "kind": ws.get("kind"),
        }
        if ws
        else None,
        "version": body.get("version"),
        "fields": [
            {
                "id": f.get("id"),
                "name": untrusted(f.get("name")),
                "field_type": f.get("field_type"),
                "options": [untrusted(str(opt)) for opt in (f.get("options") or [])],
            }
            for f in fields
        ],
        "field_values": [
            {
                "field_id": fv.get("field_id"),
                "field_name": untrusted(fv.get("field_name")),
                "value": project_value(fv),
            }
            for fv in body.get("field_values") or []
        ],
    }


def move_options(body: Any, context: Context) -> list[dict[str, Any]]:
    """Allowed workflow transitions from a ticket's current status."""
    rows = []
    for opt in body:
        st = opt.get("status") or {}
        rows.append(
            {
                "status_id": st.get("id"),
                "status_name": untrusted(st.get("name")),
                "status_kind": st.get("kind"),
                "transition_name": untrusted(opt.get("transition_name")),
                "direction": opt.get("direction"),
                "rule_count": opt.get("rule_count"),
                "is_usual": opt.get("is_usual"),
                "waits": opt.get("waits"),
                "needs": [
                    {
                        "field_id": n.get("field_id"),
                        "rule": n.get("rule"),
                        "is_met": n.get("is_met"),
                    }
                    for n in opt.get("needs") or []
                ],
            }
        )
    return rows


def kb_catalog(body: Any, context: Context) -> list[dict[str, Any]]:
    """Active KB pages matching a catalog search, capped at 10 without authority metadata."""
    items = body.get("items", []) if isinstance(body, dict) else body
    return [
        {
            "slug": row.get("slug"),
            "title": untrusted(row.get("title")),
            "category": row.get("category"),
            "source_url": row.get("source_url"),
        }
        for row in items[:10]
    ]


def kb_hits(body: Any, context: Context) -> list[dict[str, Any]]:
    """Authorized KB passages ranked for a staff query, their text untrusted."""
    return [
        {
            "slug": hit.get("slug"),
            "title": untrusted(hit.get("title")),
            "source_url": hit.get("source_url"),
            "passage": untrusted(hit.get("passage")),
            "score": hit.get("score"),
        }
        for hit in body
    ]


def solved_before(body: Any, context: Context) -> dict[str, Any]:
    """The resolved tickets nearest a ticket, their resolutions as untrusted text (F20)."""
    items = []
    for row in body.get("items") or []:
        public_id = row.get("public_id")
        resolution = row.get("resolution") or {}
        outcome = row.get("outcome") or {}
        item = {"ref": ref(context, "ticket", public_id, public_id)} if public_id else {}
        items.append(
            {
                **item,
                "public_id": public_id,
                "subject_masked": masked(row.get("subject_masked"), row.get("pii_level")),
                "category": row.get("category"),
                "team": row.get("team"),
                "resolved_at": row.get("resolved_at"),
                "similarity": row.get("similarity"),
                "band": row.get("band"),
                "resolution": {
                    "reply": untrusted(resolution.get("reply")),
                    "note": untrusted(resolution.get("note")),
                    "fields": [
                        {"name": name, "value": untrusted(value)}
                        for name, value in (resolution.get("fields") or {}).items()
                    ],
                    "runbooks": resolution.get("runbooks") or [],
                    "cloud_changes": [untrusted(c) for c in resolution.get("cloud_changes") or []],
                    "incident": resolution.get("incident"),
                },
                "outcome": {
                    "reopened": outcome.get("reopened"),
                    "rating": outcome.get("rating"),
                    "rated_low": outcome.get("rated_low"),
                },
            }
        )
    return {"state": body.get("state"), "items": items}


def ticket_cues(body: Any, context: Context) -> dict[str, Any]:
    """The latest diagnostic cue runs on a ticket."""
    from ai_engine.agent.tools.infra import cloud_name

    runs = []
    for run in (body.get("runs") or [])[:3]:
        runs.append(
            {
                "id": run.get("id"),
                "outcome": run.get("outcome"),
                "started_at": run.get("started_at"),
                "finished_at": run.get("finished_at"),
                "at_report": run.get("at_report"),
                "resources": [
                    {
                        "kind": res.get("kind"),
                        "resource_id": cloud_name(res.get("resource_id")),
                        "name": untrusted(res.get("name")),
                        "cues": [
                            {
                                "template": cue.get("template"),
                                "status": cue.get("status"),
                                "summary": untrusted(cue.get("summary")),
                                "concern": cue.get("concern"),
                                "change": cue.get("change"),
                                "before": cue.get("before"),
                            }
                            for cue in res.get("cues") or []
                        ],
                    }
                    for res in run.get("resources") or []
                ],
                "overview": [
                    {
                        "template": cue.get("template"),
                        "status": cue.get("status"),
                        "summary": untrusted(cue.get("summary")),
                        "concern": cue.get("concern"),
                    }
                    for cue in run.get("overview") or []
                ],
            }
        )
    return {"runs": runs}


def ticket_runbooks(body: Any, context: Context) -> dict[str, Any]:
    """Runnable catalog runbooks and recent executions on a ticket."""
    return {
        "catalog": [
            {
                "code": rb.get("code"),
                "title": untrusted(rb.get("title")),
                "executor": rb.get("executor"),
                "required_fields": rb.get("required_fields"),
                "target_rule": rb.get("target_rule"),
                "risk": rb.get("risk"),
            }
            for rb in body.get("catalog") or []
            if rb.get("is_active") and rb.get("runnable")
        ],
        "executions": [
            {
                "id": ex.get("id"),
                "runbook_id": ex.get("runbook_id"),
                "state": ex.get("state"),
                "executed_at": ex.get("executed_at"),
                "finished_at": ex.get("finished_at"),
            }
            for ex in (body.get("executions") or [])[:10]
        ],
    }


class MoveTicketIn(PublicIdIn):
    status_id: UUID
    expected_version: int
    values: dict[UUID, Any] = Field(default_factory=dict, max_length=20)
    reply: str = Field("", max_length=10_000)


class SetTicketFieldsIn(PublicIdIn):
    values: dict[UUID, Any] = Field(min_length=1, max_length=20)


class SearchKbIn(ToolInput):
    q: str = Field(min_length=2, max_length=80)
    category: CategorySlug | None = None


def sla_breaches(body: Any, context: Context) -> list[dict[str, Any]]:
    """Open SLA clocks that have warned or breached, with assignee as a handle."""
    items = body.get("items", []) if isinstance(body, dict) else body
    rows = []
    for row in items:
        ticket = row.get("ticket")
        item = {"ref": ref(context, "ticket", ticket, ticket)} if ticket else {}
        rows.append(
            {
                **item,
                "ticket": ticket,
                "subject": untrusted(row.get("subject")),
                "team": row.get("team"),
                "assignee": handle(row.get("assignee"), context),
                "priority": row.get("priority"),
                "kind": row.get("kind"),
                "state": row.get("state"),
                "due_at": row.get("due_at"),
                "breached_at": row.get("breached_at"),
            }
        )
    return rows


def teams_list(body: Any, context: Context) -> list[dict[str, Any]]:
    """Teams a ticket can belong to."""
    return [
        {
            "slug": t.get("slug"),
            "name": untrusted(t.get("name")),
        }
        for t in body
    ]


def team_queue(body: Any, context: Context) -> list[dict[str, Any]]:
    """A team's open tickets."""
    items = body.get("items", []) if isinstance(body, dict) else body
    return [ticket_row(r, context) for r in items]


def team_workload(body: Any, context: Context) -> dict[str, Any]:
    """A team's load summary and member workload with turn-stable person handles."""
    load = body.get("load") or {}
    return {
        "load": {
            "slug": load.get("slug"),
            "name": untrusted(load.get("name")),
            "open": load.get("open"),
            "late": load.get("late"),
            "due_soon": load.get("due_soon"),
            "unowned": load.get("unowned"),
            "members": load.get("members"),
            "available": load.get("available"),
            "per_person": load.get("per_person"),
        },
        "members": [
            {
                "user": handle(m.get("user"), context),
                "role": m.get("role"),
                "available": m.get("available"),
                "on_leave": m.get("on_leave"),
                "open": m.get("open"),
                "cap": m.get("cap"),
                "oldest_due": m.get("oldest_due"),
                "next_pick": m.get("next_pick"),
                "flagged": m.get("flagged"),
            }
            for m in body.get("members") or []
        ],
    }


def incidents_list(body: Any, context: Context) -> list[dict[str, Any]]:
    """Active or filtered mass incidents, dropping `detected_by`."""
    rows = []
    for row in body:
        public_id = row.get("public_id")
        item = {"ref": ref(context, "incident", public_id, public_id)} if public_id else {}
        rows.append(
            {
                **item,
                "public_id": public_id,
                "title": untrusted(row.get("title")),
                "status": row.get("status"),
                "stage": row.get("stage"),
                "category": row.get("category"),
                "service": row.get("service"),
                "ticket_count": row.get("ticket_count"),
                "eta": row.get("eta"),
                "eta_unknown": row.get("eta_unknown"),
                "created_at": row.get("created_at"),
            }
        )
    return rows


def incident_detail(body: Any, context: Context) -> dict[str, Any]:
    """One incident with its latest broadcast and linked ticket ids, dropping detector/people."""
    public_id = body.get("public_id")
    item = {"ref": ref(context, "incident", public_id, public_id)} if public_id else {}
    broadcasts = body.get("broadcasts") or []
    latest = broadcasts[-1] if broadcasts else None
    return {
        **item,
        "public_id": public_id,
        "title": untrusted(body.get("title")),
        "status": body.get("status"),
        "stage": body.get("stage"),
        "category": body.get("category"),
        "service": body.get("service"),
        "ticket_count": body.get("ticket_count"),
        "eta": body.get("eta"),
        "eta_unknown": body.get("eta_unknown"),
        "created_at": body.get("created_at"),
        "latest_broadcast": {
            "stage": latest.get("stage"),
            "body_en": untrusted(latest.get("body_en")),
            "body_vi": untrusted(latest.get("body_vi")),
            "eta": latest.get("eta"),
            "eta_unknown": latest.get("eta_unknown"),
        }
        if latest
        else None,
        "linked_tickets": [
            lnk.get("public_id") for lnk in (body.get("links") or [])[:50] if lnk.get("public_id")
        ],
    }


def kb_draft_created(body: Any, context: Context) -> dict[str, Any]:
    """A newly created KB draft, with its ref registered for subsequent submission."""
    draft_id = body.get("id")
    slug = body.get("slug") or ""
    item = (
        {"ref": ref(context, "kb_draft", str(draft_id), slug or str(draft_id))} if draft_id else {}
    )
    return {
        **item,
        "id": draft_id,
        "slug": slug,
        "state": body.get("state"),
    }


class IncidentsIn(ToolInput):
    status: Literal["suspected", "confirmed", "resolved", "dismissed"] | None = None


class IncidentIdIn(ToolInput):
    public_id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*$")


class IncidentLinksIn(IncidentIdIn):
    ticket_ids: list[str] = Field(min_length=1, max_length=20)


class IncidentBroadcastIn(IncidentIdIn):
    stage: Literal["investigating", "identified", "monitoring", "resolved"] = "investigating"
    body_vi: str = Field(min_length=1, max_length=4000)
    body_en: str = Field("", max_length=4000)
    eta: str | None = None
    eta_unknown: bool = False


class KbDraftCreateIn(ToolInput):
    slug: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    category: CategorySlug
    change_note: str = Field("", max_length=500)


class KbDraftIdIn(ToolInput):
    draft_id: UUID


class SlaBreachesIn(ToolInput):
    team: str | None = Field(None, max_length=50)
    state: Literal["warned", "breached"] | None = None


class TeamSlugIn(ToolInput):
    slug: str = Field(
        min_length=1,
        max_length=50,
        pattern=r"^[-a-zA-Z0-9_]+$",
        description="A team slug from list_teams.",
    )


class TeamQueueIn(TeamSlugIn):
    unassigned: bool = False


class SearchKbKnowledgeIn(ToolInput):
    query: str = Field(min_length=2, max_length=500)


class ReportSlaIn(ToolInput):
    month: str | None = Field(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    team: str | None = Field(None, max_length=50, pattern=r"^[-a-zA-Z0-9_]+$")
    priority: Literal["P1", "P2", "P3", "P4"] | None = None
    category: CategorySlug | None = None


class ReportTeamIn(TeamSlugIn):
    start: date | None = Field(None, alias="from")
    end: date | None = Field(None, alias="to")


class ReportCsatIn(ToolInput):
    month: str | None = Field(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    team: str | None = Field(None, max_length=50, pattern=r"^[-a-zA-Z0-9_]+$")


def report_sla(body: Any, context: Context) -> dict[str, Any]:
    """SLA report aggregates, omitting excluded counts and department detail."""
    return {
        "month": body.get("month"),
        "response": body.get("response"),
        "resolution": body.get("resolution"),
        "breaches_warned_in_time": body.get("breaches_warned_in_time"),
        "open_overdue_now": body.get("open_overdue_now"),
        "by_team": body.get("by_team"),
        "by_priority": body.get("by_priority"),
        "by_category": body.get("by_category"),
    }


def report_team(body: Any, context: Context) -> dict[str, Any]:
    """Team operations report aggregates, dropping per-person `members` rows (BR-F16-09)."""
    return {
        "team": body.get("team"),
        "start": body.get("start"),
        "end": body.get("end"),
        "tickets_assigned": body.get("tickets_assigned"),
        "tickets_reassigned_cross_team": body.get("tickets_reassigned_cross_team"),
        "reassignment_rate": body.get("reassignment_rate"),
        "unassigned_now": body.get("unassigned_now"),
        "time_to_assign_median_min": body.get("time_to_assign_median_min"),
        "time_to_assign_p90_min": body.get("time_to_assign_p90_min"),
    }


def report_csat(body: Any, context: Context) -> dict[str, Any]:
    """CSAT report aggregates, keeping only ticket id, score and team on `low_rated` (no comments)."""
    return {
        "month": body.get("month"),
        "csat": body.get("csat"),
        "by_team": body.get("by_team"),
        "low_rated": [
            {
                "ticket_public_id": r.get("ticket_public_id"),
                "score": r.get("score"),
                "team": r.get("team"),
            }
            for r in body.get("low_rated") or []
        ],
    }


TOOLS = (
    Tool(
        name="list_tickets",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/tickets",
        Input=ListTicketsIn,
        description="List tickets in a saved view (review, mine, open, resolved, all), optionally searched with q.",
        project=ticket_page,
        query=("view", "q", "page", "limit"),
    ),
    Tool(
        name="get_ticket_detail",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/tickets/{public_id}/detail",
        Input=PublicIdIn,
        description="Read one ticket: its text, status, team, assignee and routing history.",
        project=ticket_detail,
    ),
    Tool(
        name="list_comments",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/tickets/{public_id}/comments",
        Input=PublicIdIn,
        description="Read a ticket's comments.",
        project=comments,
    ),
    Tool(
        name="get_sla",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/tickets/{public_id}/sla",
        Input=PublicIdIn,
        description="Read a ticket's SLA clocks and due times.",
        project=sla,
    ),
    Tool(
        name="list_categories",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/categories",
        Input=ToolInput,
        description="List the categories a ticket can be in: each one's slug, name and what it covers.",
        project=categories,
    ),
    Tool(
        name="take_ticket",
        surface="console",
        tier=Tier.CONFIRM,
        method="POST",
        path="/api/tickets/{public_id}/take",
        Input=TakeIn,
        description="Prepare taking a ticket for the technician (needs its current version). They confirm it first.",
        project=nothing,
    ),
    Tool(
        name="add_comment",
        surface="console",
        tier=Tier.CONFIRM,
        method="POST",
        path="/api/tickets/{public_id}/comments",
        Input=CommentIn,
        description="Prepare a public or internal comment on a ticket. The technician confirms it first.",
        project=nothing,
    ),
    Tool(
        name="list_review_queue",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/review/queue",
        Input=QueueIn,
        description="List review items, optionally in one queue.",
        project=review_queue,
        query=("queue", "state"),
    ),
    Tool(
        name="get_review_item",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/review/items/{item_id}",
        Input=ItemIn,
        description="Read one review item with its routing decisions.",
        project=review_item_detail,
    ),
    Tool(
        name="claim_review_item",
        surface="console",
        tier=Tier.CONFIRM,
        method="POST",
        path="/api/review/items/{item_id}/claim",
        Input=ItemIn,
        description="Prepare claiming a review item for the technician. They confirm it first.",
        project=nothing,
    ),
    Tool(
        name="draft_review_decision",
        surface="console",
        tier=Tier.HUMAN_ONLY,
        method="POST",
        path="/api/review/items/{item_id}/decide",
        Input=DecisionIn,
        description="Draft a decision on a review item. Only the technician can apply it, on the item's page.",
        project=drafted,
        fixed={"time_spent_sec": 0},
    ),
    Tool(
        name="draft_comment_decision",
        surface="console",
        tier=Tier.HUMAN_ONLY,
        method="POST",
        path="/api/review/items/{item_id}/comment-decision",
        Input=CommentDecisionIn,
        description="Draft whether a held comment is shown or discarded. Only the technician can apply it.",
        project=drafted,
    ),
    Tool(
        name="draft_reassign",
        surface="console",
        tier=Tier.HUMAN_ONLY,
        method="POST",
        path="/api/tickets/{public_id}/reassign",
        Input=ReassignIn,
        description="Draft a reassignment. Only the technician can apply it, on the ticket's page.",
        project=drafted,
        person_args=("to_user",),
    ),
    Tool(
        name="draft_priority",
        surface="console",
        tier=Tier.HUMAN_ONLY,
        method="PATCH",
        path="/api/tickets/{public_id}/priority",
        Input=PriorityIn,
        description="Draft a priority change. Only the technician can apply it, on the ticket's page.",
        project=drafted,
    ),
    Tool(
        name="get_ticket_lifecycle",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/lifecycle/tickets/{public_id}",
        Input=PublicIdIn,
        description="Read a ticket's workflow, current workflow status, custom fields, and field values.",
        project=ticket_lifecycle,
    ),
    Tool(
        name="get_transitions",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/lifecycle/tickets/{public_id}/transitions",
        Input=PublicIdIn,
        description="List allowed workflow transitions from a ticket's current status, including status_id, status_kind, and missing required fields.",
        project=move_options,
    ),
    Tool(
        name="move_ticket",
        surface="console",
        tier=Tier.CONFIRM,
        method="POST",
        path="/api/lifecycle/tickets/{public_id}/move",
        Input=MoveTicketIn,
        description="Prepare moving a ticket to a status_id from get_transitions (needs expected_version). Active moves await confirmation; moves to a completed status or touching completion-required fields become a draft on the ticket page.",
        project=nothing,
    ),
    Tool(
        name="set_ticket_fields",
        surface="console",
        tier=Tier.CONFIRM,
        method="PUT",
        path="/api/lifecycle/tickets/{public_id}/fields",
        Input=SetTicketFieldsIn,
        description="Prepare setting custom field values on a ticket. Routine fields await confirmation; fields required for completion become a draft on the ticket page.",
        project=nothing,
    ),
    Tool(
        name="search_kb",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/kb",
        Input=SearchKbIn,
        description="Search the knowledge base catalog by keyword and optional category.",
        project=kb_catalog,
        query=("q", "category"),
    ),
    Tool(
        name="search_kb_knowledge",
        surface="console",
        tier=Tier.READ,
        method="POST",
        path="/api/kb/search",
        Input=SearchKbKnowledgeIn,
        description="Semantic search across approved knowledge base articles to find troubleshooting steps and resolutions.",
        project=kb_hits,
    ),
    Tool(
        name="get_ticket_cues",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/tickets/{public_id}/cues",
        Input=PublicIdIn,
        description="Read automated diagnostic cue runs and linked cloud resources for a ticket.",
        project=ticket_cues,
    ),
    Tool(
        name="find_similar_tickets",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/tickets/{public_id}/solved-before",
        Input=PublicIdIn,
        description=(
            "Find resolved tickets similar to this one and how each was resolved, closest first. "
            "state says whether the search ran: none_found, no_embedding, search_failed or off "
            "mean you have no similar tickets to report, never that none exist."
        ),
        project=solved_before,
    ),
    Tool(
        name="recheck_ticket_cues",
        surface="console",
        tier=Tier.CONFIRM,
        method="POST",
        path="/api/tickets/{public_id}/cues/recheck",
        Input=PublicIdIn,
        description="Prepare re-running automated diagnostic cues for a ticket. The technician confirms it first.",
        project=nothing,
    ),
    Tool(
        name="list_ticket_runbooks",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/itsm/tickets/{public_id}/runbooks",
        Input=PublicIdIn,
        description="List runnable catalog runbooks and past runbook executions on a ticket.",
        project=ticket_runbooks,
    ),
    Tool(
        name="list_sla_breaches",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/sla/breaches",
        Input=SlaBreachesIn,
        description="List open SLA clocks that have warned or breached, optionally filtered by team or state.",
        project=sla_breaches,
        query=("team", "state"),
    ),
    Tool(
        name="list_teams",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/teams",
        Input=ToolInput,
        description="List teams with their slug and name.",
        project=teams_list,
    ),
    Tool(
        name="team_queue",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/teams/{slug}/queue",
        Input=TeamQueueIn,
        description="List a team's open tickets, optionally only unassigned ones.",
        project=team_queue,
        query=("unassigned",),
    ),
    Tool(
        name="team_workload",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/teams/{slug}/workload",
        Input=TeamSlugIn,
        description="Read a team's load and each member's capacity, open count, availability, and rotation pick.",
        project=team_workload,
    ),
    Tool(
        name="list_incidents",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/incidents",
        Input=IncidentsIn,
        description="List mass incidents, optionally filtered by status.",
        project=incidents_list,
        query=("status",),
    ),
    Tool(
        name="get_incident",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/incidents/{public_id}",
        Input=IncidentIdIn,
        description="Read one incident with its latest broadcast and linked ticket ids.",
        project=incident_detail,
    ),
    Tool(
        name="draft_incident_link",
        surface="console",
        tier=Tier.HUMAN_ONLY,
        method="POST",
        path="/api/incidents/{public_id}/links",
        Input=IncidentLinksIn,
        description="Draft linking tickets to an incident. Only an incident manager can apply it on the incident page.",
        project=drafted,
    ),
    Tool(
        name="draft_broadcast",
        surface="console",
        tier=Tier.HUMAN_ONLY,
        method="POST",
        path="/api/incidents/{public_id}/broadcasts",
        Input=IncidentBroadcastIn,
        description="Draft an incident status broadcast. Only an incident manager can apply it on the incident page.",
        project=drafted,
    ),
    Tool(
        name="draft_kb_article",
        surface="console",
        tier=Tier.SELF,
        method="POST",
        path="/api/kb/drafts",
        Input=KbDraftCreateIn,
        description="Create a new KB article draft owned by the signed-in editor.",
        project=kb_draft_created,
        fixed={"kind": "create"},
    ),
    Tool(
        name="submit_kb_draft",
        surface="console",
        tier=Tier.CONFIRM,
        method="POST",
        path="/api/kb/drafts/{draft_id}/submit",
        Input=KbDraftIdIn,
        description="Prepare submitting a KB draft for second-person review. The editor confirms it first.",
        project=nothing,
    ),
    Tool(
        name="report_sla",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/reports/sla",
        Input=ReportSlaIn,
        description="Read SLA response and resolution compliance aggregates by team, priority, and category.",
        project=report_sla,
        query=("month", "team", "priority", "category"),
    ),
    Tool(
        name="report_team",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/reports/teams/{slug}",
        Input=ReportTeamIn,
        description="Read a team's aggregate assignment and reassignment report.",
        project=report_team,
        query=("from", "to"),
    ),
    Tool(
        name="report_csat",
        surface="console",
        tier=Tier.READ,
        method="GET",
        path="/api/reports/csat",
        Input=ReportCsatIn,
        description="Read CSAT rating aggregates and low-rated ticket IDs without free-text comments.",
        project=report_csat,
        query=("month", "team"),
    ),
)
