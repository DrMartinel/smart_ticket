"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Bar, ReportLoading, Stat, Takeaway } from "@/components/reports/shared";
import { Card } from "@/components/ui/card";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState } from "@/components/ui/states";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import type { SummaryOut } from "@/lib/types/generated";

// Security alert counts for managers (F8 BR-F8-01, FR-F8-009): kinds and states, no tickets or people.

const STATES = ["new", "acknowledged", "investigating", "closed"];

export default function SecuritySummaryPage() {
  const user = useRequireAuth();
  const [summary, setSummary] = useState<SummaryOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (user) {
      api
        .get<SummaryOut>("/api/security/summary")
        .then(setSummary)
        .catch(() => setError("Couldn't load the summary."));
    }
  }, [user]);

  if (!user) return null;

  const kinds = [...new Set(summary?.cells.map((c) => c.kind) ?? [])].sort();
  const count = (kind: string, state: string) =>
    summary?.cells.find((c) => c.kind === kind && c.state === state)?.count ?? 0;
  const stateTotal = (state: string) =>
    summary?.cells.filter((c) => c.state === state).reduce((sum, c) => sum + c.count, 0) ?? 0;

  const newAlerts = stateTotal("new");
  const inProgressAlerts = stateTotal("acknowledged") + stateTotal("investigating");
  const closedAlerts = stateTotal("closed");
  const totalAlerts = newAlerts + inProgressAlerts + closedAlerts;
  const openAlerts = newAlerts + inProgressAlerts;

  const byKind = kinds
    .map((kind) => ({
      kind,
      total: STATES.reduce((sum, s) => sum + count(kind, s), 0),
      open: count(kind, "new") + count(kind, "acknowledged") + count(kind, "investigating"),
    }))
    .sort((a, b) => b.total - a.total);
  const maxKind = Math.max(1, ...byKind.map((k) => k.total));

  return (
    <Page className="flex flex-col gap-4">
      <PageHeader
        className="mb-2"
        eyebrow="Admin / Insights"
        title={<>Security alerts · last {summary?.days ?? 30} days</>}
        description={<>Counts only: the alerts themselves are for security (BR-F8-01).</>}
      />
      {error && <ErrorState title={error} />}
      {!error && !summary && <ReportLoading cards={4} />}
      {summary && (
        <>
          <Takeaway
            tone={newAlerts > 0 ? "warn" : openAlerts > 0 ? "warn" : "ok"}
            action={
              <Link href="/admin/reports/security" className="text-primary hover:underline">
                Open security report
              </Link>
            }
          >
            {totalAlerts === 0
              ? `No security alerts recorded in the last ${summary.days} days.`
              : `${totalAlerts} alerts in the last ${summary.days} days (${newAlerts} new, ${inProgressAlerts} in progress, ${closedAlerts} closed).`}
          </Takeaway>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
            <Stat label="Total alerts" value={String(totalAlerts)} note={`last ${summary.days} days`} />
            <Stat label="New" value={String(newAlerts)} tone={newAlerts > 0 ? "warn" : undefined} />
            <Stat label="In progress" value={String(inProgressAlerts)} note="acknowledged or investigating" />
            <Stat label="Closed" value={String(closedAlerts)} />
          </div>

          {byKind.length > 0 && (
            <Card asChild>
              <section className="p-4">
                <h2 className="mb-3 text-sm font-medium">Alerts by kind</h2>
                <div className="flex flex-col gap-2">
                  {byKind.map((k) => (
                    <div key={k.kind} className="grid grid-cols-[160px_minmax(0,1fr)_110px] items-center gap-3 text-sm">
                      <span className="truncate font-mono text-xs">{k.kind}</span>
                      <Bar value={k.total / maxKind} tone={k.open > 0 ? "warn" : "neutral"} />
                      <span className="text-right font-mono text-xs tabular-nums">
                        {k.total} ({k.open} open)
                      </span>
                    </div>
                  ))}
                </div>
              </section>
            </Card>
          )}

          <Card className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Kind</TableHead>
                  {STATES.map((s) => (
                    <TableHead key={s} className="px-4 py-2.5 text-right font-medium">
                      {s}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {kinds.map((k) => (
                  <TableRow key={k}>
                    <TableCell className="num text-xs">{k}</TableCell>
                    {STATES.map((s) => (
                      <TableCell key={s} className="px-4 py-2.5 text-right font-mono tabular-nums">
                        {count(k, s)}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
                {kinds.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={5} className="p-0">
                      <EmptyState compact title="No alerts in the window" />
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </Card>
        </>
      )}
    </Page>
  );
}
