"use client";

// The runbooks page's figures: the one thing to know, the headline numbers, how tickets
// get fixed over time, and the fixes that wait for a person.

import Link from "next/link";
import { useState } from "react";
import { Stat, Takeaway } from "@/components/reports/shared";
import { Legend, Numbers, type Series } from "@/components/ticket/SummaryCharts";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import { dateTime, percent, relativeTime } from "@/lib/format";
import { TODO } from "@/lib/plans";
import type { FixCountsOut, RunbookDayOut, RunbookReportOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const SHOWN = 5;
// The most columns the chart draws a day each; a longer window is drawn by week.
const DAILY = 31;
const WEEK = 7;

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The one thing to know about the runbooks, and where to act on it. */
export function RunbookHeadline({
  report,
  ready,
  planned,
  titleOf,
  onOpen,
}: {
  report: RunbookReportOut;
  /** The runbook whose plan may be turned live now. */
  ready: string | null;
  /** Whether a runbook has a plan on its way to running by itself. */
  planned: (code: string) => boolean;
  titleOf: (code: string) => string;
  onOpen: (code: string) => void;
}) {
  const { total, days, rows, waiting } = report;
  const most = [...rows].sort((a, b) => b.counts.by_hand - a.counts.by_hand)[0];
  const see = (code: string, label: string) => (
    <Button variant="link" size="inline" onClick={() => onOpen(code)}>
      {label}
    </Button>
  );
  if (waiting.length)
    return <Takeaway tone="danger">{`${plural(waiting.length, "fix", "fixes")} didn't work. A person has to look.`}</Takeaway>;
  if (ready)
    return (
      <Takeaway tone="ok" action={see(ready, "Turn it on")}>
        {`"${titleOf(ready)}" is ready to run by itself.`}
      </Takeaway>
    );
  if (total.failed > total.worked)
    return <Takeaway tone="danger">{`Runbooks failed more often than they worked in the last ${days} days.`}</Takeaway>;
  if (total.by_hand > total.runs)
    return (
      <Takeaway tone="warn" action={see(most.code, planned(most.code) ? "See its progress" : "Automate it")}>
        {`Staff still make most fixes by hand. "${titleOf(most.code)}" could take over ${most.counts.by_hand}.`}
      </Takeaway>
    );
  if (!total.runs) return <Takeaway tone="warn">{`No runbook ran in the last ${days} days.`}</Takeaway>;
  return <Takeaway tone="ok">Runbooks are doing their job. Nothing waits for you.</Takeaway>;
}

function change(now: number, before: number, days: number): string {
  if (now === before) return `Same as the ${days} days before`;
  return `${Math.abs(now - before)} ${now > before ? "more" : "fewer"} than the ${days} days before`;
}

export function RunbookStats({ report, narrow }: { report: RunbookReportOut; narrow: boolean }) {
  const { total, previous, days, waiting } = report;
  const ended = total.worked + total.failed;
  return (
    <div className={cn("grid grid-cols-2 gap-3", !narrow && "md:grid-cols-4")}>
      <Stat label="Runbook runs" value={`${total.runs}`} note={change(total.runs, previous.runs, days)} />
      <Stat
        label="Worked"
        value={ended ? percent(total.worked / ended, 0) : "—"}
        note={ended ? `${total.worked} of ${ended}` : "No finished runs"}
      />
      <Stat label="Fixed by hand" value={`${total.by_hand}`} note={change(total.by_hand, previous.by_hand, days)} />
      <Stat
        label="Waiting for you"
        value={`${waiting.length}`}
        note={waiting.length ? "Fixes that didn't work" : "Nothing to do"}
        tone={waiting.length ? "danger" : undefined}
      />
    </div>
  );
}

/** The runs that did not work, on tickets still open. */
export function WaitingFixes({ report, titleOf }: { report: RunbookReportOut; titleOf: (code: string) => string }) {
  if (!report.waiting.length) return null;
  const more = report.waiting.length - SHOWN;
  return (
    <Panel title="Waiting for you" flush>
      <ul className="divide-y divide-border text-sm">
        {report.waiting.slice(0, SHOWN).map((w) => (
          <li key={`${w.ticket}-${w.runbook}-${w.since}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5 sm:px-5">
            <Link href={`/tickets/${w.ticket}`} className="font-medium text-primary hover:underline">
              {w.ticket}
            </Link>
            <span className="order-first min-w-0 basis-full truncate sm:order-none sm:flex-1 sm:basis-0">{titleOf(w.runbook)}</span>
            <span className="text-danger">{TODO[w.state] ?? (w.state === "unknown" ? "Check if it worked" : "Do it by hand")}</span>
            <time className="text-xs text-muted-foreground" dateTime={w.since} title={dateTime(w.since)}>
              {relativeTime(w.since)}
            </time>
          </li>
        ))}
      </ul>
      {more > 0 && <p className="border-t border-border px-4 py-2 text-xs text-muted-foreground sm:px-5">{`${more} more`}</p>}
    </Panel>
  );
}

const PARTS: (Series & { of: (d: Bucket) => number })[] = [
  { label: "By hand", color: "var(--chart-calm)", of: (d) => d.by_hand },
  { label: "Staff ran a runbook", color: "var(--chart-in)", of: (d) => d.by_staff },
  { label: "Runbook by itself", color: "var(--chart-out)", of: (d) => d.by_itself },
];

type Bucket = Pick<FixCountsOut, "by_hand" | "by_staff" | "by_itself"> & { from: string; to: string };

const shortDay = (day: string) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString([], { day: "numeric", month: "short", timeZone: "UTC" });
const nameOf = (b: Bucket) => (b.from === b.to ? shortDay(b.from) : `${shortDay(b.from)} – ${shortDay(b.to)}`);

/** The days as columns of the chart: each its own, or in weeks that end today. */
function bucketsOf(days: RunbookDayOut[]): Bucket[] {
  const size = days.length > DAILY ? WEEK : 1;
  const found: Bucket[] = [];
  for (let end = days.length; end > 0; end -= size) {
    const part = days.slice(Math.max(0, end - size), end);
    const sum = (key: "by_hand" | "by_staff" | "by_itself") => part.reduce((n, d) => n + d[key], 0);
    found.unshift({
      from: part[0].day,
      to: part[part.length - 1].day,
      by_hand: sum("by_hand"),
      by_staff: sum("by_staff"),
      by_itself: sum("by_itself"),
    });
  }
  return found;
}

/** Fixes over time, split by who made them. */
export function FixesChart({ days }: { days: RunbookDayOut[] }) {
  const buckets = bucketsOf(days);
  const [at, setAt] = useState<number | null>(null);
  const totals = buckets.map((b) => PARTS.reduce((n, p) => n + p.of(b), 0));
  const most = Math.max(...totals);
  const here = at === null ? null : Math.min(at, buckets.length - 1);
  const shown = here === null ? null : buckets[here];
  const step = (by: number) => setAt(Math.max(0, Math.min(buckets.length - 1, (here ?? buckets.length) + by)));

  if (!most)
    return (
      <Panel title="Who fixes the tickets">
        <p className="text-sm text-muted-foreground">No fixes in this period.</p>
      </Panel>
    );
  return (
    <Panel title="Who fixes the tickets">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <Legend series={PARTS} />
        <p className="min-h-4 text-xs tabular-nums" aria-live="polite">
          {shown && (
            <>
              <span className="font-medium">{nameOf(shown)}</span>
              {PARTS.map((p) => (
                <span key={p.label} className="ml-3 inline-flex items-center gap-1 text-muted-foreground">
                  <span aria-hidden className="size-2 rounded-[2px]" style={{ background: p.color }} />
                  <span className="sr-only">{p.label}</span>
                  <span>{p.of(shown)}</span>
                </span>
              ))}
            </>
          )}
        </p>
      </div>
      <div
        className="mt-4 rounded outline-offset-4"
        tabIndex={0}
        role="group"
        aria-label="Fixes over time. Use the left and right arrow keys to move along the chart."
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft") step(-1);
          else if (e.key === "ArrowRight") step(1);
          else return;
          e.preventDefault();
        }}
        onMouseMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          setAt(Math.max(0, Math.min(buckets.length - 1, Math.floor(((e.clientX - box.left) / box.width) * buckets.length))));
        }}
        onMouseLeave={() => setAt(null)}
      >
        <div aria-hidden className="flex h-32 items-end border-b border-border pt-4">
          {buckets.map((b, n) => (
            <span key={b.from} className={cn("relative flex h-full flex-1 items-end justify-center", n === here && "bg-muted/60")}>
              <span className="relative flex w-3/5 max-w-6 flex-col-reverse gap-0.5" style={{ height: `${(100 * totals[n]) / most}%` }}>
                {PARTS.filter((p) => p.of(b) > 0).map((p, i, all) => (
                  <span key={p.label} className={cn("min-h-0.5", i === all.length - 1 && "rounded-t")} style={{ flex: `${p.of(b)} 1 0`, background: p.color }} />
                ))}
                {totals[n] === most && n === totals.indexOf(most) && (
                  <span className="absolute inset-x-0 bottom-full text-center text-xs tabular-nums">{most}</span>
                )}
              </span>
            </span>
          ))}
        </div>
        <p className="mt-1 flex justify-between text-xs text-muted-foreground">
          <span>{shortDay(days[0].day)}</span>
          <span>Today</span>
        </p>
      </div>
      <Numbers
        head={["Date", ...PARTS.map((p) => p.label)]}
        rows={buckets.filter((_, n) => totals[n] > 0).map((b) => [nameOf(b), ...PARTS.map((p) => p.of(b))])}
      />
    </Panel>
  );
}
