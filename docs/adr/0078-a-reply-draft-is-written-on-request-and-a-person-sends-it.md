# ADR-0078: A reply draft is written on request and a person sends it

**Status:** Accepted (2026-12-11; the owner chose the design the same day, F22 §k); built 2026-12-11.
**Date:** 2026-12-11
**Amends:** ADR-0076 decision 1 ("no `proposed_*` field reads them"): a reply draft may read similar tickets when
the resolver ticks them.
**Builds on:** ADR-0001 (the LLM proposes, code decides), ADR-0012 (ai-engine is the only model client),
ADR-0051 (flags on by default), ADR-0053 (authorized pages above Jev's bar), ADR-0060 (triage never answers),
ADR-0068 (who reads a ticket), ADR-0073 and ADR-0077 (drafts and briefs written when a person asks)
**Touches:** core-api `apps/tickets` (`domain/reply_draft.py`, `services/reply_drafts.py`, `ticket_reply_drafts`,
`comments.by_staff`), `/api/tickets/{public_id}/reply-drafts`, `AIEngineClient.reply_draft`,
`FlagBranch.REPLY_DRAFTING`, `thresholds.yaml` `reply_draft:`; ai-engine `POST /v1/tickets/reply-draft`,
`ReplyDrafter`, `reply_draft.v1`, `REPLY_DRAFT_*`; admin-console reply box and `ResolvePanel`
**Spec:** [F22](../requirements/phase-2/06-F22-reply-drafting.md)

## Context

ADR-0060 took answering away from triage: a model never replies to a requester on its own. After handoff a
resolver still writes every reply by hand, and the replies that cost most are the ones that must both say what is
known and ask for what is missing. A model can draft that text, but this is the first place where model-written
words are meant to reach the requester, so the boundary has to be explicit: what the model may read, what code
keeps, and that a person, not code, sends.

## Decision

1. **On request, sent by a person.** A draft is written only when a person presses Draft on the public reply box
   or the resolve message, and only fills that box. No route, task, event rule or agent tool sends a draft or
   writes one without a press.
2. **The resolver chooses the sources.** The ticket's masked thread is always read. Authorized KB passages above
   `retrieval.min_rerank_confidence`, the ticket's cues and F20's similar tickets are read only when ticked, and
   the similar tickets only as their masked resolution text and outcome, only those the resolver may read. This
   amends ADR-0076: similar tickets reach a model here, by a person's choice, and never before handoff or in
   routing.
3. **Statements and questions.** The model returns statements that cite input refs and questions for the context
   the ticket lacks. Code keeps a statement only if every ref it cites was sent and not withheld; every kept line
   passes the length caps and the regex tier of masking. Nothing kept is a failure (`reply_draft_unsupported`).
4. **Untrusted input is withheld.** Each item goes through the agent's injection screen before the model sees it.
5. **Shown, never used.** No router input, signal, triage prompt, workflow or SLA rule reads a draft; an import
   test enforces it. LLM fields are `proposed_statements` and `proposed_questions`.
6. **Measured by what was sent.** The sent comment links back to its draft once; code stores the normalised edit
   distance between offered and sent text. Reopens and ratings are read through the link.
7. **Behind a flag, on by default** (`reply_drafting`, ADR-0051).

## Consequences

- One model call per press; a KB search runs only when KB is ticked.
- Cite-or-drop catches a statement pointing at nothing, not one that misreads what it cites, nor a wrong
  question. The edit distance and the eval measure that; neither gates anything yet.
- Masked text from another ticket can appear in a draft the resolver sends. It is text the resolver could already
  read on the Solved before tab; the resolver edits before sending.
- `reply_draft.v1` is eval-gated like every prompt; no eval has run on it.

## Alternatives considered

- **Thread only.** Safest, but the draft could only restate or ask; the owner wanted the resolver to choose.
- **Fixed sources chosen by code.** Fewer clicks, but the resolver loses the say over whether other tickets or
  cloud readings go into words the requester will read.
- **Cite every sentence.** Questions cite nothing by nature; forcing a cite would drop them.
- **A Good / Wrong press.** Cheaper to build, but the sent text already says how good the draft was.
- **Auto-send above a confidence bar.** Rejected by ADR-0060 and ADR-0003: no model confidence decides anything.
