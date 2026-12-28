"use client";

import { CheckCircle2, MinusCircle } from "lucide-react";
import { FixesAndBreaks } from "@/components/tags/FixesAndBreaks";
import { verdict } from "@/components/tags/TestWording";
import { Badge } from "@/components/ui/badge";
import { isMadeUp } from "@/lib/tags";
import type { CategoryEvalRunOut } from "@/lib/types/generated";

/** Whether a finished run found a better wording, and the tickets that show it. */
export function EvalConclusion({ run }: { run: CategoryEvalRunOut }) {
  const Icon = run.improved ? CheckCircle2 : MinusCircle;
  return (
    <div
      className={`flex flex-col gap-3 rounded-md border p-3.5 ${run.improved ? "border-ok/40 bg-ok-soft/30" : "border-border bg-muted/20"}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Icon aria-hidden className={`size-4 shrink-0 ${run.improved ? "text-ok" : "text-muted-foreground"}`} />
        <span className="text-sm font-semibold">
          {run.improved ? "Better wording found" : "No better wording found"}
        </span>
        <span className="text-sm text-muted-foreground">{verdict(run)}</span>
        {isMadeUp(run) && <Badge variant="info">Made-up tickets</Badge>}
      </div>
      <FixesAndBreaks fixed={run.fixed ?? []} broken={run.broken ?? []} />
    </div>
  );
}
