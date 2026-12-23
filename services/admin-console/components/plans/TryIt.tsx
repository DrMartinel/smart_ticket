"use client";

// What the conditions being edited would have done on past tickets, asked again after each change.

import Link from "next/link";
import { useEffect, useState } from "react";
import type { PlanOut, PlanPreviewOut } from "@/lib/types/generated";
import { api } from "@/lib/api";
import type { Predicate } from "@/lib/plans";
import { Finding } from "@/components/ui/finding";
import { cn } from "@/lib/utils";

const PAUSE_MS = 600;

export function TryIt({
  plan,
  context,
  onIdle,
}: {
  plan: PlanOut;
  context: Predicate[];
  /** The positions of conditions that change nothing. */
  onIdle: (idle: number[]) => void;
}) {
  const [found, setFound] = useState<PlanPreviewOut | null>(null);
  const [state, setState] = useState<"working" | "done" | "failed">("working");
  const asked = JSON.stringify(context);

  useEffect(() => {
    let stale = false;
    setState("working");
    onIdle([]);
    const timer = setTimeout(async () => {
      try {
        const out = await api.post<PlanPreviewOut>("/api/plans/preview", {
          goal: plan.goal,
          runbook: plan.runbook,
          context: JSON.parse(asked),
        });
        if (stale) return;
        setFound(out);
        setState("done");
        onIdle(out.idle);
      } catch {
        if (!stale) setState("failed");
      }
    }, PAUSE_MS);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
    // Asks again only when the conditions change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asked, plan.goal, plan.runbook]);

  if (state === "failed") return <Finding tone="warn">Couldn't try these conditions. You can still save them.</Finding>;
  if (!found) return <p className="text-sm text-muted-foreground">Trying it on past tickets…</p>;
  if (found.problems.length > 0) return <p className="text-sm text-muted-foreground">Finish the conditions to see the result.</p>;
  if (found.tickets === 0) return <p className="text-sm text-muted-foreground">No past tickets to try it on yet.</p>;
  return (
    <section
      aria-live="polite"
      aria-busy={state === "working"}
      className={cn("rounded-md border border-border bg-muted/30 p-3 transition-opacity", state === "working" && "opacity-50")}
    >
      <h3 className="mb-2 text-sm font-medium">On past tickets, it would have</h3>
      <dl className="flex flex-wrap gap-x-8 gap-y-2">
        {[
          { label: "started the right server", n: found.right, tone: "text-ok" },
          { label: "made a mistake", n: found.wrong, tone: found.wrong ? "text-danger" : "" },
          { label: "left for a person", n: found.missed, tone: "" },
        ].map((f) => (
          <div key={f.label} className="flex items-baseline gap-1.5">
            <dd className={cn("num text-lg font-semibold", f.tone)}>{f.n}</dd>
            <dt className="text-sm text-muted-foreground">{f.label}</dt>
          </div>
        ))}
      </dl>
      {found.wrong_tickets.length > 0 && (
        <p className="mt-2 flex flex-wrap gap-x-2 text-sm">
          <span className="text-muted-foreground">Mistakes:</span>
          {found.wrong_tickets.map((id) => (
            <Link key={id} href={`/tickets/${id}`} target="_blank" className="underline" data-no-translate>
              {id}
            </Link>
          ))}
        </p>
      )}
    </section>
  );
}
