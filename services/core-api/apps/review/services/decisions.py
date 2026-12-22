"""A reviewer's decision on a review item: the label it records and, for approve or reroute, the
team and person the ticket goes to (spec §12.4, F2 UC-F2-01)."""

from __future__ import annotations

from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.agent.services.actions import agent_actions
from apps.categories.models import Category, Tag
from apps.lifecycle.services.engine import lifecycle
from apps.review.models import (
    SECURITY_QUEUES,
    AlreadyDecidedError,
    EvalCandidate,
    ReviewAction,
    ReviewDecision,
    ReviewError,
    ReviewItem,
)
from apps.review.request_schema import DecisionIn
from apps.sla.services.clocks import sla_clocks
from apps.teams.services.assignment import assignment
from apps.teams.domain.vocabulary import AssignmentTrigger

# Decisions that send the ticket to its category's team; the others keep its team.
_HANDOFF = (ReviewAction.APPROVE.value, ReviewAction.REROUTE.value)


# `edit_and_send` stays in ReviewAction for the decisions made before ADR-0060.
_ACTIONS = {*_HANDOFF, ReviewAction.REJECT.value, ReviewAction.ESCALATE.value}


class ReviewDecisions:
    """Records review decisions."""

    @transaction.atomic
    def decide_held(self, item: ReviewItem, reviewer: User, choice: DecisionIn) -> ReviewDecision:
        """Decides a review for its ticket's owner, or for any reviewer while nobody holds it."""
        assignment.check_decider(item, reviewer)
        return self.decide(item, reviewer, choice)

    @transaction.atomic
    def decide(
        self, item: ReviewItem, reviewer: User, choice: DecisionIn, *, handoff: bool = True
    ) -> ReviewDecision:
        """Records the decision and resolves the item. Any action other than a clean approve
        becomes an `EvalCandidate` with the reviewer's correction and stated reason; one that
        changes the category is a `reroute` label (BR-F2-06). A handoff saves the category it
        assigns by on the ticket, unless the ticket has one the reviewer did not correct. Approving
        a blocked ticket's item agrees with the block and hands nothing off (F8); `handoff=False`
        records agreement only, as an incident's confirmation does (F7). A rejected ticket stays
        with its team to be worked by hand, and an escalated one goes to its team's lead."""
        action = choice.action_taken
        if action not in _ACTIONS:
            raise ReviewError(f"unknown action {action!r}")
        locked = ReviewItem.objects.select_for_update().get(pk=item.pk)
        if not locked.is_open:
            raise AlreadyDecidedError()
        if action != ReviewAction.APPROVE.value and not (
            choice.override_reason and choice.override_reason.strip()
        ):
            raise ReviewError("override_reason is required when action_taken != 'approve'")
        if choice.corrected_tags is not None:
            cleaned_tags = [t.strip() for t in choice.corrected_tags if t and t.strip()][:3]
            if cleaned_tags:
                Tag.objects.require_many(cleaned_tags)
                effective_corrected_tags: list[str] | None = cleaned_tags
                effective_corrected_category: str | None = cleaned_tags[0]
            else:
                effective_corrected_tags = None
                effective_corrected_category = None
        elif choice.corrected_category is not None:
            Tag.objects.require(choice.corrected_category)
            effective_corrected_tags = [choice.corrected_category]
            effective_corrected_category = choice.corrected_category
        else:
            effective_corrected_tags = None
            effective_corrected_category = None

        decision = ReviewDecision.objects.create(
            review_item=item,
            reviewer=reviewer,
            kb_verdict=choice.kb_verdict,
            category_verdict=choice.category_verdict,
            corrected_category=effective_corrected_category,
            corrected_tags=effective_corrected_tags,
            corrected_kb_id=choice.corrected_kb_id,
            action_taken=action,
            override_reason=choice.override_reason,
            time_spent_sec=choice.time_spent_sec,
            from_agent_action_id=agent_actions.draft_being_applied(),
        )
        if locked.state == "pending":
            item.claimed_by = reviewer
            item.claimed_at = timezone.now()
            item.save(update_fields=["claimed_by", "claimed_at"])
        item.state = "resolved"
        item.save(update_fields=["state"])
        sla_clocks.responded(item.ticket, reviewer)

        ticket = item.ticket
        before = ticket.primary_tag
        before_tags = ticket.tag_slugs
        rerouted = action in _HANDOFF and (
            (effective_corrected_tags is not None and effective_corrected_tags != before_tags)
            or (effective_corrected_category is not None and effective_corrected_category != before)
        )
        if action != ReviewAction.APPROVE.value or rerouted:
            ai_run = item.ai_run
            EvalCandidate.objects.create(
                ticket=ticket,
                source="reroute" if rerouted else "human_override",
                ai_prediction={"category": before, "tags": before_tags}
                if rerouted
                else ((ai_run.proposed_draft or {}) if ai_run is not None else {}),
                human_truth=self.human_truth(choice, effective_corrected_tags),
            )
        if not handoff or item.queue in SECURITY_QUEUES:
            if handoff and action == ReviewAction.ESCALATE.value:
                assignment.give_to_lead(ticket, reviewer)
            return decision
        if action in _HANDOFF:
            if effective_corrected_tags:
                ticket.set_tags(effective_corrected_tags, source="human")
                category: str | None = effective_corrected_tags[0]
            else:
                category = self.category_for(item, choice)
                if category != before:
                    if category:
                        secondary = [t for t in before_tags if t not in (before, category)]
                        ticket.set_tags([category, *secondary], source="human")
                    else:
                        ticket.set_tags([], source="human")
            lifecycle.enter_handoff_workflow(ticket, category, actor=reviewer)
            assignment.assign_after_handoff(
                ticket, AssignmentTrigger.REVIEW, category=category, actor=reviewer
            )
            return decision
        lifecycle.enter_handoff_workflow(ticket, ticket.primary_tag, actor=reviewer)
        if action == ReviewAction.ESCALATE.value:
            assignment.give_to_lead(ticket, reviewer)
        else:
            assignment.assign_after_handoff(
                ticket, AssignmentTrigger.REVIEW, actor=reviewer, keep_team=True
            )
        return decision

    def category_for(self, item: ReviewItem, choice: DecisionIn) -> str | None:
        """The reviewer's correction, else the router's category, else the category the reviewer
        was shown and confirmed; never a proposal (BR-F2-06)."""
        if choice.corrected_tags:
            cleaned = [t.strip() for t in choice.corrected_tags if t and t.strip()]
            if cleaned:
                return cleaned[0]
        if choice.corrected_category:
            return choice.corrected_category
        if item.ticket.primary_tag:
            return item.ticket.primary_tag
        if choice.category_verdict == "correct" and item.ai_run is not None:
            shown = (item.ai_run.trust_signals or {}).get("classification") or {}
            tags = shown.get("tags") or []
            if tags:
                slug = tags[0].get("slug") if isinstance(tags[0], dict) else None
                if slug is not None:
                    return Category.objects.require(slug).slug
            slug_choice: str | None = shown.get("category_choice")
            return Category.objects.require(slug_choice).slug if slug_choice is not None else None
        return None

    def human_truth(
        self, choice: DecisionIn, corrected_tags: list[str] | None = None
    ) -> dict[str, Any]:
        tags = corrected_tags if corrected_tags is not None else choice.corrected_tags
        return {
            "action_taken": choice.action_taken,
            "kb_verdict": choice.kb_verdict,
            "category_verdict": choice.category_verdict,
            "corrected_category": (tags[0] if tags else choice.corrected_category),
            "corrected_tags": tags,
            "corrected_kb_id": str(choice.corrected_kb_id) if choice.corrected_kb_id else None,
            "override_reason": choice.override_reason,
        }


# --- the review decision service ---

review_decisions = ReviewDecisions()
