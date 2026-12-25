# Load-bearing: looks removable, isn't

Things a readability pass will be tempted to "clean up" and must not. Each one exists
to stop the LLM gaining authority, a failure passing as success, or a calibration
being silently swapped. The bug each prevents **does not fail loudly**. That is
exactly why it looks removable.

In a refactor audit, anything that matches this list goes under **"considered, left
alone"** with its reason. Change one only when the user asks for that specific item,
and then treat it as a behaviour change, following CLAUDE.md: say so in the PR and
link the ADR being argued against.

Format: **what** — why it exists — *what guards it*.

Code comments say only what code does (readability.md §2), so this file and
the ADRs are where these reasons live. Where an entry names a comment as its
guard and that comment is later trimmed, the entry is the record.

---

## Repo-wide

- **`proposed_` prefixes on LLM-authored fields.** The asymmetry between
  `proposal.proposed_intent` and `decision.branch` is the point. *CLAUDE.md rule 5.*
- **`router.py` pure, with thresholds passed in as a parameter.** No I/O, no global
  config, no default arguments. *ADR-0001; `services/core-api/apps/tickets/tests/test_router.py`
  (`test_route_is_deterministic_pure_function`).*
- **`thresholds.yaml` parsed into a Pydantic model at boot.** A malformed file must
  stop core-api starting, not surface at routing time. *CLAUDE.md Gotchas.*
- **No cross-service imports.** ai-engine and core-api never import each other's
  code, schemas included. *ADR-0004, ADR-0010.*
- **The wire schema defined in both services.** It looks like duplication to
  dedupe into a shared module. It is one per deployable on purpose. *ADR-0010.*
- **Router types outside `models.py`.** `Branch`, `ReviewQueue`, `RiskTier` sit in
  `router.py`, not beside the models that store them, so the router never imports
  the ORM. *CLAUDE.md rule 1.*
- **Old `ReasonCode` members** (`CIRCUIT_OPEN`). Persisted review items still
  deserialize them. *Comment on `ReasonCode` in `router.py`.*
- **Defaults on persisted contract fields** (`GenerationSignals.quote_applicable = True`).
  Rows written before the field existed must still load. *CLAUDE.md rule 4.*
- **`lib/types/generated.ts` in `services/admin-console` and `services/chat`.** It is generated, so never hand-edit it.
  *`services/core-api/scripts/gen_typescript.py`.*
- **`db_table` names mirroring the spec DDL.** `infra/migrations/sql/` is written
  against those exact names.
- **`--import-mode=importlib`, and no `services/ai-engine/tests/__init__.py`.** A
  whole-workspace pytest run dies at collection without them. *Comment in the root
  `pyproject.toml`.*
- **Separate connect and read timeouts** (3s / 120s). Collapsed, an unreachable
  provider hangs for 120s, while a short read timeout reports a cold model load as
  "down". *Comments in `.env.example`; CLAUDE.md Gotchas.*
- **Literal topology and route pins in tests** (`services/ai-engine/tests/test_build.py`).
  They are verbose on purpose: a dropped or redirected route has to fail.

## core-api

- **100% branch coverage of `masking.py`.** It is the P0 release gate. *The coverage
  command in CLAUDE.md.*
- **An NER failure resolves to `MASK_FAILED`, never to "no PII found".** This is the
  single worst regression possible. *`services/core-api/apps/tickets/tests/test_masking.py`;
  comments in `masking.py`.*
- **No router input carries the LLM's self-confidence.** *ADR-0003, ADR-0071;
  `test_router.py::test_no_router_input_carries_the_llms_self_confidence`.*
- **A runbook proposal's decision carries nothing to run.** The runbook is advice
  shown to the resolver; only a person's press of Run executes one. *ADR-0072;
  `test_router.py::test_a_runbook_proposal_never_carries_a_payload_to_run`.*
- **Hard-gate order in `router.py`.** `mass_incident` comes before the duplicate and
  mask checks. *`test_router.py::test_mass_incident_escalates_before_mask_failed_check`.*
  A failed agent hand-off is the first doubt (`Router.evidence_doubt`, ADR-0066), before
  the retrieval floor, so a hand-off keeps its reason whatever triage proposed.
  *`test_each_earlier_gate_still_wins_over_an_agent_handoff`,
  `test_an_agent_handoff_wins_over_every_later_check`.* The category-set check
  (`category_set_invalid`, ADR-0049) sits after the hand-off and before the floor, so an
  unusable set never hides a block, an escalation, a failed mask or the agent's reason.
  The pipeline's pre-check for an unusable set calls the router too, for the same reason.
  *`test_an_unusable_set_still_lets_the_hard_gates_decide_first`,
  `test_process_ticket.py::TestCategorySet::test_an_unusable_set_still_lets_the_earlier_gates_decide`.*
- **Refuse-before-LLM reports `retrieval_below_floor`, not `schema_invalid`.**
  *`test_router.py::test_refuse_before_llm_reports_retrieval_floor_not_schema_invalid`.*
- **The KB governance path for `auto_reply_allowed`** (the page authority the agent's search
  reads, ADR-0053, ADR-0060): manager role, a non-empty
  reason, and a `KbAuthorityLog` row. Ingestion scripts take the same path. *ADR-0002;
  `KbArticle.set_auto_reply_allowed` in `apps/kb/models.py`;
  `apps/kb/tests/test_article_create.py`.*
- **The deny-by-default `_degraded_signals(ticket)` in `apps/tickets/services/pipeline.py`**: every
  retrieval signal at zero and no category, built through
  `trust_signals()` with the ticket's own PII level and agent hand-off reason. Every run that
  skips ai-engine's proposal (embedding outage, mass incident, budget stop, an unusable
  category set, ai-engine unavailable, all LLMs down) meets the router's hard gates
  (`Router.degraded`, or `route` for the mass-incident and category-set paths) before its own
  reason code. With `PIILevel.ROUTINE` hard-coded there, a critical-PII ticket escalated with
  no security alert, a mask-failed one was recorded as an outage, a hand-off lost
  its reason, and `ai_runs.trust_signals` recorded `routine`.
  *`test_process_ticket.py::TestShortCircuitsMeetTheHardGates`,
  `test_router.py::test_a_degraded_run_does_not_hide_a_hard_gate`.*
- **`AGENT_ROUTABLE_HANDOFFS` names only `agent_needs_staff` and `agent_unresolved`.**
  They are the hand-offs a person confirmed with nothing gone wrong, routed like any ticket
  (ADR-0060). Any other `agent_*` reason added to it would lose the reason its team reads on the ticket.
  *`test_router.py::test_only_the_confirmed_handoffs_count_as_nothing_gone_wrong`.*
- **`AGENT_SECURITY_HANDOFFS` and the mask-failed gate block with an alert (ADR-0066).** Every
  other doubt routes to a team, so dropping one would show unmasked text or an attack to a team;
  with no alert kind for a reason, security could not release the ticket.
  *`test_router.py::test_security_holds_every_unsafe_handoff`,
  `test_agent_handoff.py::test_security_holds_an_unsafe_handoff_and_can_release_it`.*
- **`Assignment.check_reassigner` refusing an owner who moves a held ticket.** Otherwise a security
  owner could hand a blocked ticket's text to another team without releasing it.
  *`test_assignment.py::test_the_owner_cannot_move_a_ticket_security_holds`.*
- **A chunk's titles go into its embedding input, never into `content`**
  (`ArticleIndexer.ingest`). A chunk from the middle of a page means nothing
  to the embedder without them, while `content` must stay the exact text the
  model may quote. *`test_load_demo_kb.py::test_a_new_title_re_embeds_an_unchanged_body`.*
- **`KbChunk.stored_section_title` is the one place a section title is cut**,
  for both `ingest` and `chunks_are_current`. Two spellings would make every
  reload see stale chunks and re-embed the whole KB.
- **`load_demo_kb` rebuilds every `authored_link` row at the end of a load.**
  A link resolves only to a page already loaded, so the per-article rebuild in
  `ingest` misses links to pages loaded after it.
- **`sync_active_from_source` runs only after a full load, touches only
  articles with a `source_url`, and reactivates only pages loaded this time.**
  A `--limit` load would deactivate everything it skipped, an API-created
  article was never in a snapshot, and a page skipped for a hash mismatch
  would come back with stale text. *`test_load_demo_kb.py::test_a_partial_load_deactivates_nothing`,
  `::test_an_article_created_through_the_api_is_never_deactivated_by_a_reload`,
  `::test_a_page_skipped_for_a_hash_mismatch_is_not_reactivated`.*
- **`rebuild_authored_links` deletes and inserts in one transaction.** A
  reader sees the old rows or the new ones, never half of each.
  *`test_link_associations.py::test_a_full_rebuild_replaces_the_source_and_leaves_other_sources_alone`.*
- **`link_scores` skips links out of the KB and to the article itself before
  numbering positions.** Counted, they would use up places the per-seed cap
  counts. *`test_link_associations.py::test_link_scores_follow_document_order_and_skip_self_and_out_of_kb_links`.*
- **`pool_size` is reported, never a router input.** A
  bigger cross-encoder batch is a cost, not evidence for an answer.
  *`test_router.py::test_pool_size_never_changes_the_branch`.*
- **`production.py`'s `DEV_ONLY_SECRETS` equals `.env.example`'s dev secrets.**
  If the template's dev value changed and the denylist didn't, production
  would accept the new public value. The test imports production with
  stand-in secrets, since CI's `.env` is the template.
  *`apps/core/tests/test_settings_env.py::test_productions_denylist_is_the_templates_dev_secrets`.*
- **No `decrypt()` call without a `PiiAccessLog` row** in the same transaction, with
  a mandatory non-empty reason. *CLAUDE.md "Current state".*
- **`PiiReveal.read_logged` inserts the access-log row before it decrypts**, inside
  the reveal's transaction. Decrypting first looks equivalent. Then a failed insert
  leaves plaintext already in memory on a path that can return it.
  *`test_no_plaintext_when_access_log_insert_fails`, `test_decrypt_has_one_caller`.*
- **`PiiReveal.check_rate` inside the reveal's transaction, under a per-actor
  advisory lock.** Counting before the transaction looks the same. Then parallel
  requests all see the same count and a script gets past the hourly limit.
- **`placeholder_level` answering critical for an unknown label.** Defaulting to
  routine looks harmless today. A new credential label would then be revealable
  by technicians, with no error (hard rule 3). *`TestPlaceholderLevel`.*
- **The `pii_access_log` trigger** (`infra/migrations/sql/0007`). The REVOKE beside
  it does nothing to core-api's own role, which owns the table; only the trigger
  stops an UPDATE or DELETE. *`test_access_log_rejects_update_and_delete`.*
- **The reveal reason masked by the regex tier only** (`mask_regex_tier`), not NER.
  Going through `mask_reply` would make every reveal depend on ai-engine being up
  (BR-F5-04).
- **Idempotency key `{ticket_id}:{attempt}` plus `acks_late`.** A redelivered task
  must not route a ticket twice. *The `tasks.py` and `utils/pipeline.py` module
  docstrings.*

### Ticket lifecycle (ADR-0028)

- **`lifecycle.system_move` for every pipeline status write.** Setting
  `ticket.status = "pending_review"` directly looks simpler. It would leave
  `workflow_status` behind and a move in flight running, and it would skip the
  transfer record and audit. *`apps/lifecycle/tests/test_pipeline.py`
  (`test_pipeline_statuses_are_written_only_by_the_lifecycle`).*
- **`system_move` never refuses.** No rule, transition, version or open
  transfer can stop it: it cancels what is in flight and recreates a missing
  pipeline status. A workflow that could refuse the pipeline would leave a
  ticket at `new`, invisible to every queue. *`test_a_pipeline_move_cancels_a_move_in_flight`,
  `test_a_pipeline_status_missing_from_a_workflow_is_recreated`, `test_a_workflows_rules_never_stop_a_reopen`.*
- **Pipeline statuses as targets only of the pipeline, and `new` as unmovable by
  people, even with `force`.** Otherwise a workflow action or a person could put
  a ticket at `auto_routed` without a routing decision, or move one the pipeline
  has not triaged yet.
  *`test_resolver.py` (`test_nobody_but_the_pipeline_moves_a_ticket_into_a_pipeline_status`,
  `test_a_ticket_in_triage_cannot_be_moved_even_by_force`).*
- **`Ticket.status` holding a status key beside `workflow_status`.** It
  duplicates the FK, but chat, the SQL index and every older reader key off
  the string. `Ticket.enter_status` is its only writer.
- **Webhook 5xx retried, 4xx aborting.** A server error is not the gate
  saying no; aborting on it would refuse moves whenever the hook is flaky.
  *`test_a_transient_failure_is_retried_with_backoff_then_fails`.*
- **The callback token includes the run's attempt.** A late callback from an
  earlier attempt can't finish a retried run. *`callback_token` in `actions.py`.*
- **`select_for_update(of=("self",))` in `Lifecycle.commit`.** Without `of`,
  Postgres refuses `FOR UPDATE` on the outer join `select_related` adds.

- **`Lifecycle.lock` taking the ticket before the transfer**, and `lock_run`
  taking the ticket before the run. Locking in any other order deadlocks
  against retries, which lock the ticket first.
- **`commit` re-checking the transition's rules.** A field can change while a
  move waits on its `before` actions.
- **`ActionRunner.finish` writing only while the run is `running`.** A
  pipeline move can cancel a run mid-flight; an unconditional save would mark
  it succeeded. *`test_a_run_cancelled_mid_flight_is_not_marked_succeeded`.*
- **`render_json` for webhook and n8n bodies.** Filling placeholders in the raw
  text lets ticket text add JSON keys. *`test_a_placeholder_cannot_add_keys_to_a_webhook_body`.*
- **The `regex` module's `timeout=` in the `pattern` rule.** Plain `re` has no
  timeout, and a catastrophic pattern would hang a request holding the ticket lock.
- **`Workflow.objects.default()` reseeding a missing default.** Submission
  calls it; without the reseed a flushed or damaged table stops every ticket.
- **`FieldValues.keeping_unchanged` compares keyed hashes, and the hash lives
  on the quarantine row.** Each save numbers its placeholders afresh, so the
  masked text alone always looks changed and fires event rules. The
  hash is keyed, covers the ticket's id and is stored for field values only,
  so a copy of the database can't show which tickets or chats share a value;
  it expires with its row.

### Sign-in (ADR-0029)

- **`SessionAuth` checking the token's `sid` against a live family.** It looks
  like an extra query per request. Without it, signing out leaves the access
  token working until it expires. *`apps/accounts/tests/test_sessions.py`.*
- **The access token kept in memory, not `localStorage`.** Storage is readable
  by any script on the page; memory dies with it. A reload costs one refresh.
- **The reuse grace window** (`AUTH_REFRESH_REUSE_GRACE_SEC`). Without it two
  tabs refreshing together look like theft and sign the user out.
- **`X-Auth-Client` on the cookie endpoints.** It picks the cookie, and as a
  custom header it forces a CORS preflight on cross-origin calls.
- **Refresh tokens stored as SHA-256 hashes.** A database read must not yield
  usable tokens.

### Sign-in through Keycloak (F13)

- **One answer for every failed local sign-in**, and a password hash even for an
  unknown name (`User().set_password`). Distinct codes or a faster reply would
  tell a caller which names are break-glass accounts, the ones worth attacking.
  *`test_local_login_refuses_everyone_alike`.*
- **`Identities.link` refusing break-glass, inactive and ambiguous matches.**
  Linking by email looks like a convenience. A linked break-glass account joins
  the sync, which deactivates it exactly when Keycloak breaks.
  *`TestLinking`.*
- **`OIDC_MIN_REFETCH_SEC` on unknown key ids and the sign-in page.** Without it
  each unauthenticated request with a random `kid` is one call to Keycloak.
- **The sync reading everyone before changing anyone.** Changing users as they
  are read would deactivate half the company on a Keycloak hiccup (BR-F13-08).

### Notifications (F4, ADR-0033)

- **`Notifier.emit` writing in the caller's transaction and sending only
  `on_commit`.** Sending inline looks simpler. A rolled-back assignment would
  then have mailed its assignee, and a slow relay would hold the ticket's row
  lock. *`test_rolled_back_event_sends_nothing`.*
- **`emit` catching every exception in its own savepoint** and auditing
  `notification_emit_failed`. A notice must never undo the event it reports
  (BR-X-07): without the catch, a broken matrix row would fail every assignment.
  *`test_an_emit_that_crashes_is_audited_and_the_event_goes_on`.*
- **The unique key on `(event_id, user, subscription, channel)` with
  `nulls_distinct=False`.** With Postgres's default, a user message's null
  `subscription` makes every row distinct and a re-emit sends twice (BR-F4-08).
  *`test_a_re_emitted_event_never_double_sends`.*
- **`Dispatcher.claim` locking the row (`skip_locked`, `of=self`) and moving it
  to `sending` before the send.** The on-commit dispatch and the sweep can both
  pick a message; only the claim makes it one send. *`test_dispatch_twice_sends_once`.*
- **Mandatory cells read from the catalog, never from `notif_matrix_rules.mandatory`.**
  The column is a display copy; trusting it lets a database edit silence
  security alerts. *`test_mandatory_cell_ignores_preference`.*
- **Webhook secrets under `NOTIFICATION_SECRET_KEY`, not the PII key.** One
  key would give the PII key a second reader, which F5 forbids.
  *`test_decrypt_has_one_caller`.*
- **`TicketEvents.on_status_entered` running the status events in its own
  savepoint and catching every error**, although each `emit` already has one.
  It also reads the transfer's workflows outside any `emit`; a database error
  there would abort the move's transaction and undo the status change (F18
  step 1). *`test_a_database_failure_in_the_status_events_never_undoes_the_move`.*
- **`WebhookPayload.snapshot` sending no subject and no field values when
  `Ticket.is_held_by_security()` or `Ticket.has_unsafe_text()`** (still in
  triage, held by security, `pii_level` mask_failed or critical, or an agent
  injection hand-off). Before triage no
  injection screen has run, a blocked ticket's subject may be the injection
  itself, a mask-failed one holds regex-only text, and a workflow action can
  copy the subject into a field; n8n flows may hand any of it to an LLM
  (BR-F18-02, BR-F17-06). *`test_a_new_ticket_s_first_move_is_sent_without_its_text`,
  `test_a_blocked_ticket_is_sent_without_its_subject`,
  `test_a_ticket_whose_masking_failed_or_found_critical_pii_is_sent_without_its_text`.*
- **`TicketEvents.handed_off` reading the ticket's stored row, in its own
  savepoint, called only once `assign_after_handoff`'s savepoint has succeeded.**
  The SLA clocks set priority and the due time on the engine's own locked copy,
  so the caller's instance still has them empty; and a failure reading the row
  inside the assignment's savepoint would roll back the team and assignee.
  *`test_handed_off_carries_the_ticket_s_workflow_and_team`,
  `test_a_database_failure_raising_handed_off_keeps_the_assignment`.*
- **`Notifier.cells` returning no cell for a `subscribers_only` event, beside
  `save_matrix` refusing one.** A stored row would otherwise mail every status
  change, or a blocked ticket's subject, to people.
  *`test_a_stored_matrix_row_on_a_subscribers_only_event_reaches_nobody`.*
- **`Emission.webhook_messages` building the body in its own savepoint.** The
  snapshot runs queries; a failure there used to roll back the whole emit,
  mandatory security alerts included.
  *`test_a_payload_failure_keeps_the_event_s_person_messages`.*

### Event bus and workflow event rules (F19, ADR-0063)

- **`EventBus.publish` running each in-transaction subscriber in its own savepoint and queueing
  after-commit dispatch via `transaction.on_commit`.** A failing subscriber must never roll back
  the domain write that emitted the event, and Celery must never read an uncommitted `DomainEvent`
  row. *`test_publish_writes_domain_event_and_isolates_failing_in_txn_subscriber`.*
- **`Lifecycle.publish_status_entered` running inside a savepoint and catching errors.** It runs
  inside the commit transaction right after a status move; a database or bus error must be audited
  as `status_events_failed` and never undo the committed move.
  *`test_a_database_failure_in_the_status_events_never_undoes_the_move`.*
- **`WorkflowEventRuleRun` claimed atomically (`get_or_create` on `(event_rule, event_id)`) before
  queueing any actions, with `event_id` stored as a plain UUID (no FK to `domain_events`).**
  Retried dispatches must not re-fire a rule for the same event, and `events.purge` must be able
  to delete expired `DomainEvent` rows without cascading or failing on rule history.
  *`test_event_rule_is_idempotent_per_event`.*
- **`EventRules.handle_event` re-checking `workflow_id`, `is_triage`, and `status_id` before each
  matched rule.** Rules run in order; if an earlier rule moves the ticket off a pinned status or
  into another workflow, later rules for the old status/workflow must record `STALE` rather than
  acting on stale state. *`test_stale_rule_skipped_after_earlier_rule_moves_ticket`.*
- **`Event.suppress_auto_transitions` on system-posted comments (such as refusal notes) and
  `AddComment` actions.** System comments must not re-trigger `ticket.internal_note` /
  `ticket.public_comment` rules into unintended comment feedback loops.
  *`test_refusal_note_does_not_retrigger_internal_note_rule`.*
- **`CallWebhook` redacting `headers` in `ActionRun.resolved_params` and in API read responses for
  callers without `Permission.WORKFLOWS_MANAGE`.** Webhook headers may hold bearer tokens or API
  keys that read-only technicians and run history must never see in plaintext.
  *`test_webhook_headers_redacted_for_read_only_caller_and_resolved_params`.*
- **`Trigger.EVENT` in `GOVERNED_TRIGGERS`, with `EventRules` imposing no depth cap or cycle
  blocker.** Event-driven `MoveStatus` actions stay subject to strict-workflow transitions and
  transition rules, while n8n-style workflow rules allow flexible multi-step chains without
  artificial depth limits. *`test_strict_workflow_refusal_posts_internal_note_and_does_not_retrigger`.*

### Teams and assignment (F2)

- **`pg_advisory_xact_lock('assign:' || team_id)` before picking a person.**
  Two handoffs at once would read the same loads and give both tickets to the
  same member (BR-F2-08). *`test_concurrent_assignments_balance` fails without it.*
- **`assign_after_handoff` running in its own savepoint and catching every error.**
  It runs inside the pipeline's transaction right after the status move; an
  exception there would undo the routing outcome (BR-F2-02, BR-X-07).
  *`test_an_assignment_error_keeps_the_status_and_is_audited`.*
- **`enter_handoff_workflow` running in its own savepoint and catching every error,
  selection included, and moving only a ticket at a handoff status.** It runs at the
  same point as assignment, so an exception would undo the routing decision or the
  reviewer's whole decision (ADR-0049, ADR-0055). A ticket a person has already
  moved on is left alone: matching a custom status by key would land it on a status
  with other SLA and requester flags.
  *`test_a_move_that_fails_after_writing_leaves_no_part_of_it_behind` (the
  savepoint), `test_a_failed_move_never_undoes_the_reviewers_decision`,
  `test_a_failed_move_never_undoes_an_automatic_route`,
  `test_a_failing_selection_is_skipped_audited_and_the_ticket_keeps_its_team` (the
  catch), `test_a_ticket_a_person_already_moved_stays_in_its_workflow`.*
- **`enter_handoff_workflow` called after the move into the handoff status, and
  reading the priority from the row it locks.** The SLA clocks set the starting
  priority when that move commits (`sla_clocks.start`); called earlier, or reading the
  caller's instance, a priority trigger would see an empty priority and silently never
  match (ADR-0055). *`test_the_priority_the_clocks_set_at_handoff_is_the_one_matched`.*
- **The tie check on every trigger change, turning off and deleting included, under
  one advisory lock.** Turning off or deleting the trigger that broke a tie leaves two
  workflows claiming the same tickets, and the selector would quietly pick one by id
  (ADR-0058). Without the lock, two saves could each pass the check and tie together.
  *`test_removing_the_trigger_that_broke_a_tie_is_refused`,
  `test_a_tie_between_two_workflows_is_refused`.*
- **The handoff branch read through `RoutingDecision.handed_off_as()`, not
  `.branch`.** A held-back decision (ADR-0051) still says `auto_route`
  though a reviewer handled the ticket; read raw, an `auto_route`
  rule would catch reviewed tickets and a `hitl` rule would miss them, with no
  error (ADR-0055).
  *`test_a_held_back_auto_route_a_reviewer_hands_off_matches_as_hitl`.*
- **Take checking `expected_version` and raising `tickets.version`.** Two people
  clicking Take on the same row both see an unowned ticket; only the version
  makes the second one a 409 `already_assigned`. *`test_two_takes_one_winner`.*
- **The approval category never comes from `proposed_*`.** The fallback chain is
  the reviewer's correction, the router's category, then the category the
  reviewer confirmed (Jev's signal). Reading the proposal would let the LLM pick
  the team (ADR-0001).

### SLA clocks (F1, ADR-0030)

- **`SlaClocks.guarded` wrapping every clock change in a savepoint and catching
  every error.** The hook runs inside `system_move`, which must never fail for a
  workflow reason (ADR-0028 §2). *`test_system_move_succeeds_when_sla_hook_raises`.*
- **`policy_snapshot` on each clock.** Reading the live policy would move every
  running ticket's due time when someone edits a target (BR-F1-05).
  *`test_policy_edit_does_not_change_running_clock`.*
- **The `warned_at` / `breached_at` / `escalated_at` null checks under
  `skip_locked`, and notice ids from ticket, kind, start and level.** Without
  both, overlapping sweeps or a rebuild send the same breach again.
  *`test_each_sla_level_fires_once`, `test_a_rebuild_does_not_send_a_breach_again`.*
- **`recompute` keeping a due time that has already passed.** Recomputing past the
  target would otherwise stamp "due now" over the real breach time.
  *`test_a_rebuild_keeps_the_time_a_clock_fell_due`.*

### Requester chat and comments (F3, ADR-0034)

- **Prior turns built only from decided turns, re-checked for a block or a
  mask failure on every build.** A turn still at `new` hasn't passed the
  injection check, and a blocked turn decided after the next question was
  asked must still never become context.
  *`test_an_undecided_turn_is_never_context`,
  `test_a_blocked_turn_is_never_context_even_if_the_conversation_stayed_open`.*
- **The `reporter_id` filter beside `conversation` in `prior_turns`.** A forged
  or misattached ticket in the conversation would otherwise reach the model.
  *`test_prior_turns_only_from_same_conversation_and_requester`.*
- **`context_for` catching every error and analysing the ticket alone.** The
  context is an extra; a failure building it must never keep the ticket from
  a decision (ADR-0034, BR-X-07). *`test_a_failure_building_context_analyses_the_ticket_alone`.*
- **Only `draft_answer`, `infer` and `graph/ticket.py` read `prior_turns` in
  ai-engine, and only the agent's request, state and `choose_action` read
  `earlier_turns` (BR-F15-17).** Anywhere else they could become a signal or a
  score.
  *ai-engine `test_only_the_draft_the_proposal_and_the_agent_read_earlier_turns`.*
- **`hidden_for_review` and the comment's review item.** A comment whose NER
  failed carries only the regex tier's masking; staff must not read it until a
  person checks it, exactly as a `mask_failed` ticket. *`test_reply_mask_failed_hidden_and_queued`.*
- **The placeholder-collision retry in `Comments.add`.** Two comments masked at
  once would both take `[EMAIL_n]`, and the second would overwrite the first's
  quarantine reference in `pii_map`.
- **`reopen_now` refusing an open ticket.** The old `reopen_ticket` reopened
  anything, which would inflate the reopen counts.
  *`test_the_reopen_task_refuses_an_open_ticket`.*

### Security inbox (F8)

- **`SecurityAlerts.raise_` as the only writer of `security_alert` audit rows.**
  An event written straight to the audit log is seen by nobody.
  *`test_every_security_alert_audit_raises_an_alert`.*
- **The advisory lock and `select_for_update` around grouping.** Two raises at
  once would each create an alert and page security twice. *`test_repeat_alerts_group`.*
- **`ack_overdue_notified_at` set by a conditional update.** Overlapping sweeps
  would page again. *`test_overdue_acknowledgement_is_escalated_once`.*
- **Release moving the ticket with `system_move` and a new review item, never
  `process_ticket`.** Re-running the AI would block it again.
  *`test_release_goes_to_a_person_not_the_ai`.*
- **`SECURITY_QUEUES` excluded from handoff in `ReviewDecisions.decide`.**
  Otherwise agreeing with a block assigns a blocked ticket to a team.
  *`test_a_true_positive_keeps_the_ticket_blocked_and_assigns_nobody`.*

### Rollout and thresholds (F9, ADR-0035)

- **`Rollout.is_live` read in `_finalize`, never in `router.py`.** The flag
  decides whether a decision is carried out, never which it is; replays depend
  on the router staying pure. *`test_route_is_identical_whatever_the_flags`.*
- **The flag alone, and a snapshot missing the flag's key reads as held
  back** (ADR-0051). `was_held_back()` and `objects.held_back()` read the
  same `BRANCH_FLAG` mapping and must agree: a report or gate that counts
  differently from the pipeline shows a manager the wrong number.
  *`test_a_flag_off_holds_back_its_branch`, `test_held_back_and_was_held_back_agree`.*
- **`turn_all_off` creating missing flag rows before turning them off.** A
  branch with no row reads as on, so skipping it leaves that branch live after
  "turn everything off". *`test_turn_all_off_turns_every_flag_off`.*
- **No `runbook` member in `FlagBranch`** (ADR-0006). *`test_no_runbook_flag_exists`.*

### Mass incidents (F7)

- **One advisory lock (`mass_incident`) for matching and detection, with no
  category in the key.** The category is unknown at detection; keying on it
  merged every incident into `other`. *`test_unrelated_outages_get_separate_incidents`.*
- **The detector leaving out the ticket itself and linked tickets, and
  `ticket_count` recounted from `incident_links`.** The ticket's embedding is
  stored before detection, so it counted twice.
  *`test_ticket_count_counts_each_ticket_once`, `test_ticket_count_comes_from_the_links`.*
- **`Incidents.agree` deciding with `handoff=False`.** Confirming agrees with
  the router; a hand-off would assign forty tickets to a team, and an
  eval candidate would teach the eval set from agreement.
  *`test_confirm_approves_without_eval_candidates`.*
- **`Incidents.agree` leaving security and `mask_failed` items open.** A ticket can be linked
  to an incident while it is blocked or its masking failed: the matcher links before the
  router blocks it, and the detector sweeps in earlier tickets. Approving their item in the
  manager's name would close a PII or injection review nobody did.
  *`test_confirm_leaves_a_linked_critical_pii_review_open`,
  `test_confirm_leaves_a_swept_in_mask_failed_review_open`.*
- **`attach` always skipping the review item, with no flag** (ADR-0051, the
  owner's choice). A flag check here would hold back an action the Rollout
  page doesn't name. *`test_a_late_joiner_is_attached_with_every_flag_off`.*
- **`mask_text` raising on `mask_failed`.** A broadcast reaches every linked
  requester; a failed mask must send nothing. *`test_a_masking_failure_sends_nothing`.*
- **Close-all catching `LifecycleError` per ticket.** One refused move must not
  stop the rest. *`test_close_all_continues_after_refusal`.*

### KB governance (F6, ADR-0036)

- **Drafts in their own table, with no grant to `ai_engine_ro`.** A status on
  `kb_articles` would need a filter in every ai-engine query; one forgotten
  filter puts unreviewed text in front of the model.
  *`test_draft_invisible_to_ai_engine_queries`.*
- **`KbDrafts.publish` revoking in the approve transaction, and never
  granting.** Split from the page write, a crash leaves new text under the old
  approval. *`test_edit_revokes_authority_with_log_row`, `test_publish_never_grants_authority`.*
- **`KbSearch` reading `KbArticle.objects.authorized()`, not `auto_reply_allowed`.** Text
  changed outside a draft (a reload, a SQL fix) would otherwise keep its approval silently.
  *`test_hash_mismatch_means_not_authorized`.*
- **`TextSha256` hashing exactly `title + "\n" + body` as UTF-8, like
  `text_sha256`.** If the two drift, every page reads as not authorized in the
  F9 gate count and nothing fails. *`test_the_database_hash_matches_the_python_hash`.*
- **Conflicts compared by the text hash, not `version`.** A grant bumps the
  version, so a version check makes every open draft a conflict.
  *`test_a_grant_alone_is_not_a_conflict`.*
- **`KbAuthority.bulk` checking every page before changing any.** A partial
  bulk grant would approve the low-risk half of a request that had to be
  refused. *`test_bulk_refuses_high_risk`.*
- **`KbDrafts.ingest` running `indexer.ingest` inside `transaction.atomic`.**
  `ingest` deletes the chunks first; outside a transaction a failed embed
  leaves the page with none. *`test_a_failed_ingest_keeps_the_old_chunks`.*
- **`KbGaps.build` deleting only open clusters on a re-run.** Deleting the
  report would cascade to a dismissed topic and bring it back next week.
  *`test_a_dismissed_topic_is_hidden_from_later_reports`.*

### Reporting (F10)

- **SLA % from stopped clocks only (`TicketFactsQuerySet.stopped`), never
  `sla_due_at`.** `sla_due_at` is wall-clock and written only by `set_sla`;
  a running or cancelled clock in the denominator changes last month's number
  every night. *`test_sla_compliance_uses_clocks_not_sla_due_at`,
  `test_an_open_breached_clock_is_only_open_overdue`.*
- **`linked_incident` rows left out of every SLA %.** Their clocks were paused
  by design; counting them makes a mass incident look like a team failing.
  *`test_incident_tickets_excluded_from_team_sla`.*
- **`automation_rate_live` and `_would_have` as separate fields, labelled
  "not a target".** One number counts shadow decisions as automation that
  never happened (ADR-0006). *`test_automation_rate_split_live_vs_shadow`.*
- **The rollout report calling `rollout_metrics.shadow_agreement` over
  `reports.rollout_days`.** A second query or window would show a manager a
  different number than the gate approves on.
  *`test_ac_f10_10_shadow_agreement_uses_the_gate_query`.*
- **`Reports.team_scope` / `reviewers` refusing instead of filtering
  silently.** Per-person rows are need-to-know (BR-F10-05).
  *`test_lead_cannot_read_other_team`, `test_ac_f10_04_a_reviewer_sees_only_themself`.*
- **The weekly email's event id derived from the ISO week.** A beat retry
  would otherwise email every manager twice. *`test_the_weekly_email_goes_once_per_week`.*

### Role enforcement (PRE-1)

- **A `require(Permission…)` gate on every route, even signed-in-only ones** (once `require_role` with `ALL_ROLES`).
  It looks redundant next to `SessionAuth`. Without it,
  `test_every_route_is_gated` can't tell a route someone forgot from one
  that is meant for everyone. *`apps/accounts/tests/test_role_enforcement.py`.*
- **The `__signature__` `require_role` sets, with annotations evaluated.**
  Ninja evaluates string annotations in `call.__globals__`, which for the
  wrapper is `permissions.py`. In a module with `from __future__ import
  annotations` every request body then fails to resolve, and each call is a
  500. *The chat and review API tests.*
- **`gate_authentication` wrapping each gated route's auth callback** (`GatedAuth`,
  called in `config/urls.py`). The check inside the handler looks like enough.
  Without the auth-layer one, Ninja validates the body first: a refused caller
  with a malformed body gets a 422 listing the schema and no `access_denied`
  row. *`test_a_refused_caller_is_refused_before_the_body_is_read`.*
- **`gate_of` following `__wrapped__`.** `@paginate` sits above the
  gate on `GET /api/kb`; without the walk that route reads as ungated.
- **The runbook checks in `RunbookExecution.objects.execute`**
  (`may_run_runbooks` for the approver and the executor) beside the route
  gates. Approvals recorded before PRE-1 had no role check; the model
  check refuses them however execution is reached (ADR-0006).

### People, departments and access (F14, ADR-0045)

- **Locked permissions** (`PermissionSpec.locked`) that a custom role can
  never hold. Without them a custom role is a quiet path to KB authority,
  PII reveal or access admin that no route gate notices.
  *`test_every_locked_permission_is_refused_on_a_custom_role`.*
- **`ADDED_SINCE_SNAPSHOT` and the route snapshot** in
  `test_access_equivalence.py`. They look like bookkeeping. They are the only
  proof the move from roles to permissions changed nobody's access: a new
  route must be listed with its permission, and every old route must admit
  the same people as before.
- **System roles grantable by `access:grant` holders, custom roles only by
  holders of each permission** (`Grants.check_grantable`). Making system
  roles follow the custom rule stops a manager giving the ADR-0042 add-ons;
  making custom roles follow the system rule lets a manager build one with
  anything they lack.
- **`Grants.changed` ending the person's sessions.** `Access.of` is cached on
  the user object for the request; without the revoke, a grant ended now
  still applies until the session's token expires.
- **The grantee excluded at every step of `AccessReviews.reviewer`,** with
  `no_other_reviewer` when nobody else can answer. Falling back to the
  opener alone hands an access admin their own grant to keep.
- **`People.set_status` writing through a queryset `.update()`.**
  `test_pipeline_statuses_are_written_only_by_the_lifecycle` reads any
  `x.status =` as a ticket status write.
- **`test_services_check_permissions_not_role_names`** and its short
  allowlist. A service that tests `user.role == "manager"` again quietly
  ignores custom roles and scoped grants: a custom role holding the
  permission is refused, and a manager whose grant was ended keeps the rule.
- **`delegated=True` going through `check_delegated` *and then* the
  hold-each-permission check.** Skipping the second lets a head hand out
  a delegable role holding permissions the head lacks in that subtree;
  skipping the first lets a head grant system roles or anyone outside
  their subtree.
- **`WITHDRAWN_SINCE_SNAPSHOT`** in `test_access_equivalence.py`: routes the
  snapshot had that are gone on purpose (`PUT …/rights`). Without it the
  equivalence test either fails or gets its snapshot edited, which hides
  the next accidental removal.
- **`tickets.requester_department` set at submit,** not read through the
  reporter later. A person moved to another department would otherwise
  carry their old tickets into their new head's reports.
- **`select_for_update(of=("self",))`** in `Grants.locked` and
  `People.release_tickets`: Postgres refuses a row lock across the nullable
  joins `select_related` adds.
- **`runbooks.approval_of` refusing a decision whose `decided_via` isn't
  `human`.** The `review_decision_decided_by_a_person` CHECK already forces
  `human`, so the check looks dead. It is ADR-0046 §7's second check, so a
  later write path that bypasses the constraint still can't run a runbook on
  an agent's approval (ADR-0006).
  *`test_a_runbook_refuses_an_approval_not_made_by_a_person`.*
- **`require` returning or raising in its agent branch before it reads
  `X-Agent-Action`, and `AgentActions.applying` filtering on `user=user`.**
  Either change lets an agent apply its own confirm or draft, or one person
  apply another's. *`test_an_agent_cannot_apply_an_action`,
  `test_someone_elses_action_is_not_theirs_to_apply`.*
- **`AgentActions.applying` claiming the action in its own short transaction,
  not wrapping the handler in one.** Routes write refusal rows on purpose and
  then raise (`access_denied`, `pii_reveal_refused`, security alerts). An
  outer transaction would roll those rows back, and a failed draft could be
  retried without the reveal rate limit counting it. Only the route's own
  failure puts the action back to `pending`: the `agent_action_applied` write
  sits outside that `try`, or a lost audit row would let a done action run
  again.
  *`test_a_refused_apply_keeps_its_access_denied_row`,
  `test_a_rate_limited_reveal_through_a_draft_is_recorded_and_alerted`,
  `test_an_applied_action_cannot_be_applied_again`,
  `test_a_failed_applied_audit_row_does_not_reopen_a_done_action`.*
- **`SessionAuth` looking up the agent turn on every agent call** (running,
  conversation active, both the token's user's). The token's own `exp` is
  longer than most turns; without the lookup a finished turn's token, or one
  for an ended conversation, keeps acting as the user until it expires
  (FR-F15-003). *`test_a_token_of_a_turn_that_is_not_running_is_refused`,
  `test_a_token_of_an_ended_conversation_is_refused`,
  `test_a_token_naming_someone_else_s_turn_is_refused`.*
- **`AgentTurns.start` handing off a `mask_failed` or `critical` message before
  it queues the turn.** Queuing it would send text whose PII is unknown, or a
  password, to the agent's model (BR-F15-08). `earlier_turns` leaves out the
  same levels: a `critical` message skipped NER, so its names are still raw.
  *`test_a_message_whose_masking_failed_reaches_no_model_and_hands_off`,
  `test_a_message_with_critical_pii_reaches_no_model_and_hands_off`,
  `test_a_critical_turn_is_never_an_earlier_turn`.*
- **`AgentTurns._hand_off` opening the ticket in the transaction that marks the
  turn `handed_off`.** Opened after it, a failure leaves a handed-off turn with
  no ticket that nothing retries, and a poll between the two writes sees no
  ticket and stops polling. Inside it, a failure rolls the turn back to
  `running` and the sweep hands it off again, as `agent_engine_unavailable`. *`test_a_hand_off_whose_ticket_fails_leaves_the_turn_running`,
  `test_a_short_message_s_hand_off_opens_a_ticket`.*
- **`TicketIntake` queuing `process_ticket` only after the ticket's
  transaction commits.** Queued inside it, a fast worker looks the ticket up
  before it exists and leaves it at `new` with no routing decision.
- **`AgentTurns._record` and `_hand_off` locking the turn and acting only while
  it is `running`.** The sweep hands off a turn that ran too long; a late
  answer from ai-engine must not overwrite that, or a person's ticket and a
  "done" reply would both stand. *`test_a_late_answer_for_a_turn_already_handed_off_is_dropped`,
  `test_a_turn_runs_once_however_often_it_is_delivered`.*
- **`AgentTurns.earlier_turns` leaving out the reply of a turn with an
  `injection_flagged` step.** The next turn starts unflagged; carried as
  "You: …", a reply the injected text steered would reach its prompt as the
  assistant's own words and could be repeated in a hand-off's summary.
  *`test_a_turn_that_read_flagged_text_carries_no_reply_into_the_next`.*
- **`AgentTurn.card_of` adding "Something else" in code.** The model can only
  offer refs from its own results; without a button code adds, a card of
  wrong choices leaves the person nothing to press but a wrong one
  (BR-F15-22). `earlier_turns` carries the card without it, so the model
  never learns to offer it. *`test_something_else_is_always_on_the_card`,
  `test_an_earlier_turn_carries_the_choices_its_card_offered`.*
- **`AgentTurns._record` downgrading a `needs_staff` hand-off to
  `agent_schema_invalid` unless it is a chat turn with a text and a summary
  within `max_handoff_summary_chars`.** ai-engine checks the same; this is
  the second check, so an ai-engine that drifts can't hand off on the
  console or store an empty or oversized summary (BR-F15-23).
  *`test_a_needs_staff_hand_off_missing_its_text_or_summary_is_schema_invalid`,
  `test_console_surface_has_no_hand_off`.*
- **`AgentTurns._record` storing a `needs_staff` hand-off whose steps include
  an `injection_flagged` one as `agent_injection_in_result`.** The rest of a
  flagged turn is read-only (BR-F15-11); without this, text that steered the
  model reaches staff as the assistant's summary on the ticket. ai-engine
  ends such a turn the same way; this is the second check. It runs after
  the validity check, so a console or malformed hand-off stays
  `agent_schema_invalid` whether or not a step was flagged.
  *`test_a_needs_staff_hand_off_after_a_flagged_result_is_injection_in_result`,
  `test_a_console_hand_off_after_a_flagged_result_is_still_schema_invalid`.*
- **`proposed_handoff_summary` stored only in its own `tickets` column,
  never in the subject, the body or `TicketMasked`.** It is model text; in
  the subject it would reach triage's prompts as if the person wrote it
  (BR-F15-25), and the requester's routes never show it.
  *`test_handoff_summary_never_reaches_triage_or_routing`,
  `test_the_summary_is_shown_to_staff_and_never_to_the_requester`.*
- **`require` counting an agent call by its gate's tier, never by its HTTP
  method, and `count_step` letting only a write open free reads.** The cloud
  queries are POSTs that only read; counted as writes, a few of them use up
  the turn's write cap before the change the person asked for (FR-F17-011).
  Every write counts, and only a write sets `counted_step`: up to
  `max_free_reads_per_step` reads naming that step (`X-Agent-Step`) are then
  free, so `ask_helpdesk`'s polls never use up the read cap while triage
  thinks. A read-only step counts every read. The caller sets the header, so
  a read that could open its own free reads, or a free-read count with no
  cap, would let a holder of the turn's token read without limit; as it is,
  a turn reads at most `max_read_calls_per_turn` + `max_tool_calls_per_turn`
  × `max_free_reads_per_step` times. A step number above the surface's
  `max_steps` is refused. With `max_read_calls_per_turn` unset, reads are
  counted but never refused, as in F15. `ran_a_read` reads this count,
  core-api's own, never the steps ai-engine reports.
  *`test_an_agent_s_post_query_counts_as_a_read_never_a_write`,
  `test_a_turn_s_reads_beyond_max_read_calls_are_refused`,
  `test_without_max_read_calls_core_api_caps_no_read`,
  `test_twenty_polls_of_ask_helpdesk_leave_the_turn_able_to_read`,
  `test_a_write_counts_whatever_step_it_names`,
  `test_reads_naming_one_step_are_refused_at_the_read_cap`,
  `test_a_poll_beyond_the_free_reads_of_its_step_counts`,
  `test_a_step_beyond_the_turn_s_steps_is_refused`.*
- **`AgentSteps` live recording in the route gate being best-effort.** After a
  route handler or `agent_actions.propose` commits—or when the gate refuses
  with 403/429—an exception while writing trace telemetry must never fail the
  caller, turn a completed write into HTTP 500 (`ToolFailed`/`OutcomeUnknown`),
  or mask a refusal. *`apps/agent/services/steps.py`.*
- **Numeric-only `finding`, plain-identifier `resource`, and clearing both on
  `injection_flagged` steps.** `extract_observation` reads only counts, metric
  values, and durations—never log messages, span attributes, or KB passages—and
  `extract_resource` / `plain_resource` accept only plain identifiers
  (`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`) for allow-listed single-resource tools,
  falling back to the route's path ID when a tenant-controlled cloud resource
  name is not plain. Both `AgentSteps.complete` and `AgentTraceStepOut.of`
  clear `finding` and `resource` whenever `injection_flagged` is true, and
  `AgentTraceOut.of(..., staff=False)` omits every staff-only field (args,
  paths, queries, decisions, refusals, tokens, cost, rejection) on the chat
  surface. *`apps/agent/tests/test_trace.py`.*

### Infra reads and queries (F17, ADR-0048)

- **`QueryLog.own_scope` refusing when Keystone can't answer.** Falling back
  to "every project", or to none, would either show a customer another
  company's servers or tell them they have none, and neither fails loudly.
  *`test_a_failed_membership_lookup_refuses_and_never_widens`,
  `test_a_failed_membership_lookup_refuses_a_query_without_reaching_a_backend`.*
- **`Inventory.require_reach` raising `BackendNotFound`, and `Observability.trace`
  answering 404 for a trace outside the scope.** A 403 would confirm that the
  resource exists in another company's project.
  *`test_a_customer_cannot_see_another_companys_server_404_like_a_missing_one`,
  `test_a_trace_outside_the_scope_is_not_found_like_a_missing_one`.*
- **The project matcher in `MetricQuery.promql` and the `project=` values the
  `Prometheus` client sends prom-label-proxy.** Elasticsearch has no
  document-level security here, so `scoped()` in `domain/queries.py` is the only
  scope a log or trace search has; Prometheus gets it twice on purpose.
  *`test_every_log_search_filters_the_callers_projects`,
  `test_every_metric_selector_carries_the_scope_matcher_and_the_proxy_its_projects`.*
- **The compilers raising on an empty project set, and `Observability` not
  calling a backend for one.** `project=~""` matches every series that has no
  `project` label, and an empty `terms` filter is easy to drop by accident; an
  empty scope must mean "nothing", decided in core-api, not left to the proxy.
  *`test_another_companys_project_reaches_no_backend`.*
- **`Read.shown` masking every free text, and `MaskedTexts` withholding when
  masking raises.** Log lines and span attributes are written by whoever runs
  the workload; a masking failure read as "no PII" would send it raw to the
  model and the chat.
  *`test_ner_failure_withholds_log_messages_but_keeps_counts`,
  `test_pii_in_a_log_line_or_span_attribute_is_masked`.*
- **`mask_all` failing a whole batch, and failing it when an NER span runs from one
  text into the next.** NER reads several cloud texts joined by newlines; a span
  that crosses the join is found in no single text, so masking each text with it
  would leave the name raw in both. A text with critical PII never joins a batch.
  The cost is that one hostile log line can ask the model to skip its neighbours,
  so batches stay small (`masking.batch_max_texts`, `batch_max_chars`).
  *`test_a_span_across_two_texts_is_never_shown_as_clean`,
  `test_a_failed_batch_fails_its_own_texts_only`.*
- **`Catalog.labels_of` dropping `host` for customers, on filters and on the
  labels an answer shows.** The hypervisor a server runs on is the provider's,
  and naming it lets a customer map which other tenants share their machine.
  *`test_a_customer_answer_never_shows_the_hypervisor_label`.*
- **Raw PromQL runs as `ScopedPromQL` writes it back out from Prometheus's
  parse, never as its author wrote it.** Sending the text would mean trusting
  that core-api's walk and Prometheus read it alike; writing it out means only
  checked tokens reach Prometheus, each selector with the project matcher, and
  the walk holds even if the parser answered a different tree. Every name is
  refused unless it is a plain identifier and every value goes through
  `promql_string`, so no value can close a selector's braces and start an
  unscoped one. *`test_every_selector_is_scoped_however_deep_it_sits`,
  `test_a_tree_core_api_cannot_check_is_refused_and_never_run`,
  `test_a_label_value_cannot_break_out_of_its_matcher`.*
- **`ScopedPromQL.expr` refusing a node, matcher, modifier or matching it
  doesn't know (`unsupported`), `expect` refusing a key `NODE_KEYS`,
  `MATCHER_KEYS` or `MATCHING_KEYS` doesn't list, and `Observability.promql`
  refusing a query that nests too deeply.** A newer Prometheus adds syntax
  (duration expressions, for one) or a key to a node it already had, and
  writing an unknown node out as nothing, or dropping a key, could drop a
  selector's scope or change what runs. A `RecursionError` left alone is a
  500 with no `infra_queries` row.
  *`test_a_tree_core_api_cannot_check_is_refused_and_never_run`,
  `test_a_query_nested_too_deeply_is_refused_and_never_run`.*
- **`matches_everything` reading a matcher's regex with RE2 (`google-re2`),
  never Python's `re`.** The regex is the caller's, and the agent can send
  it: Python's backtracking engine takes hours on one Prometheus accepts
  (`a|db-01|` then forty `.*` then `Q`), and three such requests hold every
  gunicorn worker. RE2 runs in linear time, and it is Prometheus's own
  syntax, so a leading `(?i)` inside `(?s:…)` compiles as it does there.
  *`test_a_catastrophic_regex_is_checked_in_linear_time`,
  `test_a_matcher_that_narrows_is_allowed`.*
- **`ScopedPromQL.regex_options.max_mem` set from `max_regex_kib`, and
  `max_regex_matchers` counted in `matches_everything`.** Linear time is not
  cheap: RE2 expands `\pL` into a large UTF-8 automaton, so at its default
  8 MiB a 2,000-character query holds about 130 matchers like `\pL{300}`,
  each near the cap, and google-re2 keeps 128 compiled programs per process.
  That measured 8 s of CPU and 345 MB per request. The two caps bound one
  regex's compile and the regexes per query; `=` and `!=` aren't counted.
  *`test_a_regex_over_the_memory_cap_is_refused_and_never_run`,
  `test_more_regex_matchers_than_the_cap_are_refused`.*
- **`match_all` is best effort for `=~`.** A regex accepting every sample
  value is refused, as are `!=""` and a `!~` whose regex matches `""` and no
  sample (`!~"()"`, `!~"^$"`); a wider regex that misses one sample still
  runs. What bounds such a query is `max_series`, checked after it runs, and
  the project matcher, which no regex can widen.
  *`test_a_raw_query_outside_the_checks_is_refused_and_never_run`.*
- **`ScopedPromQL.binary` refusing `project` or `project_name`
  (`PROJECT_LABELS`) in `group_left` or `group_right` (`field`).** Either
  copies the other side's label onto the result, so a series reads as
  another project's, as `label_replace` would. `project_name` is on every
  server, volume and port series.
  *`test_a_raw_query_outside_the_checks_is_refused_and_never_run`.*
- **`project_id` with `min_length=1` on the metric, PromQL, log and trace
  bodies.** `project_id=""` passes `InfraScope.narrowed_to` and scopes every
  selector to `project=""`, which Prometheus and prom-label-proxy both read
  as "series with no project label": the provider's own.
  *`test_an_empty_project_id_is_refused_and_runs_nothing`.*
- **A parser that fails refusing the query (424, or 422 `backend_refused`),
  and `PROMETHEUS_PARSE_URL` used only for `parse_query`.** That URL is
  Prometheus itself, with no proxy in front: falling back to the text as
  written would run an unchecked query, and a range query sent there would
  skip prom-label-proxy. *`test_an_unreachable_parser_refuses_the_query_and_never_runs_it`,
  `test_a_parser_answering_an_error_refuses_the_query_and_never_runs_it`,
  `test_every_selector_of_a_raw_query_carries_the_callers_project_and_only_the_proxy_runs_it`.*
- **`PROMQL_FUNCTIONS` leaving out `info`, `label_replace` and `label_join`,
  and `PROMQL_AGGREGATIONS` leaving out `count_values`.** `info()` selects
  `target_info` series that are not in the tree, so neither core-api nor
  prom-label-proxy scopes them; the other three can write a `project` label
  into an answer, so a series reads as another project's.
  *`test_a_raw_query_outside_the_checks_is_refused_and_never_run`,
  `test_the_catalog_lists_raw_promql_functions_for_staff_only`.*
- **No raw PromQL route on the requester router (OQ-F17-05).** Raw PromQL can
  name any metric, the provider's own included; customers get structured
  queries over the catalog only. *`test_customers_have_no_raw_promql`.*

### Customers (F17 §o, ADR-0048 decision 11)

- **`Customers.stamp` running the lookup in a savepoint and catching every
  error.** It runs at the top of `ticket_process`, before triage, and
  `process_ticket` never retries: an error escaping it (a bad
  `OPENSTACK_AUTH_URL` raises `httpx.InvalidURL`, which the client doesn't
  wrap) would leave every ticket at `new` with no decision once one customer
  row exists. *`test_a_failed_lookup_never_keeps_a_ticket_from_its_decision`.*
- **A failed lookup is `unavailable`, with no `ReasonCode` and no review item
  of its own.** It looks like a hard rule 3 gap, but the spec decided it
  (BR-F17-21, OQ-F17-09): the ticket gets the decision it would have had with
  no customer, the audit row and the ticket page name the failure, and
  applying the highest floor instead would make every ticket P2 during a
  Keystone outage. *`test_customer_never_changes_the_decision`* (found,
  unavailable and none decide alike).
- **Only `initial_priority` acts on the customer.** The router, the trust
  score and ai-engine's request never read it; the tier floor only raises the
  starting priority at handoff, never lowers it (BR-F1-16).
  *`test_customer_never_changes_the_decision`,
  `test_a_floor_below_the_rules_priority_never_lowers_it`.*

### Infra changes (F17 §h.1, ADR-0048)

- **`OpenStack.change` telling "never sent" (a connect failure,
  `infra_backend_unavailable`) from "sent, no answer" (any later transport
  error or a 5xx, `ChangeOutcomeUnknown`), and `InfraChanges.send` calling the
  cloud once.** A reboot or a detach whose answer is lost may have happened;
  sending it again, or answering as if it was never sent, invites a second one
  (AC-F17-08). The same split as the runbook executors'.
  *`test_a_confirmed_reboot_whose_answer_is_lost_is_sent_once_and_never_again`,
  `test_a_persons_change_whose_answer_is_lost_answers_502_after_one_call`,
  `test_a_change_never_sent_is_unavailable_and_its_action_stays_pending`.*
- **`InfraOutcomeUnknown` being an `OutcomeUnknownError`, and
  `AgentActions.applying` catching that before its catch-all.** The catch-all
  puts a failed action back to `pending`, where the person could confirm the
  change again; a lost answer ends the action `outcome_unknown` instead.
  `OutcomeUnknownError` lives in `apps/core/errors.py` so `apps/agent` never
  imports `apps/infra`.
  *`test_a_confirmed_reboot_whose_answer_is_lost_is_sent_once_and_never_again`.*
- **An action's target is the gate's `target` and the route's one path
  parameter (`AgentCall.path_value`, from `resolver_match.kwargs`), never a
  name looked up in the arguments** (F16 BR-F16-05). An attach's body names a
  server and a ticket; a lookup by name would file the action under either.
  `test_tiers.py` pins that every `confirm` and `human_only` route declares a
  target and has exactly one path parameter.
  *`test_an_actions_target_is_the_routes_never_a_resource_its_body_names`,
  `test_a_drafts_target_is_the_routes`,
  `test_every_confirm_and_human_only_route_declares_its_target`.*
- **`InfraChanges.reached` refusing a resource outside the scope as
  `infra_not_found`, before anything is sent.** A customer's change route
  takes any server id; a 403 would confirm it exists in another company's
  project, and skipping the check would reboot it.
  *`test_a_customer_cannot_change_another_companys_server_404_like_a_missing_one`,
  `test_a_customers_confirmed_stop_on_another_companys_server_sends_nothing`.*
- **`InfraChanges.attach` refusing a volume and a server in different
  projects.** Staff reach every project and core-api calls the cloud with an
  admin token, so nothing else stops one company's volume landing on another
  company's server.
  *`test_attaching_a_volume_to_another_projects_server_is_refused`.*
- **`InfraChanges.record` telling the requester only when the resource's
  project is in their customer's Keystone domain.** A change names any open
  ticket the person covers; without the check, another company hears of the
  first one's server. *`test_a_change_to_a_resource_the_tickets_company_does_not_own_tells_no_one`.*
- **`InfraChanges.record` catching its audit, note and notice failures, and
  running after the cloud call.** The change is already made; an error there
  must not answer the person as if it failed, and through `applying`'s
  catch-all it would put a confirmed change back to `pending` to be confirmed
  again. *`test_a_failed_note_never_hides_a_change_made`,
  `test_a_change_made_whose_notice_fails_stays_applied_and_is_never_confirmed_again`.*

### Ticket cues (F17 §o, ADR-0048 decision 10)

- **`Cues.handoff_outcome` building its own `InfraScope(everything=False, …)`
  from the reporter's Keystone projects, never `InfraScope.all()`.** The task
  runs with no person behind it, so nothing else stops a ticket that names
  `web-03` from reading another company's server, even when the reporter is
  staff (BR-F17-14). Keystone not answering ends the run `scope_unavailable`
  and never widens it (BR-F17-15). `LogCount.search` keeps the project filter
  from `scoped()` like every other search: Elasticsearch has no other scope.
  *`test_a_name_from_another_companys_project_is_never_linked`,
  `test_every_cue_query_carries_only_the_reporters_projects`,
  `test_keystone_down_links_nothing_and_never_widens`,
  `test_a_log_count_filters_the_callers_projects_and_stays_under_the_cap`.*
- **`Enrichment.link` reading `subject_masked` and `body_masked` only, and
  nothing at all when masking failed.** A name the masker replaced (a host
  inside an email address, `[EMAIL_1]`) must not come back through the cloud's
  inventory, and a mask-failed ticket's stored text can't be trusted to be
  masked (BR-F17-14). *`test_enrichment_reads_the_masked_text_only`,
  `test_a_ticket_whose_masking_failed_names_nothing`.*
- **The picks route's `agent=AgentTier.NONE`, `Cues.pick` reading the resource
  through `Inventory.for_own`, and `linked` taking only the picks the
  reporter's holdings hold.** A pick comes before every name in the cap's order
  (BR-F17-14), so a pick the model sent, or one of another company's resources,
  would point a ticket's cues wherever it named. Only the person's press records
  one (ADR-0046 decision 17: nothing the model sends records a choice), it is
  checked against the person's own Keystone projects when pressed (a forged
  request gets `infra_not_found`, UC-F17-14 4x), and the cue run checks it
  against the reporter's projects again, dropping one it doesn't find there.
  A pick belongs to the turn its press sent (`ResourcePick.turn`, unique with
  the resource), and `ResourcePick.objects.of_ticket` takes, by turn `seq`, only
  the picks on the turns after the conversation's previous hand-off turn (state
  `handed_off`) and up to the ticket's own turn: a `needs_staff` hand-off leaves
  the conversation active, so without the bounds a second ticket would put the
  first problem's resources first and could push its own past
  `cues.max_resources`. The bound is the hand-off turn, not its ticket: most chat
  hand-offs open a ticket only when the person presses "Open a ticket", so a
  bound on opened tickets would move with what was opened, and in what order. Clock time can't stand in for the turn: a
  resource pressed again for a second ticket would keep its first row and time,
  an `ask_helpdesk` ticket (which has an agent turn but no hand-off reason) would
  cut off every earlier pick, and a ticket opened late from an older turn would
  take later, unrelated picks. A pick on an ended conversation is refused with
  `conversation_ended`, a turn outside the conversation with
  `conversation_not_found`, and the chat posts a pick only after its message was
  sent, naming the turn that took it.
  *`test_no_agent_tool_can_record_a_pick`,
  `test_a_pick_of_another_companys_resource_is_refused_and_records_nothing`,
  `test_a_pick_outside_the_reporters_projects_is_dropped`,
  `test_only_the_conversation_that_opened_the_ticket_lends_it_picks`,
  `test_two_tickets_from_one_conversation_each_take_only_their_own_picks`,
  `test_a_resource_pressed_again_for_a_second_ticket_is_that_tickets_pick_too`,
  `test_a_helpdesk_ticket_in_between_takes_no_picks_from_the_next_hand_off`,
  `test_a_ticket_opened_late_from_an_older_turn_takes_no_later_picks`,
  `test_a_hand_off_whose_ticket_was_never_opened_still_bounds_the_next_ticket_s_picks`,
  `test_a_pick_naming_a_turn_of_another_conversation_is_refused`,
  `test_a_pick_on_an_ended_conversation_is_refused`,
  `test_the_cap_keeps_picked_then_named_then_attached`.*
- **The savepoint (`transaction.atomic()`) around the handoff check in
  `Cues.on_status_entered`.** The hook runs inside the move's transaction. A
  query that fails there without a savepoint leaves that transaction aborted,
  so the move fails at its next query even though the `except` caught the
  error, and cues must never undo the move they follow (BR-F17-13).
  *`test_a_failure_queueing_cues_never_fails_the_move`.*
- **`Collector.store` turning an answer cut to `infra.max_result_bytes` into
  a `cut` cue.** A cut answer summarised as `ok` or `empty` reads as complete
  while the peak may sit in the part that was dropped, and nothing fails
  loudly. *`test_an_answer_cut_to_the_result_cap_is_never_shown_complete`.*
- **`function="max_over_time"` on the gauge `Usage`s in `domain/cues.py`
  (CPU, memory, read and write latency), over the cue's step.** A long window
  widens the step, and a plain range query samples a gauge at one instant per
  step, so a spike between two samples vanishes and the cue reads `ok` with a
  lower peak. Rate cues can't take a maximum, so their summaries name the
  steps they averaged over instead.
  *`test_a_spike_between_two_samples_is_still_a_gauge_cues_peak`,
  `test_a_rate_cue_says_the_steps_it_averaged_over`.*
- **`MaskedTexts.of` re-raising `SoftTimeLimitExceeded` before its broad
  `except`, and `Cues.finish` saving `failed` again when the limit interrupts
  its save.** Celery's soft limit is an ordinary `Exception`. Swallowed in
  masking, it withholds the lines and the run ends `done`; landing in the
  save, it leaves the run `running` for good (§o.3 says `failed`).
  *`test_a_run_the_time_limit_stops_is_failed`,
  `test_a_time_limit_while_saving_the_outcome_still_ends_the_run_failed`.*

## ai-engine

- **`spend.carried` wraps what a thread pool runs.** A new thread starts with
  no run to count toward, so without it those Jev requests are silently free.
- **`TriageState` is frozen with `extra="forbid"`.** Without that, an in-place
  mutation is silently discarded. *`tests/test_state.py`.*
- **The `_reject_unknown_keys` adapter in `graph/build/builder.py`.** LangGraph drops unknown
  update keys silently, so a typo'd key would look like it worked.
  *`test_compiler.py::test_update_key_missing_from_the_schema_raises`.*
- **`input_schema=state_schema` pinned in `GraphBuilder.compile`.**
  *`test_state.py::test_node_annotation_does_not_override_the_graph_schema`.*
- **Outcome membership checked by identity (`is`), not `in`** (`BaseNode.produces`). A `StrEnum` from
  another node with the same value compares equal.
  *`test_compiler.py::test_equal_valued_outcome_from_another_enum_raises`.*
- **The triage graph is built with `Cycles.REJECT`, the `GraphBuilder` default.** Every node
  runs at most once per ticket, so a proposal that fails validation reaches a person
  instead of the model again. `Cycles.BOUNDED` is for the F15 agent graph only.
  *`test_build.py::test_the_triage_graph_has_no_cycle`,
  `test_compiler.py::test_the_default_still_rejects_a_cycle_a_limit_bounds`.*
- **`mask_guard` between the injection guard and `draft_answer`.** A
  `mask_failed` or `critical` ticket's text was masked by the regex tier only, so it may
  still hold free-form PII; the guard sends it straight to `emit_signals`,
  and no hosted model (DeepSeek's draft and proposal, Jev, the cross-encoder)
  sees it. Before it, the router's `PII_MASK_FAILED` gate ran only after the
  whole graph, so every such ticket went to DeepSeek and Jev first (found
  2026-11-02 on TKT-2026-001300 to 001302). It sits after `injection` so a
  mask-failed ticket with an injection is still blocked with a security
  alert. *`test_mask_guard.py::test_a_ticket_only_the_regex_tier_masked_reaches_no_model`,
  `::test_a_mask_failed_ticket_with_an_injection_is_still_flagged`,
  `test_build.py::test_safety_critical_routes`.*
- **`_SPOKEN_PASSWORD`'s lookaheads in `patterns.py`.** A critical hit blocks the
  ticket, so "my password is expired" or an instance id after "password for RDS"
  must not count, while "my password is hunter22" must. Dropping the look for a
  digit or an inner symbol blocks ordinary sign-in tickets.
  *`test_masking.py::TestSecretsWithoutAKeyword`.*
- **`CategoryEvalRunService.without_hidden_samples` on both eval-run reads.** A
  run is built from every team's tickets; its samples carry their ids and
  subjects, which `categories:read` alone must not show (ADR-0068).
  *`test_category_eval_runs.py::test_eval_run_samples_show_only_tickets_the_reader_may_read`.*
- **The floor reads Jev's passages' total (ADR-0026).** On the choice scale the
  top-1 drops when a ticket is ambiguous, so a top-1 floor would refuse it.
  `rerank_total` defaults to 0.0 (below the floor).
  *`test_router.py::test_a_total_left_at_its_default_is_below_the_floor`,
  `test_classify_category.py::test_a_split_choice_with_a_high_total_reaches_the_llm`.*
- **Jev's rerank choice gates (ADR-0026).** `rerank_confidence` defaults to 0.0,
  so a run that never reported it shows no page in the agent's search. Jev choosing `none` is below the floor in ai-engine
  and, through `rerank_chose_none`, in the router, so the ticket is counted
  as `retrieval_below_floor`, not `schema_invalid`. A reply missing a
  passage's probability raises instead of scoring 0. Equal probabilities keep
  the cross-encoder's order (a stable sort), the only order among Jev's
  near-zero ranks. *`test_router.py::test_jev_choosing_none_is_retrieval_floor_not_schema_invalid`,
  `test_providers.py::test_a_reply_missing_a_passages_probability_raises`,
  `test_rerank.py::test_equal_jev_scores_keep_the_cross_encoder_order`.*
- **`EmitSignalsNode` reads nothing outside the state.** It runs on every path
  and must not raise; the KB authority is core-api's own read (ADR-0002).
  *`test_emit_signals.py::test_signals_read_nothing_outside_the_state`.*
- **`Candidate` carries no score.** RRF is derived from rank, so nothing may
  threshold on it. *ADR-0005; `graph/nodes/retrieve/fusion.py` docstring.*
- **`RerankNode` sorts by Jev's score before truncating.**
  *`test_rerank.py::test_jev_orders_and_scores_keeping_the_cross_encoder_score`.*
- **Vector search orders by raw `cosine_distance`, not by `1 - distance`.** Only the
  raw form can use the HNSW index. *`test_db_queries.py`.*
- **`đ`/`Đ` special-cased in `LexicalShortlister._tokenize`.** NFD does not
  decompose them. *`tests/test_shortlister_diacritics.py`.*
- **`max_retries=0` and a single `complete()` attempt.** A failed call goes to HITL.
  *`test_llm_client.py::test_a_single_failure_raises_without_retrying`;
  `test_provider_selection.py` tests on "without … sdk retries".*
- **No provider fallback, and an unknown provider name raises at import.** The wrong
  calibration would otherwise look healthy. *`test_provider_selection.py`.*
- **Provider construction opens no socket.** Importing `graph/triage.py` has to work
  without a database. *`test_provider_selection.py::test_building_providers_opens_no_connections`.*
- **`_JSON_OBJECT` response_format on chat clients.** Without it the output turns to
  prose and the HITL rate climbs silently. *Its comment in
  `core/providers/clients.py`.*
- **An embedder or reranker failure raises and never returns empty.** An empty result
  reads as "the KB has nothing" rather than "the provider is down".
  *`test_retrieve.py::test_embedder_failure_propagates_rather_than_returning_empty_candidates`.*
- **`DeepSeekPiiDetector` calls its own chat model, never `ChatClient`.**
  `ChatClient`'s errors quote the model's reply, and NER's reply is the PII.
  *ADR-0019; `test_pii.py::test_deepseek_errors_and_tracebacks_never_carry_the_text_or_reply`.*
- **NER has its own provider setting (`NER_CLIENT_PROVIDER`).** Pointing the
  proposal or the draft at DeepSeek must never send raw ticket text there as a
  side effect. *ADR-0019; `test_pii.py::test_the_proposal_or_draft_on_deepseek_keeps_ner_local`.*
- **Retrieval and the candidate pool raise without a drafted answer.** Falling
  back to the ticket alone would quietly run the weaker pipeline. *ADR-0021
  decision 6; `test_retrieve.py::test_retrieval_without_a_draft_raises_rather_than_retrieving_on_the_ticket`,
  `test_candidate_pool.py::test_the_pool_without_a_draft_raises`.*
- **`AIRunResponse.prompt_version` is `settings.prompt_version`, not the
  request's field.** core-api never sets the field, so its stale default would
  label every run. *`test_main.py::test_a_run_is_labelled_with_the_prompt_that_ran`.*
- **`deepseek_model` refuses to build without `CLOUD_BASE_URL`.** Without a
  base URL the OpenAI SDK sends the key to OpenAI.
  *`test_provider_selection.py::test_deepseek_without_its_key_model_or_url_is_fatal`.*
- **Link expansion joins `kb_articles.is_active` on the target.** Dropped, it
  sends retired pages to the cross-encoder and nothing fails. *ADR-0018;
  `test_links.py::test_reads_one_source_active_targets_ranked_by_score_per_seed`.*
- **The entity-graph build fails whole, never partly.** A failed section
  exports nothing (a graph missing pages would look complete); a reply over
  the policy's bounds fails its section rather than being cut; an unusable
  reply is asked once more of the retry model, since temperature 0 replays
  the same broken reply. *`test_entity_graph_build.py::test_a_failed_section_exports_nothing_and_a_rerun_asks_only_for_it`,
  `::test_a_reply_over_the_pair_limit_fails_rather_than_being_cut`,
  `::test_an_unusable_reply_is_asked_once_more_of_the_retry_model`.*
- **The entity-graph build strips link targets and resolves against every KB
  page.** A URL in the prompt would copy the authored links instead of reading
  the prose; resolving a sample against itself drops real pointers.
  *`test_entity_graph_build.py::test_the_model_never_sees_a_link_target`,
  `::test_a_sampled_page_can_point_to_a_page_outside_the_sample`.*
- **The path-traversal check in `core/prompts` (`check_version`).**
  *`test_infer.py::test_invalid_prompt_version_is_rejected`.*
- **Only the tables `ai_engine_ro` is granted are declared in `core/db/tables.py`,
  and only the offline entity-graph build writes.** *ADR-0004, ADR-0025;
  `tests/test_db_tables.py`.*
- **`choose_action` re-asks an invalid reply once, inside the step, with a
  sentence code wrote.** A hosted model without schema-constrained output
  (DeepSeek) sometimes drops the `call_tool` envelope or answers with only
  whitespace (`BlankReplyError`, a subclass of `AllLLMDownError` so triage
  still reads it as `all_llm_down`); ending the turn on that
  sends a good request to a person. The re-ask comes before any tool call, so
  no call is repeated; it counts against `max_steps` and `max_model_tokens`,
  so a turn with no room left hands off without it; a second invalid reply
  still hands off `agent_schema_invalid` (ADR-0046 #12, amended 2026-11-26).
  *`test_agent_graph.py::test_the_flattened_envelope_is_asked_again_and_the_tool_runs`,
  `::test_an_invalid_action_hands_off_with_no_call`, `::test_no_retry_when_no_step_is_left`,
  `::test_no_retry_when_the_token_budget_is_spent`, `::test_a_retry_never_repeats_a_tool_call`,
  `::test_a_blank_reply_is_asked_again_and_the_tool_runs`;
  `test_provider_selection.py::test_a_blank_reply_is_still_an_all_llm_down_error_for_triage`.*
- **Refs issued only by `projection.ref` on a 2xx result, and `choose_action`
  resolving `proposed_choices` from `state.refs` alone.** A ref the turn
  never issued makes the reply invalid; resolving any other way lets the
  model put an item on a button that no call of the person's returned
  (BR-F15-21). The ref map lives in `Context.refs` and `AgentState.refs`,
  never in a prompt, a step or a log.
  *`test_agent_graph.py::test_a_choice_the_turn_never_issued_is_refused`,
  `::test_refs_never_reach_a_prompt_step_or_log`.*
- **A ref's label built from the person's own fields only** (their own
  ticket's subject, a staff ticket's public id, a review item's ticket and
  queue, a page's title). A label from an `untrusted_text` field would put
  someone else's words on a button whose press is sent as the person's own
  message. *`test_agent_graph.py::test_a_choice_label_never_carries_someone_else_s_text`.*
- **`_SCHEMAS["console"]` holding no `HandOff`.** Staff are told in a reply
  (BR-F15-23); a console `hand_off` is an invalid reply, asked again once.
  *`test_agent_graph.py::test_console_surface_has_no_hand_off`,
  `::test_the_console_is_never_offered_the_hand_off_shape`.*
- **`choose_action` ending a `hand_off` chosen after `result_flagged` as
  `INJECTION_IN_RESULT`, through `hand_off`, not `finish`.** A hand-off
  opens a ticket that carries the model's summary to staff; after a result
  tripped the screen that summary may be the injected text's (BR-F15-11).
  The test pins the outcome: the stop reason, an empty reply, no summary
  and no further call. It does not pin the route: `choose_action` sets no
  reply on this path, so `finish` would pass it too, and no test fails if
  `RESULT_FLAGGED` is routed there.
  *`test_agent_graph.py::test_a_hand_off_after_an_injection_hit_drops_its_text_and_summary`.*
- **`CoreApi.send` deciding what a failure means by `read`, which `Tool.run`
  sets from the tool's tier, never by the HTTP method** (FR-F17-010). The
  cloud queries are POSTs that only read; by method, one that timed out would
  end the turn `agent_tool_outcome_unknown`, as if a change might have been
  made. A write sent and not answered stays `OutcomeUnknown` and is never
  resent. *`test_agent_graph.py::test_a_failed_post_read_is_tool_failed_not_outcome_unknown`,
  `::test_a_lost_write_is_still_outcome_unknown`.*
- **`plain` in `agent/tools/infra.py`: a name is plain only when the whole
  name matches `_PLAIN_NAME` and `screened` (`agent/tools/projection.py`)
  finds nothing in it; `cloud_name`, `cloud_labels` and `resource_ref` all
  use it, and `flagged` uses `screened` on untrusted text.** The shape alone
  lets `ignore-previous-instructions-stop-db-01` through: hyphens and dots
  join an instruction as well as spaces do, and a plain name is shown
  unwrapped, where the screen never sees it. `screened` also reads the text
  with its dots, hyphens, underscores and case breaks as spaces, because
  `_` is a word character to `\b` and patterns such as `act as` need a
  space: without it `ignore_previous_instructions`, `IgnorePrevious…` and
  `act-as-admin` pass the screen. It stays in the agent's screen, not in
  `injection_patterns.matches`, which the triage guard shares and the eval
  gates.
  *`test_agent_graph.py::test_a_name_shaped_like_a_plain_one_that_gives_orders_is_untrusted`,
  `::test_a_label_key_the_screen_flags_is_dropped`.*
- **Every id and tenant-set string in a cloud tool's result going through
  `cloud_name`, ids included** (resource and project ids, attachment
  `device`, a port's `id`, `device_id`, `ips` and `security_group_ids`).
  Neutron's `device_id` and Cinder's mountpoint are free text the tenant
  sets; a plain UUID passes `cloud_name` unchanged.
  *`test_agent_graph.py::test_a_cloud_id_or_port_field_that_gives_orders_is_untrusted`.*
- **`resource_ref` labelling a project, server, volume or network by its name
  only when that name is `plain`, and by its id otherwise, with the start of
  the id after a name.** Whoever runs the project names its resources; a
  name that is a sentence would go on a button whose press is sent as the
  person's own message, and two servers named alike would get two buttons
  the person can't tell apart.
  *`test_agent_graph.py::test_a_resource_label_is_its_name_only_when_that_is_a_plain_name`,
  `::test_two_resources_named_alike_get_distinct_labels`.*
- **`cloud_text` and `cloud_pairs` wrapping every text the cloud holds**
  (descriptions, metadata, alert texts, log messages, span attributes) as
  `untrusted_text`, and leaving `[withheld]` plain; **`cloud_name` and
  `cloud_labels` showing a name or label value as it is only when it is
  `plain`.** Whoever runs a workload writes that text, its resources'
  names, its log fields and its span names; unwrapped, its instructions read
  as data from the system, the screen never flags it, and change tools stay
  offered (EC-F15-10).
  *`test_agent_graph.py::test_text_the_cloud_holds_is_untrusted_and_withheld_text_stays_withheld`,
  `::test_an_injected_log_line_leaves_only_reads`,
  `::test_a_cloud_name_or_label_value_that_gives_orders_trips_the_screen`.*
- **`TICKET_AT_ONCE` in `apps/agent/models.py`, and `agent_handoff` in
  `waits_for_requester`.** Every other hand-off opens its ticket only on the
  employee's click; a mask-failed or critical-PII turn must reach a person
  (and its security alert must name a ticket) whether or not the employee
  clicks. A hand-off ticket is never held, because the click was the
  employee's request; holding it would need a second click.
  *`test_a_message_whose_masking_failed_reaches_no_model_and_hands_off`,
  `test_an_agent_handoff_ticket_never_waits_whatever_its_decision`,
  `test_a_live_handoff_ticket_is_never_held_for_the_employee`.*

### The category and its extra tags (ADR-0080)

- **The category comes from the choice question, never from the yes/no tag scores** (`ticket_tags`, `Router.matched_tags`).
  Each yes/no question sees one category, so neighbours all say yes: right 55% of the time against 90%, and nothing fails.
  *`test_a_higher_tag_score_never_replaces_the_choice`, `test_the_category_is_jevs_choice_not_the_highest_score`.*

### Entity graph as a KB feature (F11, ADR-0037)

- **`ArticleIndexer.ingest` marking `entity_graph` edges stale instead of
  deleting them.** Deleting drops the page out of link expansion until a
  manual build; an old pointer to a live fix page is better than none.
  *`test_ingest_marks_edges_stale_not_deleted`.*
- **`upsert_from_source` passing `graph_rebuild=None`.** A snapshot load
  would otherwise file one request per page, and the next `--pending` run
  re-extracts the whole KB through DeepSeek.
  *`test_a_snapshot_reload_files_no_rebuild_request`.*
- **The link query dropping every overridden pair from the built edges.**
  Without it an `add` over a built edge takes two of the seed's slots, and a
  `hide` is ignored. Overrides live in their own table, which no build
  writes, so they outlive rebuilds. *`test_an_overridden_pair_is_never_read_from_the_built_edges`,
  `test_hide_override_survives_rebuild`, `test_add_override_ranks_first`.*
- **`--pending` closing its requests in the same `db.write` as the edges.**
  Closed separately, a failure between the two leaves new edges with an
  open request (rebuilt again) or a `done` request with old edges.
  *`test_pending_rebuilds_only_requested_pages_and_closes_them`.*
- **Graph health counting only runs that report `origin`.** Older runs have
  none; counting them as fused understates the expansion share.
  *`test_the_expansion_share_counts_only_runs_that_report_origins`.*
- **A build writes `entity_graph_resolutions.jsonl` after the database.**
  The next build finds moved pointers by comparing with it; written first, a
  failed write would lose the move and leave the old edge until a full build.

### Runbook executors (F12, ADR-0038)

- **`Runbooks.start` returning None for any row past `queued`, under the row
  lock.** Celery may deliver a task twice; without it a grant or a restart
  runs twice. *`test_a_row_past_queued_is_never_sent_again`,
  `test_timeout_after_send_is_unknown_not_retried`.*
- **`Runbooks.why_not_runnable`, the worker's second look at ADR-0006 and the
  catalog.** A row queued by any other path, a decision deleted after the
  execute, or a catalog change after it (live at once since ADR-0043) would
  otherwise reach Keycloak.
  *`test_the_worker_refuses_a_run_whose_approval_disappeared`,
  `test_a_catalog_change_after_approval_stops_the_run`.*
- **`KeycloakAdmin.change` and `N8nExecutor.run` telling "never sent"
  (`failed`) from "sent, no answer" (`unknown`).** `OutboundNoAnswer` is the
  outbound client's half of it: a read timeout used to look like a connect
  failure, and a `failed` grant invites a person to grant again.
  *`test_an_unreachable_keycloak_is_failed`,
  `test_timeout_after_send_is_unknown_not_retried`,
  `test_n8n_without_an_answer_is_unknown`.*
- **The reporter rule checked on the approver's payload, not the draft's.**
  The LLM's target is a suggestion; the approver's edit is what runs, so
  that is what the rule must see. *`test_reset_targets_only_the_reporter`,
  `test_what_runs_is_what_the_approver_saw`.*
- **`ITSM_GRANTABLE_GROUP_PREFIXES` checked at the catalog and again at
  execute.** A runbook that could grant any group would let an approved
  ticket put someone in a group another system reads as rights. *`test_a_group_carrying_rights_is_never_grantable`.*
- **Catalog changes held in `pending_change`.** Writing them to the live
  fields would let a workflow admin change what an approved runbook does
  without a manager. *`test_a_catalog_change_needs_a_manager`.*

## Ticket ownership (ADR-0064, ADR-0065)

- **The security exclusion in `TicketManager.work_of`.** A blocked ticket has a team, so without it
  the team's members would be offered a ticket security holds.
  *`test_work_hides_a_security_ticket_from_everyone_else`.*
- **`by_urgency` sorting on the open clock, not `sla_due_at`.** That column mirrors the resolution
  clock only, so a late first reply would sort below tickets that look less late.
  *`test_open_work_is_ordered_by_deadline_then_priority_then_age`.*

## Runbook plans (ADR-0079)

- **An unknown belief satisfies no predicate** (`Predicate.holds`). Without it `ne danger` or `not_in`
  would hold on a cue that could not be read, and a plan would act on what nobody saw.
  *`test_an_unknown_belief_satisfies_no_predicate`, `test_an_unread_health_cue_starts_nothing`.*
- **The safety guards live in `selection.guard`, not in plan rows.** The loop prunes predicates that
  change few historical tickets; a guard against a rare case (a mass incident, a recent run) would
  be pruned for having no effect. *`test_a_failed_guard_selects_nothing_even_in_shadow`.*
- **`may_act_on` holds the fault, host and link-source checks, not plan contexts.** As predicates the loop pruned
  them whenever history held too few such cases, and an approved plan would have started a faulted server, or one
  the ticket never mentioned. Replay uses the same function, so a score never counts a fire live would refuse.
  *`test_evidence_that_never_starts_a_server`, `test_a_safety_cue_nobody_could_read_starts_nothing`.*
- **`Intentions.record` locks the resource and reads recent runs again.** The guards read them before the row
  exists, so two tickets handed off together would both start the server.
  *`test_two_tickets_overlapping_on_one_server_start_it_once`.*
- **Approval needs `min_counterexamples`, and turning live needs shadow picks that matched staff.** Without the
  first an empty context replays at precision 1.0; without the second a plan that did nothing, or the wrong thing,
  for 14 days turns live. *`test_a_history_where_starting_was_never_wrong_approves_nothing`,
  `test_one_wrong_shadow_pick_keeps_a_plan_from_turning_live`.*
- **Two applicable picks select none** (`select`). Choosing one would tie-break on order, which no
  person approved. *`test_two_applicable_plans_select_none`, `test_two_stopped_servers_start_neither`.*
- **The intention row is written before the change is sent**, unique per run, plan and resource. Sending
  first would let a retried task send twice. *`test_the_same_run_considered_twice_sends_once`.*
- **Only `cleared` reaches the goal** (`Intentions.judge`). `unknown` means the re-read failed, not
  that the server runs. *`test_an_unknown_recheck_is_not_success`.*
- **The holdout is replayed once per version** (`uq_plan_holdout_once`). Re-reading it after each edit
  turns it into a validation set the author tunes against. A false
  fire found there also stays with the same conditions saved as a new version (`Plans.refuted`).
  *`test_the_holdout_is_replayed_once_per_version`,
  `test_the_same_conditions_do_not_get_a_second_holdout_read_after_a_false_fire`.*
- **The drafter sees training cases, right and wrong, as beliefs only.** Without the correct starts it
  refuses a trait they share with the false fires, and the plan never fires (2026-12-22 (2), `evals/HISTORY.md`). Validation or holdout cases in its prompt would
  make the gates measure memory; ticket text would send masked customer words to a model for no use.
  *`test_the_drafter_sees_only_training_cases_and_no_ticket`.*
- **History counts a start as the fix only from a person, or from a live plan whose goal check read
  `cleared` and that no person changed again** (`History.started`), and replay still needs the ticket never reopened. Counting a plan's
  bare `system` start, or one whose goal was not reached, would let a plan's fires label themselves
  correct; dropping verified successes instead would leave a later version too few true fires to clear
  `min_true_fires`, so no version after the first live one could be approved (the owner's choice,
  2026-12-18). *`test_a_plan_s_own_start_is_not_what_staff_did`,
  `test_a_live_plan_s_unverified_start_is_not_the_fix`, `test_a_plan_s_start_a_person_undid_is_a_false_fire`,
  `test_a_stricter_version_is_approved_on_the_live_version_s_verified_fixes`.*
- **A plan re-checks the person who turned it live before each act** (`Intentions.refusal`). A plan
  outlives its approver; acting as someone deactivated or without `infra:operate` would change a
  cloud they could not. *`test_a_plan_whose_person_was_deactivated_sends_nothing`.*
- **Intentions move only from the state they were read in** (`Intentions.move`). The sweep and the
  re-check can judge one intention at once; an unconditional save would tell a person twice, or undo
  a success. *`test_a_judged_intention_is_not_judged_again_by_the_sweep`.*
- **A plan that needs a person raises `plan.needs_person`, not `runbook.finished`.** The latter goes only
  to the assignee, and an unassigned ticket's failure would tell nobody; `plan.needs_person` also reaches
  the team lead and the person who turned the plan live, who always exists.
  *`test_a_failed_plan_on_an_unassigned_ticket_reaches_the_person_who_turned_it_live`.*
- **The loop prunes predicates below `plans.min_predicate_impact`** (`PlanLoops.prune`), the floor approval
  holds every predicate to. Without it a context that replays perfectly but carries one idle predicate can
  never be approved, and the loop stops at `no_gain` without drafting the fix.
  *`test_the_loop_prunes_a_predicate_that_changes_too_few_cases`.*
- **A ticket whose server was started without the plan's runbook is dropped, not scored** (`History.started` answers `None`,
  `SentChange.is_start_outside`). An empty set there would read as "nobody started it": every start from the cloud page, by staff,
  the customer or for another ticket, would teach that starting was wrong and refuse good plans.
  *`test_a_start_from_the_cloud_page_leaves_the_ticket_out`, `test_a_customer_s_own_start_while_the_ticket_is_open_leaves_it_out`.*
- **A plan acts only on the cues of a ticket's first hand-off** (`CueRunQuerySet.of_first_handoff`, `Guards.first_handoff`). It is
  judged by the ticket's transfers, not by its cue runs: with `ticket_cues` off at the first hand-off there is no run, and the
  second would pass for the first. `History.cases` reads the same runs, so a replay scores what a live plan would have seen.
  *`test_a_second_hand_off_starts_nothing`, `test_replay_reads_the_first_hand_off_as_a_live_plan_does`.*
- **The chat's ticket form passes what was typed** (`onOpenTicket(id, sent)` in `services/chat/app/page.tsx`).
  Dropping `sent` type-checks and still opens a ticket, with the person's edits silently gone.
- **`Plan.covered` holds a plan to values it was approved on** (`is_covered`). The holdout cannot refuse a danger
  history never showed; without coverage the plan acts on it. *`apps/plans/tests/test_safety.py`, `test_plan_loop.py`.*
- **`Context.last_power_change` says whether the log was read far enough back.** The audit log answers at most 100 events of
  every kind, so a long log can hide a stop. Read as "none", a plan starts a server its owner turned off (ADR-0083).
  *`test_a_log_too_long_to_show_a_power_change_is_not_read_as_none`.*
- **`None` and `unknown` differ for an on-demand verdict** (`beliefs._on_demand`, `coverage.kind_of`): nobody asked for the
  cue, or it could not be read. Merge them and a failed security read counts as no problem, and a live plan starts the server.
  *`test_a_security_check_that_failed_starts_nothing`.*
- **`by_hand` and `lint(drafted=True)`** (`beliefs.py`, `predicates.py`, ADR-0081) keep the drafter from typing a limit or naming
  a fact it was never evaluated on. A person's lint accepts both, so without the flag a draft passes unseen.
  *`test_a_drafted_context_holds_no_typed_limit_and_no_by_hand_belief`.*
- **`PlanLoops.prune` removes one condition at a time.** Two that say the same each change nothing while the other is there;
  removed together, a person's limit is gone. *`test_of_two_conditions_that_say_the_same_one_is_kept`.*
- **`Plans.known_false_fires` refuses on training tickets too.** A rare danger can fall only in training, and the
  holdout then reads clean. *`apps/plans/tests/test_plans.py`.*
- **A plan that stopped itself starts its shadow period over** (`Plans.pause_if_failing`, `shadow_started_at`; `shadow_on_real_closed_tickets`
  reads only picks since then). Keep the old picks and it is ready to turn live the moment it stopped.
  *`test_a_plan_that_stopped_itself_proves_itself_again_from_the_start`.*
- **Only a test with no false fire may be run again** (`Plans.lacks_tickets`), and `Plans.preview` leaves the holdout out.
  Either way in, edits get tuned to the final test. *`apps/plans/tests/test_upkeep.py`.*
- **`runbook_auto` gates only the live act.** Gating shadow with it would let a plan turn live
  after a shadow period in which nothing was watched.
  *`test_the_flag_off_still_watches_shadow_plans`.*
- **A plan's ticket notes start with `AUTOMATIC_FIX`** (core-api `apps/infra/domain/changes.py`), and the console's
  `isAutomaticFix` (`components/ticket/Activity.tsx`) matches the same words. Change one alone and a failed automatic
  start is folded into "N automatic updates" again. *`test_a_plan_s_note_names_the_server_and_what_to_do_next`.*
