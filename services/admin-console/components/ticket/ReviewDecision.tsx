"use client";

// A reviewer's answer on an ordinary review: whether the suggested type is right. The time spent is
// counted from when the form opens (spec §12.4).

import { useRef, useState } from "react";
import { useDraft } from "@/lib/drafts";
import { useTags } from "@/lib/tags";
import { TagSelect } from "@/components/TagSelect";
import type { ReviewDecisionPayload } from "@/components/ReviewForm";
import { Button } from "@/components/ui/button";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Textarea } from "@/components/ui/textarea";

type Answer = "yes" | "no";

export default function ReviewDecision({
  category,
  tags: ticketTagsProp,
  fromAi,
  retired,
  draftKey,
  submitting,
  initial = {},
  onSubmit,
}: {
  // The primary tag the ticket is shown under, if any, and whether the AI chose it.
  category: string | null;
  tags?: string[];
  fromAi: boolean;
  // The AI's choice when it is no longer a tag.
  retired: string | null;
  // Where the unsent answers are kept.
  draftKey: string;
  submitting: boolean;
  // A draft's answers to start from (F15); the person may change any of them.
  initial?: Partial<ReviewDecisionPayload>;
  onSubmit: (payload: ReviewDecisionPayload) => void;
}) {
  const startedAt = useRef(Date.now());
  const { tags: allTags } = useTags();
  const [answer, setAnswer] = useDraft<Answer | null>(
    `${draftKey}answer`,
    initial.category_verdict === "correct" ? "yes" : initial.category_verdict === "wrong" ? "no" : null,
  );
  const initialCorrectedTags =
    initial.corrected_tags && initial.corrected_tags.length > 0
      ? initial.corrected_tags
      : initial.corrected_category
        ? [initial.corrected_category]
        : [];
  const [correctedTags, setCorrectedTags] = useDraft<string[]>(
    `${draftKey}tags`,
    initialCorrectedTags,
  );
  const [why, setWhy] = useDraft(`${draftKey}why`, initial.override_reason ?? "");
  const [error, setError] = useState<string | null>(null);
  const currentTags =
    ticketTagsProp && ticketTagsProp.length > 0 ? ticketTagsProp : category ? [category] : [];
  const labelOf = (slug: string | null) => allTags.find((c) => c.slug === slug)?.name ?? slug;
  const currentNames = currentTags.map((s) => labelOf(s)).filter(Boolean).join(", ");

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (category && !answer) return setError("Choose yes or no.");
    const changes = !category || answer === "no";
    if (changes && correctedTags.length === 0) return setError("Choose at least one tag.");
    if (
      answer === "no" &&
      correctedTags.length === currentTags.length &&
      correctedTags.every((t, i) => t === currentTags[i])
    ) {
      return setError("Choose different tags, or answer yes.");
    }
    if (answer === "no" && !why.trim()) return setError("Say why in a few words.");
    setError(null);
    onSubmit({
      action_taken: answer === "no" ? "reroute" : "approve",
      kb_verdict: null,
      category_verdict: !fromAi ? null : answer === "no" ? "wrong" : "correct",
      corrected_category: changes ? (correctedTags[0] ?? null) : null,
      corrected_tags: changes ? correctedTags : null,
      corrected_kb_id: null,
      override_reason: answer === "no" ? why.trim() : null,
      time_spent_sec: Math.round((Date.now() - startedAt.current) / 1000),
    });
  };

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-4">
      {category ? (
        <fieldset>
          <legend className="mb-2 text-sm">
            {fromAi ? "The AI tagged this as" : "This is tagged as"} <strong>{currentNames}</strong>. Is that right?
          </legend>
          <RadioGroup
            value={answer ?? ""}
            onValueChange={(next) => {
              setAnswer(next as Answer);
              setError(null);
            }}
            className="flex flex-col gap-2"
          >
            {(
              [
                ["yes", "Yes, that's right"],
                ["no", "No, it's something else"],
              ] as const
            ).map(([value, label]) => (
              <label
                key={value}
                className={`flex min-h-11 cursor-pointer items-center gap-2.5 rounded-md border px-3 text-sm ${
                  answer === value ? "border-primary bg-primary-soft" : "border-border hover:bg-muted/40"
                }`}
              >
                <RadioGroupItem value={value} />
                {label}
              </label>
            ))}
          </RadioGroup>
        </fieldset>
      ) : (
        <p className="text-sm">
          {retired ? (
            <>
              The AI chose <strong>{retired}</strong>, which is no longer a type.
            </>
          ) : (
            "The AI couldn't tell what type of problem this is."
          )}
        </p>
      )}

      {(!category || answer === "no") && (
        <div className="flex flex-col gap-1.5 text-sm font-medium">
          <span>What tags apply? (first tag is primary owner)</span>
          <TagSelect multiple values={correctedTags} onValuesChange={setCorrectedTags} placeholder="Choose tag…" />
        </div>
      )}
      {answer === "no" && (
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          Why?
          <Textarea rows={2} className="font-normal" value={why} onChange={(e) => setWhy(e.target.value)} />
        </label>
      )}

      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div>
        <Button type="submit" disabled={submitting}>
          {submitting ? "Sending…" : "Send to the team"}
        </Button>
        <p className="mt-2 text-xs text-muted-foreground">
          The ticket then goes to that team and work starts. Replies open at that point.
        </p>
      </div>
    </form>
  );
}
