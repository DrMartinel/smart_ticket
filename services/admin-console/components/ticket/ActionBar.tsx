"use client";

// The bar that stays in view while a ticket is worked on: the checks' verdict, reply, re-check
// and the one step that finishes the ticket.

import { CircleAlert, CircleCheck, MessageSquare, RefreshCw, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import type { Cues } from "@/lib/useCues";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export default function ActionBar({
  cues,
  deadline,
  busy,
  onReply,
  onChecks,
  onResolve,
}: {
  cues: Cues | null;
  deadline: ReactNode;
  busy: boolean;
  onReply?: () => void;
  onChecks?: () => void;
  onResolve?: () => void;
}) {
  const summary = cues?.summary ?? null;
  const unsure = !!summary && summary.readable === 0 && summary.unreached > 0;
  const tone = !summary ? null : summary.needing > 0 ? (summary.dangerous ? "danger" : "warn") : unsure ? "warn" : "ok";
  const Icon = tone === "danger" ? CircleAlert : tone === "warn" ? TriangleAlert : CircleCheck;
  const label = !summary
    ? null
    : summary.running
      ? "Checking…"
      : summary.needing > 0
        ? `${summary.needing} to look at`
        : unsure
          ? "Couldn't check"
          : "Checks clear";
  return (
    <div
      role="region"
      aria-label="Ticket actions"
      className="@container sticky bottom-0 z-10 -mx-1 flex flex-nowrap items-center justify-between gap-2 border-t border-border bg-background/95 px-1 py-2.5 backdrop-blur motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-4 duration-300"
    >
      <div className="flex min-w-0 flex-nowrap items-center gap-3 text-sm">
        {label && (
          <button
            type="button"
            onClick={onChecks}
            disabled={!onChecks}
            className={cn(
              "inline-flex min-h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md border px-2 font-medium transition-colors duration-300 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
              tone === "danger" && "border-danger/30 bg-danger-soft/60 text-danger",
              tone === "warn" && "border-warn/30 bg-warn-soft/60 text-warn",
              tone === "ok" && "border-ok/30 bg-ok-soft/60 text-ok",
            )}
          >
            <Icon aria-hidden className="size-3.5" />
            {label}
          </button>
        )}
        <span className="min-w-0 truncate whitespace-nowrap">{deadline}</span>
      </div>
      <div className="flex shrink-0 flex-nowrap items-center gap-2">
        {onReply && (
          <Button variant="outline" size="sm" aria-label="Reply" onClick={onReply}>
            <MessageSquare aria-hidden /> <span className="hidden @[480px]:inline">Reply</span>
          </Button>
        )}
        {cues && (
          <Button variant="outline" size="sm" aria-label="Re-check" disabled={cues.busy || !!summary?.running} onClick={() => void cues.recheck()}>
            <RefreshCw aria-hidden className={cn(summary?.running && "motion-safe:animate-spin")} /> <span className="hidden @[480px]:inline">Re-check</span>
          </Button>
        )}
        {onResolve && (
          <Button size="sm" className="transition-transform active:scale-[0.97] motion-reduce:transition-none" disabled={busy} onClick={onResolve}>
            Resolve
          </Button>
        )}
      </div>
    </div>
  );
}
