"use client";

// A version's test on past tickets: the run, its suggestion beside the current conditions, and
// the final test. core-api scores and decides; this shows it and sends the presses.

import { Check, CircleAlert, CircleCheck, FlaskConical, Lightbulb, LoaderCircle } from "lucide-react";
import type { ReactNode } from "react";
import { Attempts } from "@/components/plans/Attempts";
import { Conditions } from "@/components/plans/Conditions";
import { Headline, type Now } from "@/components/plans/Headline";
import type { PlanRights } from "@/components/plans/PlanCard";
import { Button } from "@/components/ui/button";
import { madeMistake, type Predicate, type Testing } from "@/lib/plans";
import type { PlanCatalogOut, PlanLoopRunOut, PlanOut, PlanReadinessOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

export interface TestActions {
  onImprove: (plan: PlanOut) => void;
  /** Uses or turns down a run's suggestion; `test` runs the final test on it at once. */
  onChoose: (run: PlanLoopRunOut, use: boolean, test: boolean) => void;
  onFinalTest: (plan: PlanOut) => void;
}

const mistakes = (n: number) => (n === 1 ? "1 mistake" : `${n} mistakes`);

function betterTitle(run: PlanLoopRunOut): string {
  const avoided = (run.yours?.wrong ?? 0) - (run.suggested?.wrong ?? 0);
  if (avoided <= 0) return "Better conditions were found";
  const one = run.added?.length === 1 && !run.removed?.length;
  return one ? `One added condition avoids ${mistakes(avoided)}` : `The suggestion avoids ${mistakes(avoided)}`;
}

function Count({ n, bad }: { n: number; bad?: boolean }) {
  const Icon = n > 0 ? CircleAlert : Check;
  return (
    <span className={cn("num inline-flex items-center gap-1.5", bad && (n > 0 ? "text-danger" : "text-ok"))}>
      {bad && <Icon aria-hidden className="size-4" />}
      {n}
    </span>
  );
}

function Comparison({ run }: { run: PlanLoopRunOut }) {
  const { yours, suggested } = run;
  if (!yours || !suggested) return null;
  const rows = [
    { label: "Right starts", key: "right" as const },
    { label: "Wrong starts", key: "wrong" as const },
    { label: "Left for a person", key: "missed" as const },
  ];
  return (
    <table className="w-full max-w-md text-sm">
      <thead>
        <tr className="text-left text-muted-foreground">
          <th scope="col" className="pb-2 font-normal">On past tickets</th>
          <th scope="col" className="pb-2 font-normal">Yours</th>
          <th scope="col" className="pb-2 font-semibold text-foreground">Suggested</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key} className="border-t border-border">
            <th scope="row" className="py-2 text-left font-normal">{r.label}</th>
            <td className="py-2"><Count n={yours[r.key]} bad={r.key === "wrong"} /></td>
            <td className="py-2 font-semibold"><Count n={suggested[r.key]} bad={r.key === "wrong"} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Change({ name, context, catalog }: { name: string; context: Predicate[]; catalog: PlanCatalogOut | null }) {
  if (context.length === 0) return null;
  return (
    <div className="text-sm">
      <p className="mb-1 font-semibold">{name}</p>
      <Conditions context={context} catalog={catalog} />
    </div>
  );
}

export function TestAndImprove({
  plan,
  testing: { step, run, score },
  readiness,
  catalog,
  rights,
  busy,
  quiet,
  tour,
  actions,
  onEdit,
  onWhy,
}: {
  plan: PlanOut;
  testing: Testing;
  readiness: PlanReadinessOut | null;
  catalog: PlanCatalogOut | null;
  rights: PlanRights;
  busy: boolean;
  /** Leaves the main button to something else on the card. */
  quiet?: boolean;
  tour?: string;
  actions: TestActions;
  onEdit: (plan: PlanOut) => void;
  onWhy: () => void;
}) {
  const main = quiet ? "outline" : "default";
  const press = (label: string, onClick: () => void, variant: "default" | "outline" | "ghost" = main) => (
    <Button variant={variant} disabled={busy} onClick={onClick}>
      {label}
    </Button>
  );
  const canFinal = rights.approver && Boolean(readiness?.can_test);
  const canRun = rights.manager && Boolean(readiness?.can_suggest);
  const again = (variant: typeof main) => canRun && press("Test and improve", () => actions.onImprove(plan), variant);
  const fix = (variant: typeof main) => rights.manager && press("Change conditions", () => onEdit(plan), variant);
  const why = press("See why", onWhy, "ghost");

  const final = (title: string, detail?: string, extra?: ReactNode): Now => ({
    icon: CircleCheck,
    tone: "ok",
    title,
    detail: canFinal ? detail : "Ask a technician to run the final test.",
    action: (
      <>
        {canFinal && press("Run final test", () => actions.onFinalTest(plan))}
        {extra}
      </>
    ),
  });

  const now = (): Now => {
    if (step === "running" && run)
      return {
        icon: LoaderCircle,
        tone: run.late ? "warn" : "info",
        title:
          run.state === "running"
            ? `Looking for better conditions, attempt ${run.attempt} of ${run.max_attempts}`
            : "Starting the test",
        detail: run.late ? "It hasn't started yet. Background jobs may be off." : "You can leave this page.",
      };
    if (step === "run_failed")
      return {
        icon: CircleAlert,
        tone: "danger",
        title: "The run didn't finish",
        detail: "Your plan is unchanged.",
        action: canRun && press("Try again", () => actions.onImprove(plan)),
      };
    if (step === "better" && run)
      return {
        icon: Lightbulb,
        tone: "info",
        title: betterTitle(run),
        detail: !rights.manager
          ? "A workflow admin chooses which conditions to use."
          : canFinal
            ? undefined
            : "It is saved as a draft. Then ask a technician to run the final test.",
      };
    if (step === "failed_test")
      return {
        icon: CircleAlert,
        tone: "danger",
        title: "It didn't pass the final test",
        detail: madeMistake(plan)
          ? "It would have started servers your staff left alone. Make the conditions stricter."
          : "It matched too few past tickets. Make the conditions looser.",
        action: <>{fix(main)}{again("outline")}{why}</>,
      };
    if (step === "retest") return final("Ready to test again", "The last test had too few tickets to judge it.", <>{again("outline")}{why}</>);
    if (step === "mistakes") {
      const unanswered = run?.stop === "drafter_failed";
      return {
        icon: CircleAlert,
        tone: "danger",
        title: score?.wrong
          ? `Your conditions would make ${mistakes(score.wrong)}`
          : "Your conditions match no past ticket",
        detail: unanswered
          ? "The AI did not answer, so there is no suggestion."
          : run?.choice === "kept"
            ? "You kept your conditions."
            : run
              ? "Nothing better was found."
              : undefined,
        action: unanswered ? (
          <>{canRun && press("Try again", () => actions.onImprove(plan))}{fix("outline")}</>
        ) : (
          <>{fix(main)}{again("outline")}</>
        ),
      };
    }
    if (step === "works") {
      if (run?.stop === "drafter_failed")
        return final(
          "Your conditions made no mistakes",
          "The AI did not answer, so there is no suggestion.",
          canRun && press("Try again", () => actions.onImprove(plan), "outline"),
        );
      return final(
        run?.choice === "kept" || !run ? "Ready for the final test" : "Your conditions already work best",
        "It uses the newest tickets. No server is started.",
        again("outline"),
      );
    }
    const ready = {
      icon: FlaskConical,
      tone: "info" as const,
      title: "Ready to test",
      detail: "It is tried on past tickets. No server is started.",
    };
    if (canRun) return { ...ready, action: again(main) };
    if (canFinal) return { ...ready, action: press("Run final test", () => actions.onFinalTest(plan)) };
    return { ...ready, title: "Ready. Ask a workflow admin to test it" };
  };

  return (
    <div className="flex flex-col gap-4">
      <Headline now={now()} tour={tour} />
      {step === "better" && run && (
        <>
          <Change name="Added" context={(run.added ?? []) as Predicate[]} catalog={catalog} />
          <Change name="Removed" context={(run.removed ?? []) as Predicate[]} catalog={catalog} />
          <Comparison run={run} />
          {rights.manager && (
            <div className="flex flex-wrap gap-2 max-sm:flex-col max-sm:[&_button]:h-11">
              {press(canFinal ? "Use it and run final test" : "Use it", () => actions.onChoose(run, true, canFinal))}
              {press("Keep mine", () => actions.onChoose(run, false, false), "outline")}
            </div>
          )}
        </>
      )}
      {run && (step === "better" || step === "works" || step === "mistakes") && <Attempts run={run} catalog={catalog} />}
    </div>
  );
}
