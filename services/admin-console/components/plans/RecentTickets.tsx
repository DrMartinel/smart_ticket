"use client";

// The newest tickets a plan picked: what it did or would have done, and how that went.

import { Check, CircleAlert, Clock, Minus, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { FIX, RESULT, type Tone } from "@/lib/plans";
import type { PlanIntentionOut, PlanOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const SHOWN = 5;

const INK: Record<Tone, string> = {
  ok: "text-ok",
  danger: "text-danger",
  warn: "text-warn",
  info: "text-primary",
  neutral: "text-muted-foreground",
};

const ICON: Record<Tone, LucideIcon> = { ok: Check, danger: CircleAlert, warn: CircleAlert, info: Clock, neutral: Clock };

const STAFF: Record<string, { label: string; tone: Tone; icon?: LucideIcon }> = {
  same: { label: "Did the same", tone: "ok" },
  not_started: { label: "Didn't do it", tone: "danger" },
  reopened: { label: "Ticket was reopened", tone: "danger" },
  another_way: { label: "Not counted, no runbook", tone: "neutral", icon: Minus },
  waiting: { label: "Not solved yet", tone: "neutral" },
};

interface Row {
  key: string;
  ticket: string;
  server: string;
  outcome: { label: string; tone: Tone; icon?: LucideIcon };
}

export function RecentTickets({
  plan,
  intentions,
  onAll,
}: {
  plan: PlanOut;
  /** What every version did, newest first. */
  intentions: PlanIntentionOut[];
  onAll: () => void;
}) {
  const live = plan.state === "live";
  const rows: Row[] = live
    ? intentions
        .filter((i) => i.mode === "live" && i.plan === plan.code && i.version === plan.version)
        .slice(0, SHOWN)
        .map((i) => ({
          key: i.id,
          ticket: i.ticket,
          server: i.resource_name || i.resource_id,
          outcome: RESULT[i.state] ?? { label: i.state, tone: "neutral" },
        }))
    : (plan.picks ?? []).map((p) => ({
        key: `${p.ticket}-${p.resource_id}-${p.created_at}`,
        ticket: p.ticket,
        server: p.resource_name || p.resource_id,
        outcome: STAFF[p.staff] ?? { label: p.staff, tone: "neutral" },
      }));
  return (
    <section aria-label="Recent tickets" className="flex flex-col gap-2">
      <div className="flex min-h-8 items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Recent tickets</h3>
        {rows.length > 0 && (
          <Button size="sm" variant="ghost" onClick={onAll}>
            See all
          </Button>
        )}
      </div>
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">None yet. New ones show here.</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-muted-foreground">
              <th scope="col" className="pb-1.5 font-normal">Server</th>
              {!live && <th scope="col" className="pb-1.5 font-normal max-sm:hidden">Plan would</th>}
              <th scope="col" className="pb-1.5 font-normal">{live ? "Result" : "Your staff"}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const Icon = r.outcome.icon ?? ICON[r.outcome.tone];
              return (
                <tr key={r.key} className="border-t border-border align-top">
                  <td className="py-2 pr-3">
                    <span className="block font-medium break-words" data-no-translate>{r.server}</span>
                    <Link href={`/tickets/${r.ticket}`} className="font-mono text-xs underline underline-offset-4">
                      {r.ticket}
                    </Link>
                  </td>
                  {!live && <td className="py-2 pr-3 max-sm:hidden">{FIX[plan.goal]?.short}</td>}
                  <td className="py-2">
                    <span className={cn("inline-flex items-start gap-1.5", INK[r.outcome.tone])}>
                      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
                      <span>{r.outcome.label}</span>
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
