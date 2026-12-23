"use client";

// The Draft button under a public reply box: the sources it may read, and the draft that fills the box (F22).

import { useState } from "react";
import { Sparkles } from "lucide-react";
import { ApiError, api } from "@/lib/api";
import { useDraft } from "@/lib/drafts";
import type { ReplyDraftIn, ReplyDraftOut } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";

type Source = NonNullable<ReplyDraftIn["sources"]>[number];

const SOURCES: { key: Source; label: string }[] = [
  { key: "kb", label: "Knowledge base" },
  { key: "cues", label: "Cloud cues" },
  { key: "similar", label: "Similar tickets" },
];

const FAILURE: Record<string, string> = {
  reply_draft_unavailable: "The AI service couldn't be reached, so no draft was written.",
  reply_draft_model_failed: "The model didn't write a draft that could be read.",
  reply_draft_unsupported: "Nothing in the draft could be grounded in the thread or the sources you ticked.",
};

const REFUSAL: Record<string, string> = {
  reply_draft_rate_limited: "You've drafted on this ticket a lot this hour. Write this one by hand or try later.",
  ticket_in_review: "The ticket is still in review.",
  ticket_in_triage: "The ticket is still with triage.",
};

const NOTE: Record<string, string> = {
  none_found: "nothing relevant found",
  kb_unavailable: "search unavailable",
  kb_refused: "search refused the ticket's text",
  no_cues: "no cues on this ticket",
  no_embedding: "this ticket can't be compared yet",
  search_failed: "search failed",
  off: "turned off",
};

const SOURCE_NAME: Record<string, string> = { kb: "Knowledge base", cues: "Cloud cues", similar: "Similar tickets" };

export default function ReplyDraftControls({
  publicId,
  target,
  text,
  offered,
  disabled = false,
  onDraft,
}: {
  publicId: string;
  target: ReplyDraftIn["target"];
  // What is in the box now, and the draft text last put there.
  text: string;
  offered: string;
  disabled?: boolean;
  onDraft: (text: string, draftId: string) => void;
}) {
  const [sources, setSources] = useDraft<Source[]>("reply-draft:sources", []);
  const [writing, setWriting] = useState(false);
  const [off, setOff] = useState(false);
  const [result, setResult] = useState<ReplyDraftOut | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  if (off) return null;

  const toggle = (key: Source, on: boolean) =>
    setSources((prev) => (on ? [...prev.filter((s) => s !== key), key] : prev.filter((s) => s !== key)));

  const draft = async () => {
    if (text.trim() && text !== offered && !window.confirm("Replace what you've written with a new draft?")) return;
    setWriting(true);
    setRefusal(null);
    try {
      const body: ReplyDraftIn = { target, sources };
      const out = await api.post<ReplyDraftOut>(`/api/tickets/${encodeURIComponent(publicId)}/reply-drafts`, body);
      setResult(out);
      if (out.state === "ready") onDraft(out.text, out.id);
    } catch (err) {
      if (err instanceof ApiError && err.code === "reply_draft_off") setOff(true);
      else setRefusal(err instanceof ApiError ? (err.code && REFUSAL[err.code]) || err.message : "That didn't go through. Try again.");
    } finally {
      setWriting(false);
    }
  };

  const notes = (result?.sources ?? []).filter((s) => s.read === 0 && s.code);
  return (
    <div className="flex flex-col gap-1.5 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" size="sm" variant="outline" disabled={disabled || writing} onClick={() => void draft()}>
          <Sparkles aria-hidden className="size-4" />
          {writing ? "Drafting…" : "Draft"}
        </Button>
        <span className="text-xs text-muted-foreground">Also read:</span>
        {SOURCES.map((s) => (
          <label key={s.key} className="flex items-center gap-1.5 text-xs">
            <Checkbox checked={sources.includes(s.key)} disabled={writing} onCheckedChange={(on) => toggle(s.key, on === true)} />
            {s.label}
          </label>
        ))}
      </div>
      {result?.state === "ready" && (
        <p className="text-xs text-muted-foreground">
          An AI draft: check every line before you send it. It is never sent by itself.
          {result.withheld_count > 0 && (
            <span>{` ${result.withheld_count} item(s) were left out because they looked like instructions.`}</span>
          )}
        </p>
      )}
      {notes.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Not read: {notes.map((n) => `${SOURCE_NAME[n.source] ?? n.source} (${NOTE[n.code] ?? n.code})`).join(", ")}.
        </p>
      )}
      {result?.state === "failed" && (
        <p role="status" className="text-xs text-danger">
          {FAILURE[result.failure_code] ?? result.failure_code} Write the reply by hand.
        </p>
      )}
      {refusal && (
        <p role="alert" className="text-xs text-danger">
          {refusal}
        </p>
      )}
    </div>
  );
}
