"use client";

// The fields and message sent with a move: their values, their errors, and the move request.

import { useState } from "react";
import { ApiError, api } from "@/lib/api";
import { clearDrafts, useDraft } from "@/lib/drafts";
import type { TicketField, TicketLifecycle, TicketMove } from "@/lib/lifecycle";
import { type FieldDraft, fromDraft, toDraft } from "@/components/TicketFieldInput";

const REFUSAL: Record<string, string> = {
  version_conflict: "Someone changed this ticket just now. The page has the newest version; check it and try again.",
  ticket_in_review: "This ticket is in review. Decide the review first.",
  move_not_done: "This move has steps to finish first. Send the message once it is done.",
  ticket_in_triage: "The system is still sorting this ticket. Try again in a moment.",
  ticket_transforming: "Another move is still running on this ticket. Try again in a moment.",
  transition_not_allowed: "The workflow no longer allows this move. The page has the newest version.",
};

// A refusal after which the page's copy of the ticket is out of date.
const OUTDATED = new Set(["version_conflict", "ticket_in_review", "transition_not_allowed", "ticket_transforming"]);

/** Where a move's unsent text is kept. */
export function moveDraft(publicId: string, move: TicketMove): string {
  return `${publicId}:move:${move.status.id}:`;
}

export interface MoveForm {
  draft: Record<string, FieldDraft>;
  set: (id: string, next: FieldDraft) => void;
  errors: Record<string, string>;
  error: string | null;
  saving: boolean;
  /** Sends the move: whether it is done, waits for an action to finish, or its message is held; null when refused. */
  send: (reply: string, replyDraftId?: string | null) => Promise<"moved" | "waiting" | "held" | null>;
}

export function useMoveForm(
  publicId: string,
  lifecycle: TicketLifecycle,
  move: TicketMove,
  fields: TicketField[],
  onOutdated: () => void,
): MoveForm {
  const valueById = Object.fromEntries(lifecycle.field_values.map((v) => [v.field_id, v.value]));
  // Only the fields the person changed.
  const [edits, setEdits] = useDraft<Record<string, FieldDraft>>(`${moveDraft(publicId, move)}fields`, {});
  const draft = Object.fromEntries(fields.map((f) => [f.id, edits[f.id] ?? toDraft(f, valueById[f.id])]));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const send = async (reply: string, replyDraftId: string | null = null) => {
    if (saving) return null;
    const missing: Record<string, string> = {};
    for (const f of fields) {
      const rules = move.needs.filter((n) => n.field_id === f.id).map((n) => n.rule);
      if (rules.includes("must_be_checked") && draft[f.id] !== true) missing[f.id] = "Tick this to go on.";
      else if (rules.includes("required") && fromDraft(f, draft[f.id]) === null) missing[f.id] = "Fill this in to go on.";
    }
    setErrors(missing);
    setError(null);
    const first = fields.find((f) => missing[f.id]);
    if (first) {
      document.getElementById(`cf-${first.id}`)?.focus();
      return null;
    }
    const values: Record<string, unknown> = {};
    for (const f of fields)
      if (draft[f.id] !== toDraft(f, valueById[f.id])) values[f.id] = fromDraft(f, draft[f.id]);
    setSaving(true);
    try {
      const res = await api.post<{ waiting_transform: boolean }>(`/api/lifecycle/tickets/${publicId}/move`, {
        status_id: move.status.id,
        expected_version: lifecycle.version,
        values,
        reply: reply.trim(),
        reply_draft_id: reply.trim() ? replyDraftId : null,
      });
      clearDrafts(moveDraft(publicId, move));
      return res.waiting_transform ? "waiting" : "moved";
    } catch (err) {
      if (!(err instanceof ApiError)) {
        setError("The move didn't go through. Try again.");
        return null;
      }
      if (err.code === "reply_held") {
        clearDrafts(moveDraft(publicId, move));
        return "held";
      }
      if (err.code === "rule_violation" && Array.isArray(err.details)) {
        const broken = err.details as { field_id: string; message: string }[];
        const named = broken.filter((b) => fields.some((f) => f.id === b.field_id));
        setErrors(Object.fromEntries(named.map((b) => [b.field_id, b.message])));
        const other = broken.filter((b) => !named.includes(b));
        if (other.length) setError(other.map((b) => b.message).join(". "));
        return null;
      }
      setError((err.code && REFUSAL[err.code]) || err.message);
      if (err.code && OUTDATED.has(err.code)) onOutdated();
      return null;
    } finally {
      setSaving(false);
    }
  };

  return {
    draft,
    set: (id, next) => {
      setEdits((d) => ({ ...d, [id]: next }));
      setErrors((e) => ({ ...e, [id]: "" }));
    },
    errors,
    error,
    saving,
    send,
  };
}

/** Why a move with nothing to fill in was refused, in words. */
export function moveRefusal(err: unknown): string {
  if (!(err instanceof ApiError)) return "The move didn't go through. Try again.";
  return (err.code && REFUSAL[err.code]) || err.message;
}
