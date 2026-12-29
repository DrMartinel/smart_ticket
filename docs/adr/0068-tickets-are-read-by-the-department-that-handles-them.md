# ADR-0068: Tickets are read by the department that handles them

**Status:** Proposed (2026-12-04)
**Date:** 2026-12-04
**Would change:** ADR-0045's technician base role (tickets everywhere)
**Builds on:** ADR-0067 (a department is a team), ADR-0049 (categories)
**Keeps:** `router.py` unchanged; the TEAM and DEPARTMENT scopes keep their meaning

## Context

Under ADR-0045 a technician's base role reads every ticket. That was fine
while only IT handled tickets. ADR-0067 makes every department a team, so HR
staff would be technicians too. They would read every IT ticket, and IT staff
would read HR's. Some HR tickets, such as complaints or pay questions, must
also stay hidden from the asker's department head, who might be the subject of
the complaint. Today a head reads every ticket their people raise.

## Decision

1. **A technician reads the tickets their own department handles,** and those
   of the departments under it. `IT` staff read `IT-NETWORK`'s tickets;
   `IT-NETWORK` staff don't read `IT`'s or `HR`'s. A technician with no
   department reads no team's tickets. Every ticket permission that allows the
   TEAM scope follows this rule; global permissions stay global.
2. **Managers and security still read tickets everywhere**, except private ones
   (below).
3. **A person always reads a ticket they raised or own.** A support person
   also reads any ticket no team has yet.
4. **A reviewer reads a ticket whose open review they may decide,** whatever
   its team, so ADR-0065 holds: they may take it. Security's queues stay with
   security, and a runbook's with whoever may run it. Once the review is
   decided, the rule in 1 applies again.
5. **A category can be private** (`ticket_categories.is_private`, set by pull
   request, like `is_security`). Only the department that handles a private
   ticket reads it, along with the person who raised it and the person who owns
   it. "Everywhere" doesn't reach a private ticket, and neither does a
   department head's reach over their people's tickets, nor review (4). A
   ticket is private when **any** of its tags is, the primary or another
   (2026-12-23): a second tag says what else the ticket is about, and showing
   it to everyone would show that too. The handling department is still the
   primary tag's.

6. **Whoever held a ticket until it was reassigned still reads it** (amended
   2026-12-29). They change nothing: no reply, move, take, runbook, cue or
   priority. Only they read it, not their old team, and never a private ticket.
   It is in none of their lists; they open it by its number or a link. With
   support layers (ADR-0067) the L1 person who moved a ticket up still has to
   answer the customer who asks about it, and learns how L2 solved it.
   `Access.covers_ticket` stays the narrow check every write uses;
   `Access.reads_ticket` is the wider one, on the read routes that name it.

## Consequences

- HR and IT can share one system without seeing each other's tickets. HR
  is set aside for now (2026-12-04), and no category is private yet.
- Staff in one IT team stop seeing another IT team's tickets, unless they sit
  in a department above both. A ticket moved to another team leaves its old
  team's view, except for the person who held it (6).
- A manager outside HR, or a security person, can't open a private HR ticket.
  To see one, they need a grant at HR's team scope.
- A private ticket with no team yet is read only by the person who raised it,
  until triage gives it one. Triage always does (ADR-0064).

## Rejected

- **Section by top-level department.** The dev tree has a `COMPANY` root, so
  "top level" would mean everything.
- **A private flag on the department.** Privacy belongs to the kind of
  question, such as a complaint, not to everything HR handles.
