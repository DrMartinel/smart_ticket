"use client";

// What a plan does, as four pictures in a row.

import { ChevronDown, ChevronRight, HeartPulse, MessageSquareWarning, Play, RotateCw, ShieldCheck, type LucideIcon } from "lucide-react";
import { Fragment } from "react";
import { FIX } from "@/lib/plans";
import { cn } from "@/lib/utils";

export type PictureBox = "report" | "checks" | "start" | "result";

export function PlanPicture({
  goal,
  checks,
  live,
  wrong,
}: {
  goal: string;
  /** How many checks must pass. */
  checks: number;
  /** Whether it acts now. */
  live: boolean;
  /** The box where something went wrong. */
  wrong?: PictureBox | null;
}) {
  const boxes: { key: PictureBox; icon: LucideIcon; name: string; note: string }[] = [
    { key: "report", icon: MessageSquareWarning, name: "Server reported down", note: "by the customer" },
    { key: "checks", icon: ShieldCheck, name: `${checks} checks pass`, note: "or staff handle it" },
    { key: "start", icon: goal === "server_recovered" ? RotateCw : Play, name: FIX[goal]?.name ?? "Fix the server", note: live ? "by itself" : "off for now" },
    { key: "result", icon: HeartPulse, name: "Check it runs", note: "if not, tell a person" },
  ];
  return (
    <ol data-tour="plan-rule" aria-label="What it does" className="flex flex-col items-stretch gap-1 sm:flex-row sm:items-center">
      {boxes.map(({ key, icon: Icon, name, note }, i) => {
        const bad = key === wrong;
        const off = key === "start" && !live;
        return (
          <Fragment key={key}>
            {i > 0 && (
              <li aria-hidden className="self-center text-muted-foreground">
                <ChevronRight className="hidden size-4 sm:block" />
                <ChevronDown className="size-4 sm:hidden" />
              </li>
            )}
            <li
              className={cn(
                "flex min-w-0 flex-1 items-center gap-3 rounded-lg border px-3 py-3 sm:flex-col sm:gap-1.5 sm:py-4 sm:text-center",
                bad ? "border-danger bg-danger/5" : off ? "border-dashed border-border-strong" : "border-border",
              )}
            >
              <Icon
                aria-hidden
                className={cn("size-6 shrink-0", bad ? "text-danger" : key === "start" && live ? "text-ok" : "text-muted-foreground")}
              />
              <span className="flex min-w-0 flex-col">
                <span className="text-sm font-semibold">{name}</span>
                <span className="text-xs text-muted-foreground">{note}</span>
              </span>
              {bad && <span className="sr-only">Problem here</span>}
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}
