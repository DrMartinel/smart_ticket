"use client";

import { ErrorState } from "@/components/ui/states";

import { useEffect, useRef, useState } from "react";
import { useDraft } from "@/lib/drafts";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { TagSelect } from "@/components/TagSelect";

export interface ReviewDecisionPayload {
  action_taken: "approve" | "reject" | "reroute" | "escalate";
  kb_verdict: "correct" | "wrong" | "partial" | "not_applicable" | null;
  category_verdict: "correct" | "wrong" | null;
  corrected_category: string | null;
  corrected_tags?: string[] | null;
  corrected_kb_id: string | null;
  override_reason: string | null;
  time_spent_sec: number;
}

function actionsFor(hasProposal: boolean): { value: ReviewDecisionPayload["action_taken"]; label: string; hint: string }[] {
  return [
    {
      value: "approve",
      label: hasProposal ? "Approve proposal" : "Accept & send to team",
      hint: hasProposal
        ? "Carry out what the AI proposed."
        : "Confirm triage and move this ticket into the support queue.",
    },
    { value: "reroute", label: "Send to another team", hint: "Wrong category or team — pick the right one above." },
    { value: "escalate", label: "Escalate", hint: "Goes to the team's lead." },
    {
      value: "reject",
      label: hasProposal ? "Reject proposal" : "Handle manually",
      hint: hasProposal ? "The proposal is wrong. The team works on it by hand." : "The AI was wrong. The team works on it by hand.",
    },
  ];
}

const ACTION_VALUES = new Set<ReviewDecisionPayload["action_taken"]>(["approve", "reroute", "escalate", "reject"]);
const CATEGORY_VERDICTS = ["correct", "wrong"];

/**
 * Spec §3.4 / §12.4: specific questions, not a single Approve button —
 * this is what turns a human decision into a training label instead of a
 * rubber stamp. `time_spent_sec` is tracked automatically (not
 * self-reported) so §11.1's "median_time_spent_per_review < 10s = not
 * reading" metric measures something real.
 */
export default function ReviewForm({
  aiCategory,
  aiTags,
  hasProposal = false,
  draftKey,
  submitting,
  onSubmit,
  initial = {},
}: {
  aiCategory: string | null;
  aiTags?: string[];
  hasProposal?: boolean;
  // Where the unsent answers are kept.
  draftKey: string;
  submitting: boolean;
  onSubmit: (payload: ReviewDecisionPayload) => void;
  // A draft's answers to start from (F15); the person may change any of them.
  initial?: Partial<ReviewDecisionPayload>;
}) {
  const startedAt = useRef(Date.now());
  const actions = actionsFor(hasProposal);
  const [categoryVerdict, setCategoryVerdict] = useDraft<ReviewDecisionPayload["category_verdict"]>(
    `${draftKey}verdict`,
    CATEGORY_VERDICTS.includes(initial.category_verdict ?? "") ? initial.category_verdict! : null,
  );
  const initialTags =
    initial.corrected_tags && initial.corrected_tags.length > 0
      ? initial.corrected_tags
      : initial.corrected_category
        ? [initial.corrected_category]
        : [];
  const [correctedTags, setCorrectedTags] = useDraft<string[]>(
    `${draftKey}tags`,
    initialTags,
  );
  const [action, setAction] = useDraft<ReviewDecisionPayload["action_taken"]>(
    `${draftKey}action`,
    initial.action_taken && ACTION_VALUES.has(initial.action_taken) ? initial.action_taken : "approve",
  );
  const [overrideReason, setOverrideReason] = useDraft(`${draftKey}why`, initial.override_reason ?? "");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    startedAt.current = Date.now();
  }, []);

  const requiresReason = action !== "approve";
  const shownTags = aiTags && aiTags.length > 0 ? aiTags : aiCategory ? [aiCategory] : [];

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (requiresReason && !overrideReason.trim()) {
      setError("Say why: anything other than Accept/Approve needs a brief reason.");
      return;
    }
    if (categoryVerdict === "wrong" && correctedTags.length === 0) {
      setError("Pick at least one right tag.");
      return;
    }
    const chosen = categoryVerdict === "wrong" ? correctedTags : null;
    onSubmit({
      action_taken: action,
      kb_verdict: null,
      category_verdict: categoryVerdict,
      corrected_category: chosen && chosen.length > 0 ? chosen[0] : null,
      corrected_tags: chosen && chosen.length > 0 ? chosen : null,
      corrected_kb_id: null,
      override_reason: requiresReason ? overrideReason.trim() : null,
      time_spent_sec: Math.round((Date.now() - startedAt.current) / 1000),
    });
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start gap-3">
        <span className="pt-1 text-sm font-medium">
          {shownTags.length > 0
            ? `Are ${shownTags.map((t) => `"${t}"`).join(", ")} the right tags?`
            : "Are the tags right?"}
        </span>
        <Segmented
          options={[
            { value: "correct", label: "Yes" },
            { value: "wrong", label: "No" },
          ]}
          value={categoryVerdict}
          onChange={setCategoryVerdict}
        />
        {categoryVerdict === "wrong" && (
          <TagSelect
            multiple
            className="w-64"
            values={correctedTags}
            onValuesChange={setCorrectedTags}
            placeholder="Add right tag…"
            aria-label="Correct tags"
          />
        )}
      </div>

      <Question legend="Decision">
        <RadioGroup
          value={action}
          onValueChange={(next) => setAction(next as ReviewDecisionPayload["action_taken"])}
          className="grid grid-cols-1 gap-2 sm:grid-cols-2"
        >
          {actions.map((a) => (
            <label
              key={a.value}
              className={`flex cursor-pointer items-start gap-2.5 rounded-md border px-3 py-2.5 text-sm transition-colors ${
                action === a.value ? "border-primary bg-primary-soft" : "border-border hover:bg-muted/40"
              }`}
            >
              <RadioGroupItem value={a.value} className="mt-0.5" />
              <span>
                <span className="font-medium">{a.label}</span>
                <span className="block text-xs text-muted-foreground">{a.hint}</span>
              </span>
            </label>
          ))}
        </RadioGroup>
      </Question>

      {requiresReason && (
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          Reason
          <Textarea
            className="font-normal"
            rows={2}
            value={overrideReason}
            onChange={(e) => setOverrideReason(e.target.value)}
            placeholder="Briefly explain why (used to improve future triage)."
          />
        </label>
      )}

      {error && <ErrorState compact title={error} />}

      <div className="flex items-center gap-3">
        <Button type="submit" disabled={submitting}>
          {submitting ? "Saving…" : hasProposal && action === "approve" ? "Approve proposal" : "Submit decision"}
        </Button>
      </div>
    </form>
  );
}

function Question({ legend, children }: { legend: string; children: React.ReactNode }) {
  return (
    <fieldset>
      <legend className="mb-2 text-sm font-medium">{legend}</legend>
      {children}
    </fieldset>
  );
}

function Segmented<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { value: T; label: string }[];
  value: T | null;
  onChange: (value: T) => void;
}) {
  return (
    <ToggleGroup type="single" variant="outline" value={value ?? ""} onValueChange={(next) => next && onChange(next as T)}>
      {options.map((o) => (
        <ToggleGroupItem
          key={o.value}
          value={o.value}
          className="px-3.5 data-[state=on]:bg-primary data-[state=on]:text-primary-foreground"
        >
          {o.label}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}
