from __future__ import annotations

import uuid

from django.db.models import QuerySet
from ninja import Router
from ninja.errors import HttpError

from apps.accounts.domain.access import Access
from apps.review.models import (
    SECURITY_QUEUES,
    AlreadyDecidedError,
    ReviewDecision,
    ReviewError,
    ReviewItem,
)
from apps.review.request_schema import CommentDecisionIn, DecisionIn
from apps.review.response_schema import DecisionOut, ReviewItemOut
from apps.review.services.decisions import review_decisions
from apps.accounts.domain.catalog import Permission
from apps.accounts.permissions import AgentTier, AuthedRequest, SessionAuth, require
from apps.agent.models import AgentTargetKind
from apps.teams.services.assignment import assignment
from apps.tickets.services.comments import CommentReviewChoice, comments

router = Router(tags=["review"])


@router.get("/queue", auth=SessionAuth(), response=list[ReviewItemOut])
@require(Permission.REVIEW_QUEUE_WORK, agent=AgentTier.READ)
def list_queue(
    request: AuthedRequest, queue: str | None = None, state: str = "pending"
) -> QuerySet[ReviewItem]:
    return ReviewItem.objects.for_queue(
        queue=queue,
        state=state,
        security=not Access.of(request.auth.user).holds(Permission.TICKETS_ALL_CATEGORIES),
    )


@router.get("/items/{item_id}", auth=SessionAuth(), response=ReviewItemOut)
@require(Permission.REVIEW_QUEUE_WORK, agent=AgentTier.READ)
def get_item(request: AuthedRequest, item_id: uuid.UUID) -> ReviewItem:
    return _visible(request, _get_or_404(item_id))


@router.post("/items/{item_id}/claim", auth=SessionAuth(), response=ReviewItemOut)
@require(Permission.REVIEW_QUEUE_WORK, agent=AgentTier.CONFIRM, target=AgentTargetKind.REVIEW_ITEM)
def claim_item(request: AuthedRequest, item_id: uuid.UUID) -> ReviewItem:
    item = _visible(request, _get_or_404(item_id))
    if item.comment_id is None:
        assignment.take_review(item, request.auth.user)
        return item
    try:
        item.claim(request.auth.user)
    except ReviewError as e:
        raise HttpError(409, str(e)) from e
    return item


@router.post("/items/{item_id}/decide", auth=SessionAuth(), response=DecisionOut)
@require(
    Permission.REVIEW_QUEUE_WORK, agent=AgentTier.HUMAN_ONLY, target=AgentTargetKind.REVIEW_ITEM
)
def decide_item(request: AuthedRequest, item_id: uuid.UUID, payload: DecisionIn) -> ReviewDecision:
    item = _visible(request, _get_or_404(item_id))
    if item.comment_id is not None:
        raise HttpError(422, "a held comment is decided at /comment-decision")
    for permission in item.permissions_to_decide():
        request.auth.require(permission)
    try:
        return review_decisions.decide_held(item, request.auth.user, payload)
    except AlreadyDecidedError:
        raise
    except ReviewError as e:
        raise HttpError(422, str(e)) from e


@router.post("/items/{item_id}/comment-decision", auth=SessionAuth(), response=ReviewItemOut)
@require(
    Permission.REVIEW_QUEUE_WORK, agent=AgentTier.HUMAN_ONLY, target=AgentTargetKind.REVIEW_ITEM
)
def decide_comment(
    request: AuthedRequest, item_id: uuid.UUID, payload: CommentDecisionIn
) -> ReviewItem:
    _get_or_404(item_id)
    comments.review(item_id, request.auth.user, CommentReviewChoice(payload.choice))
    return _get_or_404(item_id)


def _visible(request: AuthedRequest, item: ReviewItem) -> ReviewItem:
    """Refuses a blocked ticket's item to anyone but security (BR-F8-07)."""
    if item.queue in SECURITY_QUEUES:
        request.auth.require(Permission.SECURITY_QUEUE_WORK)
    return item


def _get_or_404(item_id: uuid.UUID) -> ReviewItem:
    try:
        return ReviewItem.objects.select_related("ticket", "ai_run", "comment").get(id=item_id)
    except ReviewItem.DoesNotExist as e:
        raise HttpError(404, "review item not found") from e
