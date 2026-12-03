# ADR-0064: Every open ticket has a team once triage has decided

**Status:** Accepted (2026-12-03). The owner agreed the ownership plan's choices that day.
**Date:** 2026-12-03
**Extends:** ADR-0031 (teams and assignment), ADR-0061 (blocked and escalated handoff)
**Keeps:** BR-F2-06 (the AI's unconfirmed guess never picks a team), `router.py` unchanged

## Context

Triage gave a ticket a team only when it routed it automatically. Of 130 open tickets in the dev
database, 39 had neither a team nor an owner, so no list held them. Rejected and escalated reviews,
and a failed assignment, left tickets the same way.

Workflow rules also used to take an owner's ticket away: entering a status with an `assign_team`
action re-picked someone, so the person who had just moved the ticket lost it.

## Decision

1. Once triage has decided, an open ticket has a team.

   | What triage decided | Team |
   |---|---|
   | Routed automatically | The category's |
   | Sent to a person, or escalated | The confirmed category's, else the fallback team |
   | Blocked | The security category's |
   | Part of a mass incident | As escalated |

   Only the team is set; nobody is picked yet.
2. Every review decision hands the ticket on: approve and reroute as before, reject to the same
   team, escalate to the team's lead (no lead: nobody, and managers are told by
   `ticket.no_lead`). A confirmed block stays with security; a released ticket goes to the
   fallback team. `edit_and_send` is refused.
3. An hourly sweep (`assignment.team_sweep_minutes`) gives a team to any ticket that slipped
   through and audits it. `manage.py give_missing_teams` repairs old tickets once, with
   `--dry-run`; it emails nobody.
4. A workflow's `assign_team` keeps an owner who moves the ticket to another status. It replaces
   the owner only with `replace_owner`, which the seeded Security workflow sets.

## Consequences

- The fallback team is a triage desk: it needs a lead and members, or its tickets wait.
- A blocked ticket has a team, so its members could find it in their work. My work hides it from
  anyone but security; the other lists show what they showed before.
- The database cannot enforce the rule, because a new ticket has no team. The sweep does.

## Rejected

- **Letting the AI's guess pick the team.** It would give an unreviewed guess authority.
- **Leaving blocked tickets without a team.** Nobody would be told they exist.
