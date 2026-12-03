# ADR-0065: A ticket has one owner, from review to resolution

**Status:** Accepted (2026-12-03). The owner agreed the ownership plan's choices that day.
**Date:** 2026-12-03
**Extends:** ADR-0031 (teams and assignment), ADR-0064
**Keeps:** ADR-0006, ADR-0029, F8's security holds, F5's reveal with a reason

## Context

A review was claimed by one person while the ticket belonged to another or to nobody. Nothing
checked who had claimed a review before someone decided it, and the ticket page could not say whose
ticket it was.

## Decision

1. **Take** makes a person the ticket's owner and claims its open review. Opening a ticket changes
   nothing. The old claim route does the same.
2. Members and supervisors of the ticket's team may take it. While it is in review, so may whoever
   may decide that review. A ticket security holds is taken only by security.
3. Only the owner decides the review. Someone else who may decide it takes the ticket over first,
   with a reason (the reassign route, to oneself).
4. After the decision, the owner keeps the ticket if they belong to its new team; otherwise the
   team's strategy picks someone.
5. **Put back** (`POST /api/tickets/{id}/put-back`) removes the owner and reopens the review.
6. One work list (`view=work`) holds what a person owns, then what their teams have that nobody
   owns, ordered by the deadline that counts now, priority and age.

## Consequences

- An owner may reveal a ticket's hidden personal data, as a claim already allowed. Put back ends
  it.
- A review's claim always follows the owner (`reviews_follow_owner`); migration `review/0007`
  makes existing claims own their tickets.
- The SLA page and the team queue pages are filters of the work list; their addresses redirect.

## Rejected

- **A separate review owner.** Two owners is the confusion this removes.
- **Taking on open.** Looking at a ticket would take it from the list others work from.
