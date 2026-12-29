# ADR-0084: A second plan goal reboots a crashed server

**Status:** Superseded by [ADR-0086](0086-runbook-plans-are-removed.md) (2026-12-29), except the `RB-REBOOT-SERVER` runbook itself, which stays. Was: Proposed (2026-12-25). Built on the owner's request for a new runbook to test plans with, in development
**Date:** 2026-12-25
**Extends:** ADR-0079 (goals), ADR-0083 (drafted from the runbook's own runs)
**Touches:** core-api `apps/plans`, `apps/itsm_mock`; cloud-sim (`crash_loop` with `once`); console (the plan's words)
**Spec:** [F23](../requirements/phase-2/06-F23-runbook-plans.md)

## Context

Only `RB-START-SERVER` could have a plan. A plan needs a goal in code: how the fault is confirmed, when acting is safe and
what a re-check must read. The other runbooks have none, so nothing could test the feature on a second fix.

## Decision

1. **`RB-REBOOT-SERVER` hard reboots a server, and `Goal.SERVER_RECOVERED` is its goal.** It is confirmed when Nova shows
   `ERROR`; it is reached when the same cue reads `cleared`, the rule the start uses.
2. **It is safe only with the host verified up and no person's stop as the last power change.** A fault on the server is
   allowed, unlike for a start: a crashed server always shows one.
3. **The two goals can't match one server.** One needs `SHUTOFF`, the other `ERROR`.
4. **A hard reboot or a start made without the runbook leaves the ticket out of its history**, as ADR-0083 does for a start.
5. **A plan acts only while its runbook makes the change it was tested with.** Both runbooks use one executor, so an edit
   to the runbook's config could otherwise turn a tested start into a reboot.

## Consequences

- A hard reboot loses what the server had not saved. ADR-0048 keeps it human-only for the agent, and that stays. Here a
  person turns the plan live after the replay and the watching period, and the console says what is lost.
- A server that keeps crashing returns to `ERROR` after the reboot. The check then hands it to a person, and the plan goes
  back to watching after `plans.max_failures_in_a_row` of those.
- Not taken: rebooting a server that is `ACTIVE` but hung. No cue verifies "hung", so nothing could confirm it.
