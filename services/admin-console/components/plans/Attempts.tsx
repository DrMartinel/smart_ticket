"use client";

// The conditions a test-and-improve run tried, one by one, folded.

import { Conditions } from "@/components/plans/Conditions";
import { Disclosure } from "@/components/ui/motion";
import type { Predicate } from "@/lib/plans";
import type { PlanCatalogOut, PlanLoopRunOut } from "@/lib/types/generated";

export function Attempts({ run, catalog }: { run: PlanLoopRunOut; catalog?: PlanCatalogOut | null }) {
  if (run.rounds.length === 0) return null;
  return (
    <Disclosure
      showChevron
      summaryClassName="inline-flex min-h-8 items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
      bodyClassName="pt-1"
      summary="What it tried"
    >
      <ol className="flex flex-col gap-3 text-sm">
        {run.rounds.map((r, i) => {
          const score = r.validation as Record<string, number> | undefined;
          return (
            <li key={i}>
              <p className="text-xs font-medium">{r.round === 0 ? "Where it started" : `Attempt ${r.round as number}`}</p>
              <Conditions context={(r.context as Predicate[] | undefined) ?? []} catalog={catalog} />
              <p className="text-muted-foreground">
                {"lint" in r
                  ? "Not usable: it broke the rules for conditions."
                  : `${score?.true_fires ?? 0} right, ${score?.false_fires ?? 0} wrong, ${score?.misses ?? 0} missed`}
              </p>
            </li>
          );
        })}
      </ol>
    </Disclosure>
  );
}
