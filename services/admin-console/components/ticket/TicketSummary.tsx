"use client";

// The figures of a view's tickets: what they need next, and how they split.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Card } from "@/components/ui/card";
import { Panel } from "@/components/ui/panel";
import { ErrorState, LoadingState } from "@/components/ui/states";
import { api } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import { humanize } from "@/lib/format";
import { statusText } from "@/lib/next-step";
import type { ShareOut, TicketSummaryOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const PRIORITY_WORD: Record<string, string> = { P1: "Urgent", P2: "High", P3: "Normal", P4: "Low" };
const STEP_LABEL: [string, string][] = [
  ["review", "To review"],
  ["take", "Nobody has"],
  ["work", "Being worked on"],
  ["waiting", "Waiting for a reply"],
];

export default function TicketSummary({
  view,
  filters,
  query,
  attempt,
  listOf,
}: {
  view: string;
  filters: string;
  query: string;
  // Changes when the figures should be read again.
  attempt: number;
  /** The address of the list narrowed by one more filter. */
  listOf: (filter: string, value: string) => string;
}) {
  const { categories } = useCategories();
  const [data, setData] = useState<TicketSummaryOut | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    let current = true;
    setFailed(false);
    const params = new URLSearchParams(filters);
    params.set("view", view);
    if (query) params.set("q", query);
    api
      .get<TicketSummaryOut>(`/api/tickets/summary?${params}`)
      .then((result) => current && setData(result))
      .catch(() => current && setFailed(true));
    return () => {
      current = false;
    };
  }, [view, filters, query]);

  useEffect(() => load(), [load, attempt]);

  if (failed) return <ErrorState title="Couldn't load the summary" onRetry={load} />;
  if (!data) return <LoadingState rows={5} label="Loading the summary" />;

  const figure = (label: string, count: number, href?: string, note?: string) => {
    const body = (
      <Card className={cn("h-full px-4 py-3", href && "transition-colors hover:border-border-strong")}>
        <p className="text-sm text-muted-foreground">{label}</p>
        <p className="num mt-1 text-2xl font-medium">{count}</p>
        {note && <p className="text-xs text-danger">{note}</p>}
      </Card>
    );
    return href ? (
      <Link key={label} href={href} aria-label={`${label}: ${count}`}>
        {body}
      </Link>
    ) : (
      <div key={label}>{body}</div>
    );
  };

  const split = (title: string, rows: ShareOut[], nameOf: (row: ShareOut) => string, filter?: string) => (
    <Panel title={title}>
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No tickets.</p>
      ) : (
        <ul className="flex flex-col gap-2.5 text-sm">
          {rows.map((row) => {
            const name = nameOf(row);
            const body = (
              <>
                <span className="flex justify-between gap-3">
                  <span className="min-w-0 truncate">{name}</span>
                  <span className="num text-muted-foreground">{row.count}</span>
                </span>
                <span aria-hidden className="mt-1 block h-1.5 overflow-hidden rounded-full bg-muted">
                  <span className="block h-full rounded-full bg-primary" style={{ width: `${(100 * row.count) / data.total}%` }} />
                </span>
              </>
            );
            return (
              <li key={`${row.key}:${row.name}`}>
                {filter && row.key ? (
                  <Link href={listOf(filter, row.key)} className="block hover:text-primary">
                    {body}
                  </Link>
                ) : (
                  body
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );

  return (
    <div className="flex flex-col gap-5" data-tour="work-summary">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
        {figure("Tickets", data.total)}
        {figure("Late or due soon", data.due_soon, listOf("due_soon", "true"), data.late > 0 ? `${data.late} late` : undefined)}
        {STEP_LABEL.map(([step, label]) => figure(label, data.by_step[step] ?? 0, listOf("step", step)))}
      </div>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {split("Status", data.by_status, (r) => statusText(r.name || humanize(r.key)))}
        {split("Priority", data.by_priority, (r) => (r.key ? `${r.key} ${PRIORITY_WORD[r.key] ?? ""}` : "Not set"), "priority")}
        {split("Owner", data.by_owner, (r) => r.name || "Nobody yet")}
        {split("Team", data.by_team, (r) => r.name || "No team", "team")}
        {split("Type", data.by_category, (r) => (r.key ? (categories.find((c) => c.slug === r.key)?.name ?? humanize(r.key)) : "Not set"))}
      </div>
    </div>
  );
}
