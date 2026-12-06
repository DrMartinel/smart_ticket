"use client";

// A ticket's checks in one line: whether anything needs a look, the top two, and a re-check.

import { CircleAlert, CircleCheck, RefreshCw, TriangleAlert } from "lucide-react";
import { nameOf } from "@/lib/cues";
import type { Cues } from "@/lib/useCues";
import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/states";
import { cn } from "@/lib/utils";

export default function CuesStrip({ cues, onOpen }: { cues: Cues; onOpen?: () => void }) {
  const { runs, latest, summary, failed, busy, refusal, load, recheck } = cues;
  if (failed) return <ErrorState compact title="The checks didn't load" onRetry={() => void load()} />;
  if (runs === null || !latest || !summary) return null;

  const { running, readable, needing, dangerous, unreached, top } = summary;
  const silent = readable === 0 && unreached > 0;
  const tone = needing > 0 ? (dangerous ? "danger" : "warn") : silent ? "warn" : "ok";
  const Icon = tone === "danger" ? CircleAlert : tone === "warn" ? TriangleAlert : CircleCheck;
  const text = running
    ? "Checking the cloud…"
    : silent
      ? `Couldn't reach the cloud services, so ${unreached} checks didn't run`
      : needing > 0
        ? `${needing} ${needing === 1 ? "thing needs" : "things need"} a look`
        : unreached > 0
          ? `Nothing wrong in what could be read (${unreached} checks didn't run)`
          : "All checks clear";

  return (
    <section
      aria-label="Checks"
      className={cn(
        "flex flex-col gap-2 rounded-lg border px-3 py-2.5 transition-colors duration-300 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-2 duration-300",
        tone === "danger" && "border-danger/30 bg-danger-soft/60",
        tone === "warn" && "border-warn/30 bg-warn-soft/60",
        tone === "ok" && "border-ok/30 bg-ok-soft/60",
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="flex items-center gap-2 text-sm font-medium">
          <Icon
            aria-hidden
            className={cn("size-4", tone === "danger" && "text-danger", tone === "warn" && "text-warn", tone === "ok" && "text-ok")}
          />
          {text}
        </p>
        <div className="flex flex-wrap gap-2">
          {onOpen && (
            <Button variant="ghost" size="sm" onClick={onOpen}>
              See all checks
            </Button>
          )}
          <Button variant="outline" size="sm" disabled={busy || running} onClick={() => void recheck()}>
            <RefreshCw aria-hidden className={cn(running && "motion-safe:animate-spin")} /> Re-check
          </Button>
        </div>
      </div>
      {!running && top.length > 0 && (
        <ul className="flex flex-col gap-0.5 text-sm motion-safe:animate-in motion-safe:fade-in-0 duration-300">
          {top.map(({ cue, about }, i) => (
            <li key={`${cue.template}:${about}:${i}`}>
              <span className="font-medium">{nameOf(cue)}</span>
              {about && <span className="text-muted-foreground"> · {about}</span>}
              <span className="text-foreground/90">: {cue.summary}</span>
            </li>
          ))}
        </ul>
      )}
      {refusal && <p className="text-xs text-danger">{refusal}</p>}
    </section>
  );
}
