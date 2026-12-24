"use client";

// Shared workload and summary charts.

import Link from "next/link";
import { useState } from "react";
import type { FlowDayOut } from "@/lib/types/generated";
import { Disclosure } from "@/components/ui/motion";
import { cn } from "@/lib/utils";

export type Series = { label: string; color: string };
export type Row = { key: string; name: string; values: number[]; href?: string; strong?: boolean };

export const DEADLINES: Series[] = [
  { label: "Late", color: "var(--chart-late)" },
  { label: "Due soon", color: "var(--chart-soon)" },
  { label: "Not due yet", color: "var(--chart-calm)" },
];

export function Legend({ series }: { series: Series[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {series.map((s) => (
        <li key={s.label} className="flex items-center gap-1.5">
          <span aria-hidden className="size-2.5 rounded-[2px]" style={{ background: s.color }} />
          {s.label}
        </li>
      ))}
    </ul>
  );
}

/** The same figures as a table. */
export function Numbers({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <Disclosure
      showChevron
      className="mt-3 text-xs text-muted-foreground"
      summaryClassName="inline-flex w-fit items-center gap-1 transition-colors hover:text-foreground"
      bodyClassName="pt-2"
      summary="Show the numbers"
    >
      <div className="max-h-64 overflow-auto">
        <table className="w-full">
          <thead>
            <tr>
              {head.map((h, i) => (
                <th key={h} scope="col" className={cn("py-1 font-medium", i ? "pl-3 text-right" : "text-left")}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, n) => (
              <tr key={n} className="border-t border-border">
                {r.map((v, i) => (
                  <td key={i} className={cn("py-1", i ? "num pl-3 text-right" : "text-left text-foreground")}>
                    {v}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Disclosure>
  );
}

/** One stacked bar per row, all on the same scale, with a line at `mark` when there is one. */
export function StackedRows({ rows, series, mark }: { rows: Row[]; series: Series[]; mark?: { at: number; label: string } }) {
  const sums = rows.map((r) => r.values.reduce((a, b) => a + b, 0));
  const longest = Math.max(1, ...sums);
  return (
    <div>
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        <Legend series={series} />
        {mark && (
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <span aria-hidden className="h-3 w-px bg-foreground" />
            {mark.label}
          </p>
        )}
      </div>
      <ul className="mt-3 flex flex-col gap-1 text-sm">
        {rows.map((row, n) => {
          const told = series.map((s, i) => `${s.label} ${row.values[i]}`).join(", ");
          const body = (
            <>
              <span className={cn("truncate", row.strong && "font-semibold")} title={row.name}>
                {row.name}
              </span>
              <span className="relative flex min-w-0 items-center gap-2">
                {mark && mark.at <= longest && (
                  <span aria-hidden className="absolute -inset-y-1 w-px bg-foreground" style={{ left: `${(88 * mark.at) / longest}%` }} />
                )}
                <span aria-hidden className="flex h-4 gap-0.5" style={{ width: `${(88 * sums[n]) / longest}%` }}>
                  {row.values.map((v, i) =>
                    v > 0 ? (
                      <span key={series[i].label} className="h-full last:rounded-r" style={{ flex: `${v} 1 0`, background: series[i].color }} />
                    ) : null,
                  )}
                </span>
                <span className={cn("num text-xs", !row.strong && "text-muted-foreground")}>{sums[n]}</span>
              </span>
              <span
                role="tooltip"
                className="pointer-events-none absolute top-full left-28 z-10 hidden rounded-md border border-border bg-popover px-2 py-1 text-xs whitespace-nowrap text-foreground shadow-[var(--elev-float)] group-hover:block group-focus-visible:block"
              >
                {told}
              </span>
            </>
          );
          const shape = "group relative grid grid-cols-[6.5rem_minmax(0,1fr)] sm:grid-cols-[9rem_minmax(0,1fr)] items-center gap-3 rounded px-1 py-1 hover:bg-muted/60";
          return (
            <li key={row.key || row.name}>
              {row.href ? (
                <Link href={row.href} className={shape}>
                  {body}
                </Link>
              ) : (
                <div className={shape} tabIndex={0} aria-label={`${row.name}: ${told}`}>
                  {body}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <Numbers
        head={["", ...series.map((s) => s.label), "Total"]}
        rows={rows.map((r, n) => [r.name, ...r.values, sums[n]])}
      />
    </div>
  );
}

const CIRCLE = 2 * Math.PI * 40;
// The length of the ring left open between two parts.
const GAP = 2;

/** The parts of one total as a ring, the first part's share in the middle. */
export function Ring({ series, values, label }: { series: Series[]; values: number[]; label: string }) {
  const total = Math.max(1, values.reduce((a, b) => a + b, 0));
  let from = 0;
  const arcs = values.map((v, i) => {
    const arc = { v, i, start: from, length: (v / total) * CIRCLE };
    from += arc.length;
    return arc;
  });
  const alone = values.filter((v) => v > 0).length < 2;
  return (
    <div className="relative size-32 shrink-0">
      <svg viewBox="0 0 100 100" className="size-full -rotate-90" role="img" aria-label={series.map((s, i) => `${s.label} ${values[i]}`).join(", ")}>
        {arcs
          .filter((a) => a.v > 0)
          .map((a) => (
            <circle
              key={series[a.i].label}
              cx="50"
              cy="50"
              r="40"
              fill="none"
              stroke={series[a.i].color}
              strokeWidth="13"
              strokeDasharray={`${Math.max(1, a.length - (alone ? 0 : GAP))} ${CIRCLE}`}
              strokeDashoffset={-a.start}
            >
              <title>{`${series[a.i].label}: ${a.v} of ${total}`}</title>
            </circle>
          ))}
      </svg>
      <p className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
        <span className="text-xl font-semibold">{Math.round((100 * values[0]) / total)}%</span>
        <span className="text-xs text-muted-foreground">{label}</span>
      </p>
    </div>
  );
}

/** A grid of counts, coloured more strongly where there are more. */
export function HeatGrid({ rows, columns }: { rows: Row[]; columns: string[] }) {
  const most = Math.max(1, ...rows.flatMap((r) => r.values));
  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-72 table-fixed border-separate border-spacing-0.5 text-sm">
          <thead>
            <tr className="text-xs text-muted-foreground">
              <td className="w-[30%]" />
              {columns.map((c) => (
                <th key={c} scope="col" className="pb-1 font-normal">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key}>
                <th scope="row" className={cn("pr-2 text-left font-normal", row.strong && "font-semibold")}>
                  {row.href ? (
                    <Link href={row.href} className="hover:text-primary hover:underline">
                      {row.name}
                    </Link>
                  ) : (
                    row.name
                  )}
                </th>
                {row.values.map((v, i) => (
                  <td
                    key={columns[i]}
                    title={`${row.name}, ${columns[i]}: ${v}`}
                    className={cn("h-11 rounded text-center tabular-nums", v === 0 && "text-muted-foreground")}
                    style={{ background: v ? `color-mix(in oklab, var(--chart-in) ${Math.round(12 + (48 * v) / most)}%, var(--card))` : "var(--muted)" }}
                  >
                    {v}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-muted-foreground">Stronger colour means more tickets.</p>
    </div>
  );
}

export type Rate = { key: string; name: string; late: number; count: number; href?: string; strong?: boolean };

const percent = (late: number, count: number) => (count ? (100 * late) / count : 0);

/** The share of each row that is late, against the share of them all. */
export function RateDots({ rows, usual }: { rows: Rate[]; usual: number }) {
  return (
    <div>
      <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <span aria-hidden className="h-3 w-px bg-foreground" />
        Average: {Math.round(usual)}% late
      </p>
      <ul className="mt-3 flex flex-col gap-1 text-sm">
        {rows.map((row) => {
          const share = percent(row.late, row.count);
          const body = (
            <>
              <span className={cn("truncate", row.strong && "font-semibold")} title={row.name}>
                {row.name}
              </span>
              <span aria-hidden className="relative h-6">
                <span className="absolute inset-x-0 top-1/2 h-px bg-border" />
                <span className="absolute top-1/2 left-0 h-0.5 -translate-y-1/2" style={{ width: `${share}%`, background: "var(--chart-late)" }} />
                <span className="absolute inset-y-0 w-px bg-foreground" style={{ left: `${usual}%` }} />
                <span
                  className="absolute top-1/2 size-3 -translate-1/2 rounded-full ring-2 ring-card"
                  style={{ left: `${share}%`, background: "var(--chart-late)" }}
                />
              </span>
              <span className="text-right text-xs text-muted-foreground tabular-nums">
                {Math.round(share)}% ({row.late} of {row.count})
              </span>
            </>
          );
          const shape = "grid grid-cols-[6.5rem_minmax(0,1fr)_5.5rem] items-center gap-4 rounded px-1 sm:grid-cols-[9rem_minmax(0,1fr)_5.5rem]";
          return (
            <li key={row.key || row.name}>
              {row.href ? (
                <Link href={row.href} className={cn(shape, "hover:bg-muted/60")}>
                  {body}
                </Link>
              ) : (
                <div className={shape}>{body}</div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** One tile per row: its size is how many tickets, its colour the share that is late. */
export function Tiles({ rows }: { rows: Rate[] }) {
  const total = rows.reduce((sum, r) => sum + r.count, 0);
  const lines: Rate[][] = [[], []];
  let placed = 0;
  for (const row of rows) {
    lines[placed === 0 || placed + row.count / 2 <= total / 2 ? 0 : 1].push(row);
    placed += row.count;
  }
  return (
    <div>
      <div className="flex h-56 flex-col gap-0.5">
        {lines
          .filter((line) => line.length > 0)
          .map((line, n) => (
            <ul key={n} className="flex min-h-0 gap-0.5" style={{ flex: `${line.reduce((s, r) => s + r.count, 0)} 1 0` }}>
              {line.map((r) => {
                const told = `${r.name}: ${r.count}, ${r.late} late`;
                return (
                  <li
                    key={r.key || r.name}
                    title={told}
                    aria-label={told}
                    className="min-w-0 overflow-hidden rounded p-2 text-sm"
                    style={{
                      flex: `${r.count} 1 0`,
                      background: r.late
                        ? `color-mix(in oklab, var(--chart-late) ${Math.round(10 + 0.5 * percent(r.late, r.count))}%, var(--card))`
                        : "var(--muted)",
                    }}
                  >
                    <span className={cn("block truncate", r.strong && "font-semibold")}>{r.name}</span>
                    <span className="block truncate text-xs tabular-nums">
                      {r.count}, {r.late} late
                    </span>
                  </li>
                );
              })}
            </ul>
          ))}
      </div>
      <p className="mt-2 text-xs text-muted-foreground">A bigger tile has more tickets. A redder one is late more often.</p>
      <Numbers head={["", "Tickets", "Late"]} rows={rows.map((r) => [r.name, r.count, r.late])} />
    </div>
  );
}

const dayText = (day: string) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

/** Open tickets at each day's end, over the tickets opened and finished that day. */
export function FlowChart({ days }: { days: FlowDayOut[] }) {
  const [at, setAt] = useState(days.length - 1);
  const here = Math.min(at, days.length - 1);
  const shown = days[here];
  const most = Math.max(1, ...days.map((d) => d.open_at_end));
  const busiest = Math.max(1, ...days.flatMap((d) => [d.opened, d.finished]));
  const x = (n: number) => ((n + 0.5) / days.length) * 100;
  const y = (v: number) => 96 - (v / most) * 88;
  const line = days.map((d, n) => `${x(n)},${y(d.open_at_end)}`).join(" ");
  const step = (by: number) => setAt(Math.max(0, Math.min(days.length - 1, here + by)));
  return (
    <div>
      <p className="text-sm" aria-live="polite">
        <span className="font-medium">{dayText(shown.day)}</span>
        <span className="text-muted-foreground tabular-nums">
          {`: ${shown.opened} opened, ${shown.finished} finished, ${shown.open_at_end} still open`}
        </span>
      </p>
      <div
        className="mt-3"
        tabIndex={0}
        role="group"
        aria-label="Tickets per day. Use the left and right arrow keys to move between days."
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft") step(-1);
          else if (e.key === "ArrowRight") step(1);
          else return;
          e.preventDefault();
        }}
        onMouseMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          const n = Math.floor(((e.clientX - box.left) / box.width) * days.length);
          setAt(Math.max(0, Math.min(days.length - 1, n)));
        }}
        onMouseLeave={() => setAt(days.length - 1)}
      >
        <p className="text-xs text-muted-foreground">
          Open tickets <span className="tabular-nums">(highest {Math.max(...days.map((d) => d.open_at_end))})</span>
        </p>
        <div className="relative mt-1 h-24 border-b border-border">
          <svg aria-hidden viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 size-full">
            <polygon points={`${x(0)},100 ${line} ${x(days.length - 1)},100`} fill="var(--chart-in)" opacity="0.1" />
            <line x1={x(here)} x2={x(here)} y1="0" y2="100" stroke="var(--border-strong)" vectorEffect="non-scaling-stroke" />
            <polyline points={line} fill="none" stroke="var(--chart-in)" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
          </svg>
          <span
            aria-hidden
            className="absolute size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-card"
            style={{ left: `${x(here)}%`, top: `${y(shown.open_at_end)}%`, background: "var(--chart-in)" }}
          />
        </div>
        <div className="mt-4">
          <Legend
            series={[
              { label: "Opened", color: "var(--chart-in)" },
              { label: "Finished", color: "var(--chart-out)" },
            ]}
          />
        </div>
        <div aria-hidden className="mt-1 flex h-16 items-end border-b border-border">
          {days.map((d, n) => (
            <span key={d.day} className={cn("flex h-full flex-1 items-end justify-center gap-0.5", n === here && "bg-muted/60")}>
              <span className="w-1/4 max-w-3 rounded-t" style={{ height: `${(100 * d.opened) / busiest}%`, background: "var(--chart-in)" }} />
              <span className="w-1/4 max-w-3 rounded-t" style={{ height: `${(100 * d.finished) / busiest}%`, background: "var(--chart-out)" }} />
            </span>
          ))}
        </div>
        <p className="mt-1 flex justify-between text-xs text-muted-foreground">
          <span>{dayText(days[0].day)}</span>
          <span>Today</span>
        </p>
      </div>
      <Numbers
        head={["Day", "Opened", "Finished", "Still open"]}
        rows={days.map((d) => [dayText(d.day), d.opened, d.finished, d.open_at_end])}
      />
    </div>
  );
}
