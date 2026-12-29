"""Who owns a ticket: the team for its category and a person by the team's strategy, at handoff, on
take and on reassignment (F2). Never changes a routing decision (BR-F2-02)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.models import Department, User
from apps.accounts.domain.access import Access
from apps.accounts.domain.catalog import Permission
from apps.audit.models import AuditLog
from apps.categories.models import Category, Tag
from apps.core.errors import CodedError
from apps.notifications.services.notifier import Notice, notifier
from apps.notifications.domain.vocabulary import NotificationEvent
from apps.notifications.services.ticket_events import ticket_events
from apps.teams.models import Reassignment
from apps.teams.domain.vocabulary import (
    AssignmentFailure,
    AssignmentTrigger,
    ReassignReason,
    TeamRefusal,
)

if TYPE_CHECKING:
    from apps.review.models import ReviewItem
    from apps.tickets.models import Ticket

logger = logging.getLogger(__name__)


class TeamError(CodedError):
    """A team or assignment request core-api refuses (BR-X-08)."""


@dataclass(frozen=True)
class Pick:
    """Who the strategy chose, if anyone, and from how many eligible members."""

    member: User | None
    candidates: int


@dataclass(frozen=True)
class ReassignTeam:
    """A team a person may give a ticket to, and what giving it there asks for."""

    slug: str
    name: str
    categories: list[str]
    members: list[str]
    code: str = ""
    parent: str | None = None


@dataclass(frozen=True)
class ReassignOptions:
    note_min_chars: int
    teams: list[ReassignTeam]
    # Whether the person may take it over from its owner.
    may_take_over: bool = False


@dataclass(frozen=True)
class ReassignRequest:
    """A person's reassignment: a target person or team, a reason code and a note."""

    to_user: str | None
    to_team: str | None
    to_category: str | None
    reason_code: ReassignReason
    note: str
    expected_version: int
    to_tags: list[str] | None = None


def today(team: Department | None = None) -> date:
    """Today in the zone of the team's calendar, else the default calendar's: the day leave is
    judged by (BR-F2-03, BR-F1-04)."""
    from apps.sla.models import Calendar

    calendar = (
        team.calendar
        if team is not None and team.calendar_id is not None
        else Calendar.objects.filter(is_default=True).first()
    )
    zone = ZoneInfo(calendar.timezone if calendar else "UTC")
    return timezone.now().astimezone(zone).date()


class Assignment:
    """Every change of a ticket's team and assignee, serialized per team (BR-F2-08)."""

    # ── at handoff ──

    def assign_after_handoff(
        self,
        ticket: Ticket,
        trigger: AssignmentTrigger,
        *,
        category: str | None = None,
        actor: User | None = None,
        keep_team: bool = False,
    ) -> None:
        """Gives a handed-off ticket a team (its own when asked to keep it) and, when someone is
        eligible, a person; a failure is audited, leaves the ticket's status and decision as they
        are (BR-X-07) and still gives it a team."""
        try:
            with transaction.atomic():
                self.hand_to_team(ticket, trigger, category or ticket.category, actor, keep_team)
        except Exception as e:  # noqa: BLE001 — assignment never undoes the decision it follows
            logger.exception("assignment of %s failed", ticket.public_id)
            ticket.refresh_from_db(fields=["team", "assigned_team", "assigned_to", "version"])
            self.record_failure(ticket, AssignmentFailure.ERROR, {"error": type(e).__name__})
            self.give_team(ticket, trigger, actor=actor)
        else:
            ticket_events.handed_off(ticket.pk, trigger.value)

    def give_team(
        self,
        ticket: Ticket,
        trigger: AssignmentTrigger,
        *,
        team: Department | None = None,
        actor: User | None = None,
    ) -> None:
        """Gives a ticket a team and picks nobody in it: `team`, else the one its state names when it has
        none. A failure is audited and changes nothing else."""
        if team is None and ticket.team_id is not None:
            return
        try:
            with transaction.atomic():
                team = team or self.team_for(ticket)
                if team is not None:
                    self.set_team(ticket, team, trigger, actor)
        except Exception as e:  # noqa: BLE001 — a team never undoes the decision it follows
            logger.exception("giving %s a team failed", ticket.public_id)
            ticket.refresh_from_db(fields=["team", "assigned_team", "assigned_to", "version"])
            self.record_failure(ticket, AssignmentFailure.ERROR, {"error": type(e).__name__})
            return
        if team is None:
            failure = (
                AssignmentFailure.NO_SECURITY_TEAM
                if ticket.is_held_by_security()
                else AssignmentFailure.NO_FALLBACK_TEAM
            )
            self.record_failure(ticket, failure, {})

    def team_for(self, ticket: Ticket) -> Department | None:
        """Security's team for a ticket security holds; else the team owning its primary tag,
        else the fallback team (BR-F2-06)."""
        if ticket.is_held_by_security():
            return Department.objects.of_security()
        primary = ticket.primary_tag
        owner = Department.objects.owning(primary) if primary else None
        return owner or Department.objects.fallback()

    def set_team(
        self, ticket: Ticket, team: Department, trigger: AssignmentTrigger, actor: User | None
    ) -> None:
        previous = ticket.team
        ticket.team = team
        ticket.assigned_team = team.slug
        if trigger is AssignmentTrigger.RELEASE:
            ticket.assigned_to = None
            ticket.accepted_at = None
        ticket.version = F("version") + 1
        ticket.save(
            update_fields=["team", "assigned_team", "assigned_to", "accepted_at", "version"]
        )
        ticket.refresh_from_db(fields=["version"])
        AuditLog.objects.record(
            "ticket_team_set",
            actor_type="human" if actor else "system",
            actor_id=actor.id if actor else None,
            ticket_id=ticket.id,
            payload={
                "ticket_public_id": ticket.public_id,
                "team": team.slug,
                "previous": previous.slug if previous else None,
                "trigger": trigger.value,
            },
        )

    def give_missing_teams(self, *, dry_run: bool) -> list[tuple[str, str | None]]:
        """Gives every open, triaged ticket without a team one, and returns each ticket's id and
        team; changes nothing on a dry run."""
        from apps.tickets.models import Ticket as TicketModel

        given: list[tuple[str, str | None]] = []
        for ticket in TicketModel.objects.without_a_team():
            team = self.team_for(ticket)
            if team is not None and not dry_run:
                with transaction.atomic():
                    locked = TicketModel.objects.select_for_update().get(pk=ticket.pk)
                    if locked.team_id is None:
                        self.set_team(locked, team, AssignmentTrigger.REPAIR, None)
            given.append((ticket.public_id, team.slug if team else None))
        return given

    def give_to_lead(self, ticket: Ticket, actor: User) -> None:
        """Gives an escalated ticket to its team's lead, when on duty; else nobody holds it and
        the lead or the managers are told."""
        self.give_team(ticket, AssignmentTrigger.ESCALATION, actor=actor)
        team = ticket.team
        if team is None:
            return
        try:
            with transaction.atomic():
                self.lock(team)
                lead = next((m for m in team.on_duty(today(team)) if m.pk == team.head_id), None)
                self.place(
                    ticket,
                    team,
                    lead,
                    actor=actor,
                    event="ticket_assigned",
                    payload={"trigger": AssignmentTrigger.ESCALATION.value},
                )
        except Exception as e:  # noqa: BLE001 — assignment never undoes the decision it follows
            logger.exception("giving %s to its lead failed", ticket.public_id)
            ticket.refresh_from_db(fields=["team", "assigned_team", "assigned_to", "version"])
            self.record_failure(ticket, AssignmentFailure.ERROR, {"error": type(e).__name__})
        else:
            ticket_events.handed_off(ticket.pk, AssignmentTrigger.ESCALATION.value)

    def hand_to_team(
        self,
        ticket: Ticket,
        trigger: AssignmentTrigger,
        category: str | None,
        actor: User | None,
        keep_team: bool,
    ) -> None:
        team = Department.objects.owning(category) if category else None
        if keep_team and ticket.team is not None and ticket.team.archived_at is None:
            team = ticket.team
        failure = None
        if team is None:
            failure = (
                AssignmentFailure.NO_TEAM_FOR_CATEGORY
                if category
                else AssignmentFailure.NO_CATEGORY
            )
            team = Department.objects.fallback()
        if team is None:
            self.record_failure(
                ticket, AssignmentFailure.NO_FALLBACK_TEAM, {"category": category, "fallback": None}
            )
            return
        self.lock(team)
        member = self.inherited(ticket, team, trigger)
        if member is not None:
            pick = Pick(member, 1)
            strategy = {
                AssignmentTrigger.REOPEN: "previous_assignee",
                AssignmentTrigger.REVIEW: "kept_owner",
            }.get(trigger, "duplicate_of")
        else:
            pick = self.pick(team)
            strategy = team.strategy
        self.place(
            ticket,
            team,
            pick.member,
            actor=actor,
            event="ticket_assigned",
            payload={"strategy": strategy, "trigger": trigger.value, "candidates": pick.candidates},
        )
        if failure is not None:
            self.record_failure(ticket, failure, {"category": category, "fallback": team.slug})

    def record_failure(
        self, ticket: Ticket, failure: AssignmentFailure, detail: dict[str, Any]
    ) -> None:
        """Audits `assignment_failed` and tells the fallback team's lead (UC-F2-01 2x)."""
        AuditLog.objects.record(
            "assignment_failed",
            actor_type="system",
            ticket_id=ticket.id,
            payload={"ticket_public_id": ticket.public_id, "reason": failure.value, **detail},
        )
        fallback = Department.objects.fallback()
        notifier.emit(
            NotificationEvent.ASSIGNMENT_FAILED,
            ticket,
            Notice(
                reason=failure.value,
                detail=f"category {detail.get('category') or 'none'}",
                team=fallback.slug if fallback else None,
                data={"reason": failure.value, **detail},
            ),
        )

    def inherited(
        self, ticket: Ticket, team: Department, trigger: AssignmentTrigger
    ) -> User | None:
        """A reviewed ticket's owner when they belong to `team` (ADR-0065); else a reopened ticket's
        last assignee or a duplicate's original one, when eligible in `team` now (UC-F3-04 step 4,
        UC-F2-01 3a)."""
        if trigger is AssignmentTrigger.REVIEW and ticket.assigned_to_id is not None:
            if team.has_member(ticket.assigned_to):
                return ticket.assigned_to
        if trigger is AssignmentTrigger.REOPEN:
            holder_id = ticket.assigned_to_id
        else:
            original = ticket.duplicate_of
            holder_id = original.assigned_to_id if original is not None else None
        if holder_id is None:
            return None
        return team.eligible(today(team)).filter(pk=holder_id).first()

    def pick(self, team: Department) -> Pick:
        """The member the team's strategy chooses now, under the team's lock (BR-F2-03)."""
        eligible = list(team.eligible(today(team)))
        return Pick(eligible[0] if eligible else None, len(eligible))

    def lock(self, team: Department) -> None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"assign:{team.id}"])

    def place(
        self,
        ticket: Ticket,
        team: Department,
        member: User | None,
        *,
        actor: User | None,
        event: str,
        payload: dict[str, Any],
        notice: Notice | None = None,
    ) -> None:
        """Writes the team and assignee, audits `event`, and tells the people concerned."""
        previous = ticket.assigned_to
        ticket.team = team
        ticket.assigned_team = team.slug
        ticket.assigned_to = member
        ticket.accepted_at = self.accepted_when(member, actor)
        ticket.version = F("version") + 1
        ticket.save(
            update_fields=["team", "assigned_team", "assigned_to", "accepted_at", "version"]
        )
        ticket.refresh_from_db(fields=["version"])
        self.reviews_follow_owner(ticket)
        if member is not None:
            User.objects.filter(pk=member.pk).update(last_assigned_at=timezone.now())
        AuditLog.objects.record(
            event,
            actor_type="human" if actor else "system",
            actor_id=actor.id if actor else None,
            ticket_id=ticket.id,
            payload={
                "ticket_public_id": ticket.public_id,
                "team": team.slug,
                "assignee": member.username if member else None,
                "previous": previous.username if previous else None,
                **payload,
            },
        )
        by = actor.username if actor else "system"
        if member is not None:
            notifier.assignment_changed(ticket, previous, by, notice)
        else:
            notifier.left_in_queue(ticket, previous, by)

    def move_to_team(self, ticket: Ticket, team: Department, *, pick_member: bool) -> None:
        """A workflow action's team change: the team, and a person by its strategy when asked;
        otherwise the assignee stays (FR-F2-014)."""
        self.lock(team)
        if pick_member:
            pick = self.pick(team)
            self.place(
                ticket,
                team,
                pick.member,
                actor=None,
                event="ticket_assigned",
                payload={
                    "strategy": team.strategy,
                    "trigger": AssignmentTrigger.ACTION.value,
                    "candidates": pick.candidates,
                },
            )
            return
        ticket.team = team
        ticket.assigned_team = team.slug
        ticket.save(update_fields=["team", "assigned_team"])
        AuditLog.objects.record(
            "ticket_assigned",
            actor_type="system",
            ticket_id=ticket.id,
            payload={
                "ticket_public_id": ticket.public_id,
                "team": team.slug,
                "trigger": AssignmentTrigger.ACTION.value,
            },
        )

    # ── people ──

    def take(self, public_id: str, actor: User, expected_version: int) -> Ticket:
        """Gives an unowned ticket to the actor, with its open review (UC-F2-02, ADR-0065)."""
        from apps.tickets.models import Ticket

        with transaction.atomic():
            ticket = self.locked(Ticket, public_id)
            self.check_taker(ticket, actor)
            if ticket.version != expected_version:
                raise TeamError(
                    409, TeamRefusal.ALREADY_ASSIGNED, "someone took this ticket a moment ago"
                )
            self.take_locked(ticket, actor)
        return ticket

    def take_review(self, item: ReviewItem, actor: User) -> None:
        """Takes the ticket of an open review, which claims the review (ADR-0065)."""
        from apps.tickets.models import Ticket

        with transaction.atomic():
            ticket = self.locked(Ticket, item.ticket.public_id)
            item.refresh_from_db()
            if not item.may_be_decided_by(actor):
                raise TeamError(403, TeamRefusal.NOT_ALLOWED, "you may not decide this review")
            if item.state != "pending":
                raise TeamError(
                    409, TeamRefusal.ALREADY_ASSIGNED, "someone took this review a moment ago"
                )
            self.take_locked(ticket, actor)
        item.refresh_from_db()

    def take_locked(self, ticket: Ticket, actor: User) -> None:
        if self.is_owned(ticket):
            raise TeamError(
                409, TeamRefusal.ALREADY_ASSIGNED, "someone took this ticket a moment ago"
            )
        team = ticket.team
        if team is None or not team.has_member(actor):
            self.place_person(ticket, actor)
            return
        self.lock(team)
        self.place(
            ticket,
            team,
            actor,
            actor=actor,
            event="ticket_assigned",
            payload={"trigger": AssignmentTrigger.TAKE.value},
        )

    def check_taker(self, ticket: Ticket, actor: User) -> None:
        """A member or supervisor of the ticket's team, or whoever may decide its open review; a
        ticket security holds is taken by security only (ADR-0065)."""
        access = Access.of(actor)
        if ticket.is_held_by_security() and not access.holds(Permission.SECURITY_QUEUE_WORK):
            raise TeamError(403, TeamRefusal.NOT_ALLOWED, "security works this ticket")
        review = ticket.open_review()
        if review is not None and review.may_be_decided_by(actor):
            return
        team = ticket.team
        if team is None or not (
            access.covers_team(Permission.TEAMS_SUPERVISE, team.id) or team.has_member(actor)
        ):
            raise TeamError(403, TeamRefusal.NOT_A_MEMBER, "you're not in this ticket's team")
        if not ticket.is_held_by_security():
            self.check_category_scope(actor, ticket)

    def release(
        self, actor: User | None, user: User, *, reason: str, team: Department | None = None
    ) -> list[str]:
        """Puts `user`'s open tickets, or only those of `team`, back in their team's queue."""
        from apps.lifecycle.domain.vocabulary import StatusKind
        from apps.tickets.models import Ticket

        held = (
            Ticket.objects.select_for_update(of=("self",))
            .filter(assigned_to=user, resolved_at__isnull=True)
            .exclude(workflow_status__kind=StatusKind.COMPLETED.value)
            .select_related("team")
        )
        if team is not None:
            held = held.filter(team=team)
        released = []
        for ticket in held:
            queue = ticket.team or Department.objects.fallback()
            if queue is None:
                continue
            self.place(
                ticket,
                queue,
                None,
                actor=actor,
                event="ticket_unassigned",
                payload={"reason": reason},
            )
            released.append(ticket.public_id)
        return released

    def may_take(self, ticket: Ticket, actor: User) -> bool:
        """Whether `actor` may take the ticket now."""
        if (
            ticket.resolved_at is not None
            or not Access.of(actor).covers_ticket(Permission.TICKETS_TAKE, ticket)
            or self.is_owned(ticket)
        ):
            return False
        try:
            self.check_taker(ticket, actor)
        except TeamError:
            return False
        return True

    @staticmethod
    def accepted_when(member: User | None, actor: User | None) -> datetime | None:
        """Now when the person given the ticket is the one giving it, else None."""
        if member is not None and actor is not None and member.pk == actor.pk:
            return timezone.now()
        return None

    def accept(self, public_id: str, actor: User, expected_version: int) -> Ticket:
        """Marks the actor's own ticket as accepted: they are now working it."""
        from apps.tickets.models import Ticket

        with transaction.atomic():
            ticket = self.locked(Ticket, public_id)
            if ticket.assigned_to_id != actor.id:
                raise TeamError(403, TeamRefusal.NOT_ALLOWED, "only its owner accepts a ticket")
            if ticket.accepted_at is not None:
                return ticket
            if ticket.version != expected_version:
                raise TeamError(
                    409, TeamRefusal.VERSION_CONFLICT, "the ticket changed; reload and try again"
                )
            ticket.accepted_at = timezone.now()
            ticket.version = F("version") + 1
            ticket.save(update_fields=["accepted_at", "version"])
            ticket.refresh_from_db(fields=["version"])
            AuditLog.objects.record(
                "ticket_accepted",
                actor_type="human",
                actor_id=actor.id,
                ticket_id=ticket.id,
                payload={"ticket_public_id": ticket.public_id, "team": ticket.assigned_team},
            )
        return ticket

    def put_back(self, public_id: str, actor: User, expected_version: int) -> Ticket:
        """Ends the actor's ownership: nobody holds the ticket and its review is open to others
        (ADR-0065)."""
        from apps.tickets.models import Ticket

        with transaction.atomic():
            ticket = self.locked(Ticket, public_id)
            if ticket.assigned_to_id != actor.id:
                raise TeamError(403, TeamRefusal.NOT_ALLOWED, "only its owner puts a ticket back")
            if ticket.version != expected_version:
                raise TeamError(
                    409, TeamRefusal.VERSION_CONFLICT, "the ticket changed; reload and try again"
                )
            ticket.assigned_to = None
            ticket.accepted_at = None
            ticket.version = F("version") + 1
            ticket.save(update_fields=["assigned_to", "accepted_at", "version"])
            ticket.refresh_from_db(fields=["version"])
            self.reviews_follow_owner(ticket)
            AuditLog.objects.record(
                "ticket_put_back",
                actor_type="human",
                actor_id=actor.id,
                ticket_id=ticket.id,
                payload={"ticket_public_id": ticket.public_id, "team": ticket.assigned_team},
            )
            notifier.left_in_queue(ticket, actor, actor.username)
        return ticket

    def reviews_follow_owner(self, ticket: Ticket) -> None:
        """Makes the ticket's open reviews its owner's, or open to anyone when the owner may not
        decide them or there is none; a held comment's is not the owner's."""
        from apps.review.models import ReviewItem

        owner = ticket.assigned_to
        for item in ReviewItem.objects.filter(
            ticket=ticket, comment__isnull=True, state__in=ReviewItem.OPEN_STATES
        ):
            if owner is not None and item.may_be_decided_by(owner):
                item.state, item.claimed_by, item.claimed_at = "claimed", owner, timezone.now()
            else:
                item.state, item.claimed_by, item.claimed_at = "pending", None, None
            item.save(update_fields=["state", "claimed_by", "claimed_at"])

    def review_holder(self, ticket: Ticket, item: ReviewItem) -> User | None:
        """The owner who decides the review, when they can be reached and may decide it."""
        owner = ticket.assigned_to
        if owner is None or not self.is_owned(ticket) or not item.may_be_decided_by(owner):
            return None
        return owner

    def check_decider(self, item: ReviewItem, actor: User) -> None:
        """Refuses anyone but the review's holder while it has one (ADR-0065)."""
        from apps.tickets.models import Ticket

        ticket = (
            Ticket.objects.select_for_update(of=("self",))
            .select_related("team", "assigned_to")
            .get(pk=item.ticket_id)
        )
        holder = self.review_holder(ticket, item)
        if holder is not None and holder.id != actor.id:
            raise TeamError(409, TeamRefusal.OWNED_BY_ANOTHER, f"{holder.username} has this ticket")

    def place_person(
        self,
        ticket: Ticket,
        actor: User,
        *,
        event: str = "ticket_assigned",
        payload: dict[str, Any] | None = None,
        notice: Notice | None = None,
    ) -> None:
        """Someone outside the team takes the ticket, so its turn order stays."""
        previous = ticket.assigned_to
        ticket.assigned_to = actor
        ticket.accepted_at = timezone.now()
        ticket.version = F("version") + 1
        ticket.save(update_fields=["assigned_to", "accepted_at", "version"])
        ticket.refresh_from_db(fields=["version"])
        self.reviews_follow_owner(ticket)
        AuditLog.objects.record(
            event,
            actor_type="human",
            actor_id=actor.id,
            ticket_id=ticket.id,
            payload={
                "ticket_public_id": ticket.public_id,
                "team": ticket.assigned_team,
                "assignee": actor.username,
                "previous": previous.username if previous else None,
                **(payload or {"trigger": AssignmentTrigger.TAKE.value}),
            },
        )
        notifier.assignment_changed(ticket, previous, actor.username, notice)

    def is_owned(self, ticket: Ticket) -> bool:
        """Whether the ticket has an assignee who can work it now; else anyone in the team may take it."""
        if ticket.assigned_to_id is None:
            return False
        team = ticket.team
        if team is None or not team.has_member(ticket.assigned_to):
            return ticket.assigned_to is not None and ticket.assigned_to.is_active
        return team.on_duty(today(team)).filter(pk=ticket.assigned_to_id).exists()

    def reassign(self, public_id: str, actor: User, request: ReassignRequest) -> Ticket:
        """Moves a ticket to another person or team with a reason, audited (UC-F2-03)."""
        from apps.lifecycle.services.engine import lifecycle
        from apps.review.models import EvalCandidate
        from apps.tickets.models import Ticket
        from apps.tickets.domain.masking import mask_regex_tier

        note = request.note.strip()
        if len(note) < settings.THRESHOLDS.assignment.reassign_note_min_chars:
            raise TeamError(
                422,
                TeamRefusal.REASON_REQUIRED,
                "a reassignment needs a reason code and a note of at least "
                f"{settings.THRESHOLDS.assignment.reassign_note_min_chars} characters",
            )
        with transaction.atomic():
            ticket = self.locked(Ticket, public_id)
            if ticket.version != request.expected_version:
                raise TeamError(
                    409, TeamRefusal.VERSION_CONFLICT, "the ticket changed; reload and try again"
                )
            current = ticket.team
            target = self.team(request.to_team) if request.to_team else current
            if target is None:
                raise TeamError(404, TeamRefusal.TEAM_NOT_FOUND, "the ticket has no team yet")
            takes_over = (
                request.to_user == actor.username
                and target == current
                and self.may_take_over(ticket, actor)
            )
            if not takes_over:
                self.check_reassigner(actor, ticket, current, target)
            requested_tags = (
                [t.strip() for t in request.to_tags if t and t.strip()][:3]
                if request.to_tags is not None
                else None
            )
            if requested_tags:
                Tag.objects.require_many(requested_tags)
                asked_primary: str | None = requested_tags[0]
            else:
                asked_primary = request.to_category
            category = self.category_for(ticket, current, target, asked_primary)
            self.lock(target)
            if request.to_user:
                member = target.members().filter(username=request.to_user).first()
                if member is None and not takes_over:
                    raise TeamError(
                        422,
                        TeamRefusal.USER_NOT_IN_TEAM,
                        f"{request.to_user} is not an active member of {target.slug}",
                    )
            else:
                member = self.pick(target).member
            masked, _ = mask_regex_tier(note)
            before_category = ticket.primary_tag
            before_tags = ticket.tag_slugs
            if requested_tags:
                new_tags = (
                    [category, *[t for t in requested_tags if t != category]][:3]
                    if category
                    else requested_tags
                )
            elif category != before_category:
                new_tags = (
                    [category, *[t for t in before_tags if t not in (before_category, category)]][
                        :3
                    ]
                    if category
                    else []
                )
            else:
                new_tags = list(before_tags)
            Reassignment.objects.create(
                ticket=ticket,
                from_user=ticket.assigned_to,
                to_user=actor if takes_over else member,
                from_team=current,
                to_team=target,
                from_category=before_category,
                to_category=category,
                from_tags=before_tags,
                to_tags=new_tags,
                reason_code=request.reason_code.value,
                note_masked=masked,
                actor=actor,
            )
            tags_changed = new_tags != before_tags or category != before_category
            if tags_changed:
                ticket.set_tags(new_tags, source="human")
                EvalCandidate.objects.create(
                    ticket=ticket,
                    source="reroute",
                    ai_prediction={"category": before_category, "tags": before_tags},
                    human_truth={
                        "category": category,
                        "tags": new_tags,
                        "reason_code": request.reason_code.value,
                    },
                )
            payload = {
                "from_team": current.slug if current else None,
                "from_category": before_category,
                "to_category": category,
                "from_tags": before_tags,
                "to_tags": new_tags,
                "reason_code": request.reason_code.value,
                "note_masked": masked,
            }
            notice = Notice(reason=request.reason_code.value, detail=masked)
            event = "ticket_reassigned"
            if takes_over and member is None:
                self.place_person(ticket, actor, event=event, payload=payload, notice=notice)
            else:
                self.place(
                    ticket,
                    target,
                    member,
                    actor=actor,
                    event=event,
                    payload=payload,
                    notice=notice,
                )
            if category != before_category:
                lifecycle.enter_handoff_workflow(ticket, category, actor=actor)
        return ticket

    def may_take_over(self, ticket: Ticket, actor: User) -> bool:
        """Whether `actor` may take an owned ticket in review from its owner, with a reason
        (ADR-0065)."""
        review = ticket.open_review()
        return (
            review is not None
            and ticket.assigned_to_id not in (None, actor.id)
            and review.may_be_decided_by(actor)
        )

    def reassign_options(self, ticket: Ticket, actor: User) -> ReassignOptions:
        """The teams `actor` may give `ticket` to; none once it is completed."""
        note_min = settings.THRESHOLDS.assignment.reassign_note_min_chars
        status = ticket.workflow_status
        if ticket.resolved_at is not None or (status is not None and status.is_completed):
            return ReassignOptions(note_min, [])
        teams = []
        for team in Department.objects.live().select_related("parent").order_by("name"):
            try:
                self.check_reassigner(actor, ticket, ticket.team, team)
            except TeamError:
                continue
            choices = self.category_choices(ticket, ticket.team, team)
            if choices == []:
                continue
            members = team.members().order_by("username")
            teams.append(
                ReassignTeam(
                    slug=team.slug,
                    name=team.name,
                    categories=choices or [],
                    members=list(members.values_list("username", flat=True)),
                    code=team.code,
                    parent=team.parent.code if team.parent else None,
                )
            )
        return ReassignOptions(note_min, teams, self.may_take_over(ticket, actor))

    def check_reassigner(
        self, actor: User, ticket: Ticket, current: Department | None, target: Department
    ) -> None:
        """BR-F2-04, ADR-0066: the assignee or the lead to any team, a supervisor of both teams
        anywhere; a ticket security holds leaves its team only by its lead or a supervisor."""
        access = Access.of(actor)
        if access.covers_team(Permission.TEAMS_SUPERVISE, target.id) and (
            current is None or access.covers_team(Permission.TEAMS_SUPERVISE, current.id)
        ):
            return
        self.check_category_scope(actor, ticket)
        is_lead = current is not None and current.is_lead(actor)
        if not is_lead and ticket.assigned_to_id != actor.id:
            raise TeamError(
                403, TeamRefusal.LEAD_REQUIRED, "only the assignee, the team lead or a manager"
            )
        if target != current and not is_lead and ticket.is_held_by_security():
            raise TeamError(
                403, TeamRefusal.NOT_ALLOWED, "security releases a ticket it holds first"
            )

    def check_category_scope(self, actor: User, ticket: Ticket) -> None:
        """Security staff act only on security tickets (BR-F2-04)."""
        if not Access.of(actor).holds(
            Permission.TICKETS_ALL_CATEGORIES
        ) and not Tag.objects.any_security(ticket.tag_slugs):
            raise TeamError(403, TeamRefusal.NOT_ALLOWED, "security works security tickets only")

    def category_for(
        self, ticket: Ticket, current: Department | None, target: Department, asked: str | None
    ) -> str | None:
        """The category after a move: kept when the target owns it, else the active one it owns or
        names."""
        if target == current:
            return ticket.category
        choices = self.category_choices(ticket, current, target)
        if choices is None and asked in (None, ticket.category):
            return ticket.category
        if asked is not None and target.categories.filter(category=asked).exists():
            return Category.objects.require(asked).slug
        if asked is None and choices is not None and len(choices) == 1:
            return choices[0]
        if choices == []:
            raise TeamError(
                422, TeamRefusal.NO_ACTIVE_CATEGORY, f"{target.slug} owns no active category"
            )
        raise TeamError(
            422,
            TeamRefusal.CATEGORY_REQUIRED,
            f"say which of {target.slug}'s categories the ticket moves to",
            {"categories": choices or []},
        )

    def category_choices(
        self, ticket: Ticket, current: Department | None, target: Department
    ) -> list[str] | None:
        """The active categories a move to `target` may choose from; None when the ticket keeps
        its own, as it does with a department that owns none."""
        owned = list(target.categories.values_list("category", flat=True))
        if target == current or not owned or ticket.category in owned:
            return None
        return list(Category.objects.active().filter(slug__in=owned).values_list("slug", flat=True))

    def team(self, slug: str) -> Department:
        found = Department.objects.live().filter(slug=slug).first()
        if found is None:
            raise TeamError(404, TeamRefusal.TEAM_NOT_FOUND, f"no active team {slug!r}")
        return found

    def locked(self, model: Any, public_id: str) -> Ticket:
        ticket = (
            model.objects.select_for_update(of=("self",))
            .select_related("team", "assigned_to", "workflow_status")
            .filter(public_id=public_id)
            .first()
        )
        if ticket is None:
            raise TeamError(404, TeamRefusal.TICKET_NOT_FOUND, "ticket not found")
        status = ticket.workflow_status
        if ticket.resolved_at is not None or (status is not None and status.is_completed):
            raise TeamError(409, TeamRefusal.TICKET_COMPLETED, "the ticket is already resolved")
        return ticket


# --- the assignment service ---

assignment = Assignment()
