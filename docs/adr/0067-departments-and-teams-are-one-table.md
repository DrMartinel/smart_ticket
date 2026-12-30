# ADR-0067: A department is a team

**Status:** Proposed (2026-12-04). The owner chose one table, and every department as a team; the open questions below are not answered.
**Date:** 2026-12-04
**Would supersede:** ADR-0031 §3 and ADR-0041 (separate teams and memberships), the team-lead role's source in ADR-0045
**Builds on:** ADR-0045 (departments and scopes), ADR-0049 (categories), ADR-0064 (every open ticket has a team)
**Keeps:** `router.py` unchanged; `not_support_staff` (only support staff are given tickets)

## Context

F2 made teams to say who handles a ticket. F14 made departments to say where a
person works. Nothing links them, and no recorded reason keeps them apart. In
the dev database on 2026-12-04 each of the nine teams matches one department
under `IT`: all of a team's members are in that department, nobody is in two
teams, and each team's lead is that department's head. The company also expects
tickets for other sections, such as HR.

## Decision

1. **Every department is a team,** in IT, HR, Finance or any other section.
   `acc_departments` holds what teams held; `team_teams` goes.
2. **A department's people are its team.** `team_memberships` goes. The active
   support staff placed in a department take its tickets; an `employee` there
   can't, until a manager gives them a support base role.
3. **The department's head is its lead.** The head also gets the team-lead role
   at team scope; `MembershipRole` goes.
4. **Availability and turn order move to the person,** since a person is in one
   department. Nobody covers for a second one.
5. **Moving a person changes whose tickets they take.** Their open tickets go
   back to the old department's queue, its head is told, and turn order resets.
6. **A department receives tickets by routing only for the categories it owns,**
   or as the fallback. One that owns none receives none by routing, but takes
   a ticket by reassignment with its category unchanged (amended 2026-12-10).
7. **Each department stands alone.** A ticket belongs to exactly one; a parent
   such as IT has its own people and does not pool its children's tickets.
8. **A department keeps its `code` and gains a `slug`,** the old team slug where
   there was one, else from the code. Stored text stays readable.
9. **The two access scopes keep their meaning.** Department scope: tickets
   *asked by* people in a subtree. Team scope: tickets *handled by* exactly one
   department. They must not merge.
10. **Ticket-handling settings need `teams:manage`.** A head's
    `org:departments:manage` and the CSV import don't reach them.
11. **A department is archived only** when it owns no category, has no open
    ticket and isn't the fallback.

Step 2 (access limited by the handling department) is ADR-0068. HR and other
sections on the helpdesk are set aside for now (2026-12-04): the focus is
cloud vendor tickets. No section but IT gets a category before step 2: the technician base role
reads tickets everywhere, so giving it to HR staff opens every IT ticket to
them, and opens HR tickets to IT.

## Consequences

- One tree, one place to manage it, one head for each unit.
- Support staff in a department who were not in its team start to get tickets.
  In the dev data that is `tech1` and `tech2` (Service desk) and `security1`
  (Security). The three reviewers in Quality review join a team that owns no
  category.
- A head's power to move people is now a power over who handles tickets.
- A person can no longer be in two teams.
- `Ticket.team`, `/api/teams` and the `teams:*` URNs keep their names.
- Going back loses detail: the reverse makes a team of every department, with
  its active support staff as members and its head as lead. Restoring the old
  teams exactly means a backup.

## Rejected

- **Two tables joined by a foreign key.** Leaves two records to keep in step.
- **A separate list of who takes a department's tickets.** The owner wants the
  whole department to be the team.
- **A parent department that pools its children's tickets.** Category ownership
  already picks the department, and a pool would undo the team scope.

## Amendment: support layers (2026-12-10)

The owner chose support layers in place of one department per category:
**L1** (service desk) owns every category but security's and is the
fallback, **L2** (specialists) and **L3** (engineering) own none, and
Security stays its own department, since security holds read
`Department.objects.of_security()` and security staff act only on security
tickets. A ticket enters at L1 and moves up by reassignment. Decision 6 was
amended so a department that owns no category can take a reassigned ticket;
it keeps the ticket's category, and asking it for another is refused
(`category_required`).

The data migration `teams/0011_support_layers` converts every database,
fresh or existing, once: the fallback becomes L1, the `platform` owner L3 and
every other support department L2; open tickets, people, heads,
sub-departments and `assign_team` actions naming them move with them, and the
emptied departments are archived with their scoped grants ended. Closed tickets
kept their old department until the next amendment. It does nothing once L1 is the fallback, and its
reverse does nothing.

## Amendment: resolved tickets follow their layer (2026-12-30)

`teams/0012_resolved_tickets_join_their_layer` moves the resolved tickets of
the seven archived support departments to the layer that took each one over,
with the report facts naming them. Left behind, they were in no technician's
reach, so "Solved before" (ADR-0076) and a reply draft's similar tickets
(ADR-0078) were empty for the people who had solved them. Reports now count
these tickets under the layer, not the old department. Its reverse does
nothing.

## Plan: step 1

**Services and recipes:** core-api: model + route · web: both apps' types, console pages.
ai-engine and `router.py`: none.

**Data**

| Table | Change |
|---|---|
| `acc_departments` | Add `slug` (unique), `strategy` (`least_loaded`), `max_open_per_member` (null), `calendar_id` (null), `is_fallback` (false). One fallback; the fallback is not archived |
| `accounts_user` | Add `is_available` (true), `last_assigned_at` (null) |
| `tickets.team_id`, `team_categories.team_id`, `team_reassignments.from_team_id` / `to_team_id`, `acc_assignments.scope_team_id` | Point at `acc_departments` |
| `team_memberships`, `team_teams` | Drop, last |

**Data migration**, in one transaction:

1. Match a team to a department when all its members are in that one department,
   it isn't the default one, and no other team matches it.
2. Otherwise create a department at the top level (also a fresh database's path)
   and place the team's members in it. A person in two teams stops the migration,
   which names them.
3. A lead who isn't the department's head becomes it when it has none; two
   different people stop the migration, which names them.
4. Copy availability and turn order to people; repoint the foreign keys. Stop if
   any row has no match. An inactive team keeps its slug and owns no category.
5. Drop the old tables. The reverse makes a team of every department (same id),
   so a later forward run maps each team back to its department.

`manage.py plan_department_merge` prints all of this first and changes nothing.

**Files**
- `apps/accounts/models.py`: the columns; `owning`, `of_security`, `fallback`, `eligible`, `on_duty`
- `apps/accounts/services/departments.py`: move returns tickets, head becomes lead, archive refusals
- `apps/teams/services/`: assignment picks from the department's people; `config.py` edits settings only
- migrations in `accounts`, `teams` and `tickets`; about 39 files that import `Team`, 27 `TeamMembership`
- `Ticket.desk_of`, notifier, reports, people (leavers)
- admin-console: one Departments page; `/admin/settings/teams` redirects
- `generated.ts` by `make types`; `evals/agent_live/console_fixtures.py`; docs and glossary

**Routes:** paths, permissions and `AgentTier` stay. Creating a team, and adding or
removing a member, go: place the person or create the department at `/api/org`.

**Failure paths**
- a reference with no match, a person in two teams, or lead ≠ head → the migration stops, unchanged
- nobody eligible in the department → the ticket waits in its queue (as today)
- archive with a category → 422 `category_unowned`; with open tickets → 409
  `department_has_open_tickets` (new); the fallback → 422 `fallback_required`

**Tests** (failure paths first)
- `test_an_unmatched_reference_stops_the_migration`
- `test_a_person_in_two_teams_stops_the_migration`
- `test_a_lead_who_is_not_the_head_stops_the_migration`
- `test_every_ticket_category_and_grant_keeps_its_team`
- `test_an_employee_in_a_department_is_never_given_a_ticket`
- `test_a_department_with_no_staff_leaves_its_ticket_in_the_queue`
- `test_moving_a_person_returns_their_open_tickets`
- `test_a_head_does_not_lead_child_departments`
- `test_a_parent_does_not_get_its_childrens_tickets`
- `test_a_lead_reads_no_more_tickets_asked_by_their_department_than_the_head_did`
- `test_a_head_cannot_change_handling_settings`, and the same for the import
- `test_a_department_with_open_tickets_is_not_archived`
- the database refuses a second fallback and an archived one
- `test_access_equivalence.py`: only the routes removed change

**Hard rules:** 1 (router untouched), 3 (assignment failures still reach a
person), 4 (types regenerated, defaults on new fields). No new number.

## Open questions

1. Should the parent, IT, take over as the fallback from Service desk?
   Recommended: no, Service desk stays.
