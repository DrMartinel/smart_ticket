"use client";

// A runbook with no plan yet: how many of its runs a first draft can learn from, and the press
// that asks for it. core-api counts and refuses; this only shows it.

import { CircleAlert, Hourglass, Lightbulb, LoaderCircle } from "lucide-react";
import StageBar from "@/components/StageBar";
import { Headline, type Now } from "@/components/plans/Headline";
import { Meters } from "@/components/plans/Meters";
import { Button } from "@/components/ui/button";
import { STAGES, stageBeforePlan } from "@/lib/plans";
import type { PlanLoopRunOut, PlanReadinessOut } from "@/lib/types/generated";

export function DraftOffer({
  readiness,
  run,
  manager,
  busy,
  onDraft,
}: {
  /** Null until it is known. */
  readiness: PlanReadinessOut | null;
  /** The newest run on the runbook. */
  run: PlanLoopRunOut | null;
  manager: boolean;
  busy: boolean;
  onDraft: () => void;
}) {
  const working = run?.state === "queued" || run?.state === "running";

  const now = (): Now => {
    if (run && working)
      return {
        icon: LoaderCircle,
        tone: run.late ? "warn" : "info",
        title: run.state === "running" ? `Drafting a plan, attempt ${run.attempt} of ${run.max_attempts}` : "Starting the draft",
        detail: run.late ? "It hasn't started yet. Background jobs may be off." : "You can leave this page.",
      };
    if (!readiness) return { icon: Hourglass, tone: "neutral", title: "Checking past tickets…" };
    if (!readiness.can_draft)
      return {
        icon: Hourglass,
        tone: "neutral",
        title: "Not enough runs to draft a plan yet",
        detail: "Run it from tickets. Fixes made on the Cloud pages don't count.",
      };
    const press = (label: string) =>
      manager && (
        <Button disabled={busy} onClick={onDraft}>
          {label}
        </Button>
      );
    if (run)
      return {
        icon: CircleAlert,
        tone: "danger",
        title: "The draft didn't finish",
        detail: run.stop === "drafter_failed" ? "The AI did not answer. Try again later." : undefined,
        action: press("Try again"),
      };
    return {
      icon: Lightbulb,
      tone: "info",
      title: "A plan can run this by itself",
      detail: manager ? "The draft starts nothing until you test it and turn it live." : "Ask a workflow admin to draft it.",
      action: press("Draft a plan from these tickets"),
    };
  };

  return (
    <article className="flex flex-col gap-5 rounded-lg border border-border bg-card px-4 py-5 sm:px-5">
      <Headline now={now()} />
      {(working || readiness) && (
        <StageBar
          stages={STAGES}
          stage={working || !readiness ? "draft" : stageBeforePlan(readiness)}
          label="Plan progress"
          className="border-y-0 py-0"
        />
      )}
      {readiness && !working && (
        <Meters items={[{ label: "Tickets this runbook fixed", done: readiness.runs, needed: readiness.runs_needed }]} />
      )}
    </article>
  );
}
