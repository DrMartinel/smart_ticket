"""Changes to a workflow's triggers, each audited with a reason and refused when it would leave a
ticket two workflows tie on, and the preview of what they choose (ADR-0058)."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from typing import Any

from django.db import connection, transaction

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.categories.models import Category
from apps.lifecycle.domain.errors import WorkflowTriggerError
from apps.lifecycle.domain.selection import ties
from apps.lifecycle.domain.vocabulary import TriggerRefusal
from apps.lifecycle.models import Workflow, WorkflowTrigger
from apps.lifecycle.services.config import workflow_config
from apps.lifecycle.services.engine import lifecycle
from apps.tickets.domain.router import Branch

_LOCK = "workflow_triggers"


@dataclass(frozen=True)
class Preview:
    """The workflow the triggers would choose for one set of keys, and what chose it."""

    workflow_id: uuid.UUID | None
    workflow_name: str | None
    selected_by: str
    trigger_id: uuid.UUID | None
    # The workflows whose triggers tie on these keys; only inactive ones can.
    tied_workflows: list[str]


class WorkflowTriggers:
    """Adds, edits and deletes a workflow's triggers, and previews what they choose."""

    def create(self, actor: User, workflow: Workflow, data: dict[str, Any]) -> WorkflowTrigger:
        """Adds a trigger to `workflow`."""
        reason = self.reason_of(data.get("reason"))
        with transaction.atomic():
            self.lock()
            self.check_way_out(workflow)
            trigger = WorkflowTrigger(workflow=workflow)
            self.apply(trigger, data)
            trigger.changed_by = actor
            trigger.change_reason = reason
            trigger.save()
            self.check_no_ties()
            self.audit(
                "workflow_trigger_created", actor, reason, trigger, after=self.snapshot(trigger)
            )
        return self.reloaded(trigger)

    def edit(
        self, actor: User, workflow: Workflow, trigger_id: uuid.UUID, data: dict[str, Any]
    ) -> WorkflowTrigger:
        """Applies the given keys and `is_active`; a key sent as null matches any."""
        reason = self.reason_of(data.get("reason"))
        with transaction.atomic():
            self.lock()
            trigger = self.locked(workflow, trigger_id)
            before = self.snapshot(trigger)
            self.apply(trigger, data)
            after = self.snapshot(trigger)
            if after == before:
                return self.reloaded(trigger)
            if trigger.is_active and not before["is_active"]:
                self.check_way_out(workflow)
            trigger.changed_by = actor
            trigger.change_reason = reason
            trigger.save()
            self.check_no_ties()
            self.audit(
                "workflow_trigger_changed", actor, reason, trigger, before=before, after=after
            )
        return self.reloaded(trigger)

    def delete(self, actor: User, workflow: Workflow, trigger_id: uuid.UUID, reason: str) -> None:
        """Deletes a trigger."""
        reason = self.reason_of(reason)
        with transaction.atomic():
            self.lock()
            trigger = self.locked(workflow, trigger_id)
            self.audit(
                "workflow_trigger_deleted", actor, reason, trigger, before=self.snapshot(trigger)
            )
            trigger.delete()
            self.check_no_ties()

    def preview(
        self,
        category: str | None,
        branch: str | None,
        priority: str | None,
        *,
        include_inactive: bool,
    ) -> Preview:
        """The workflow a ticket handed off with these keys would enter now; none for staying in
        its current one."""
        selection = lifecycle.choose_workflow(
            category, branch, priority, include_inactive=include_inactive
        )
        names = dict(Workflow.objects.values_list("id", "name"))
        return Preview(
            workflow_id=selection.workflow_id,
            workflow_name=names[selection.workflow_id] if selection.workflow_id else None,
            selected_by=selection.selected_by,
            trigger_id=selection.trigger.id if selection.trigger else None,
            tied_workflows=sorted(names[w] for w in selection.tied),
        )

    # ── checks ──

    def apply(self, trigger: WorkflowTrigger, data: dict[str, Any]) -> None:
        """Sets the fields `data` carries on `trigger`, checking only the ones it changes."""
        if "category" in data and data["category"] != trigger.category_id:
            trigger.category_id = self.category(data["category"])
        if "branch" in data and data["branch"] != trigger.branch:
            trigger.branch = self.branch(data["branch"])
        if "priority" in data:
            trigger.priority = data["priority"]
        if data.get("is_active") is not None:
            trigger.is_active = data["is_active"]

    def category(self, slug: str | None) -> str | None:
        """`slug` if it names an active category; refuses one that is unknown or inactive."""
        if slug is None:
            return None
        if not Category.objects.active().filter(slug=slug).exists():
            raise WorkflowTriggerError(
                422, TriggerRefusal.UNKNOWN_CATEGORY, f"no active category {slug!r}"
            )
        return slug

    def branch(self, branch: str | None) -> str | None:
        """`branch`; refuses `auto_reply`."""
        if branch == Branch.AUTO_REPLY.value:
            raise WorkflowTriggerError(
                422,
                TriggerRefusal.BRANCH_NEVER_HANDS_OFF,
                "an auto-replied ticket is never handed off",
            )
        return branch

    def check_way_out(self, workflow: Workflow) -> None:
        """Refuses a strict workflow a handed-off ticket could be stuck in."""
        dead_ends = workflow_config.category_dead_ends(workflow)
        if dead_ends:
            raise WorkflowTriggerError(
                422,
                TriggerRefusal.WORKFLOW_HAS_NO_WAY_OUT,
                "a strict workflow needs a transition out of every status a handed-off ticket "
                "can be at",
                {"statuses": dead_ends},
            )

    def check_no_ties(self) -> None:
        """Refuses the change when two workflows' triggers now tie on a ticket."""
        found = ties(list(WorkflowTrigger.objects.all()))
        if found:
            names = dict(Workflow.objects.values_list("id", "name"))
            raise WorkflowTriggerError(
                422,
                TriggerRefusal.TRIGGERS_TIE,
                "two workflows' triggers would both match these tickets with as many keys; add a "
                "more specific trigger or change one of them first",
                {
                    "tickets": [
                        {
                            **{k: v for k, v in asdict(tie).items() if k != "workflow_ids"},
                            "workflows": sorted(names[w] for w in tie.workflow_ids),
                        }
                        for tie in found
                    ]
                },
            )

    def reason_of(self, given: str | None) -> str:
        reason = (given or "").strip()
        if not reason:
            raise WorkflowTriggerError(
                422, TriggerRefusal.REASON_REQUIRED, "say why the workflow's triggers change"
            )
        return reason

    # ── rows ──

    def lock(self) -> None:
        """Serialises the changes the tie check reads."""
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [_LOCK])

    def locked(self, workflow: Workflow, trigger_id: uuid.UUID) -> WorkflowTrigger:
        trigger = (
            WorkflowTrigger.objects.select_for_update()
            .filter(pk=trigger_id, workflow=workflow)
            .first()
        )
        if trigger is None:
            raise WorkflowTriggerError(
                404, TriggerRefusal.TRIGGER_NOT_FOUND, f"no trigger {trigger_id} on this workflow"
            )
        return trigger

    def reloaded(self, trigger: WorkflowTrigger) -> WorkflowTrigger:
        return WorkflowTrigger.objects.shown().get(pk=trigger.pk)

    def snapshot(self, trigger: WorkflowTrigger) -> dict[str, Any]:
        return {
            "workflow": str(trigger.workflow_id),
            "category": trigger.category_id,
            "branch": trigger.branch,
            "priority": trigger.priority,
            "is_active": trigger.is_active,
        }

    def audit(
        self, event: str, actor: User, reason: str, trigger: WorkflowTrigger, **change: Any
    ) -> None:
        AuditLog.objects.record(
            event,
            actor_type="human",
            actor_id=actor.id,
            payload={"trigger": str(trigger.id), "reason": reason, **change},
        )


workflow_triggers = WorkflowTriggers()
