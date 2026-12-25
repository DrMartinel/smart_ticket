"use client";

// A plan's conditions and the fixed safety checks, in words.

import { BELIEF, opLabel, periodOf, valuesOf, type Predicate } from "@/lib/plans";
import type { PlanCatalogOut } from "@/lib/types/generated";

export const SAFETY_CHECKS = [
  "The server is stopped, with no fault",
  "Nobody turned it off on purpose",
  "The customer named or picked it",
  "It is the first time the ticket reaches staff",
  "No security hold or mass incident",
  "It was not started in the last hour",
];

export function Conditions({ context, catalog }: { context: Predicate[]; catalog?: PlanCatalogOut | null }) {
  if (context.length === 0) return <p className="text-sm">No extra conditions.</p>;
  return (
    <ul className="flex flex-col gap-1.5 text-sm">
      {context.map((p, i) => {
        const op = opLabel(p);
        const period = periodOf(catalog?.beliefs.find((b) => b.name === p.belief));
        return (
          <li key={i}>
            <span className="text-muted-foreground">{BELIEF[p.belief] ?? p.belief}</span>
            {op === "is" ? (
              ":"
            ) : (
              <>
                {" "}
                <span className="text-muted-foreground">{op}</span>
              </>
            )}
            {valuesOf(p).map((v, j) => (
              <span key={v}>
                {j > 0 ? ", " : " "}
                <span className="font-medium">{v}</span>
              </span>
            ))}
            {period && <span className="block text-xs text-muted-foreground">{period}</span>}
          </li>
        );
      })}
    </ul>
  );
}

export function SafetyChecks() {
  return (
    <ul className="flex list-disc flex-col gap-1 pl-5 text-sm text-muted-foreground">
      {SAFETY_CHECKS.map((c) => (
        <li key={c}>{c}</li>
      ))}
    </ul>
  );
}
