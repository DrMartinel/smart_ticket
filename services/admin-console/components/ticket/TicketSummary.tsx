"use client";

// What a view's tickets show: one finding per panel, with the chart behind it.

import Link from "next/link";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { FlowChart, HeatGrid, RateDots, Ring, StackedRows, Tiles, type Rate, type Row, type Series } from "@/components/ticket/SummaryCharts";
import { Finding } from "@/components/ui/finding";
import { Panel } from "@/components/ui/panel";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { api } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import { humanize } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { FindingCode, FindingOut, ShareOut, TicketSummaryOut } from "@/lib/types/generated";

const PRIORITY_WORD: Record<string, string> = { P1: "Urgent", P2: "High", P3: "Normal", P4: "Low" };
const STEP_LABEL: Record<string, string> = {
  review: "To review",
  take: "Nobody has",
  work: "Being worked on",
  waiting: "Waiting for reply",
};
export const DEADLINES: Series[] = [
  { label: "Late", color: "var(--chart-late)" },
  { label: "Due soon", color: "var(--chart-soon)" },
  { label: "Not due yet", color: "var(--chart-calm)" },
];
// Owners, teams and types shown before the rest are left to the numbers.
const ROWS_SHOWN = 8;

const tickets = (n: number) => `${n} ${n === 1 ? "ticket" : "tickets"}`;
const are = (n: number) => (n === 1 ? "is" : "are");

export default function TicketSummary({
  scope,
  filters,
  query,
  attempt,
  listOf,
}: {
  scope: string;
  filters: string;
  query: string;
  // Changes when the figures should be read again.
  attempt: number;
  /** The address of the list narrowed by more filters. */
  listOf: (more: Record<string, string>) => string;
}) {
  const { categories } = useCategories();
  const { t } = useI18n();
  const [data, setData] = useState<TicketSummaryOut | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    let current = true;
    setFailed(false);
    const params = new URLSearchParams(filters);
    params.set("scope", scope);
    if (query) params.set("q", query);
    api
      .get<TicketSummaryOut>(`/api/tickets/summary?${params}`)
      .then((result) => current && setData(result))
      .catch(() => current && setFailed(true));
    return () => {
      current = false;
    };
  }, [scope, filters, query]);

  useEffect(() => load(), [load, attempt]);

  if (failed) return <ErrorState title={t("summary.loadError")} onRetry={load} />;
  if (!data) return <LoadingState rows={5} label={t("summary.loading")} />;

  const quietFlow = data.flow.every((d) => d.opened + d.finished + d.open_at_end === 0);
  if (data.total === 0 && quietFlow)
    return <EmptyState title={t("summary.emptyTitle")}>{t("summary.emptyDesc")}</EmptyState>;

  const typeName = (key: string) =>
    key ? (categories.find((c) => c.slug === key)?.name ?? humanize(key)) : "Not set";
  const oldest = data.age_bounds[data.age_bounds.length - 1];
  const window = data.flow.length;
  const sentence = (f: FindingOut): string => {
    switch (f.code) {
      case "at_risk_unowned":
        return `${f.count} of the ${f.of} late or due-soon tickets ${f.count === 1 ? "has" : "have"} no owner.`;
      case "late":
        return `${f.count} of ${tickets(f.of)} ${are(f.count)} already late.`;
      case "backlog_growing":
        return `The queue is growing: ${f.count} opened but only ${f.of} finished in ${window} days.`;
      case "backlog_shrinking":
        return `The queue is shrinking: ${f.count} finished and ${f.of} opened in ${window} days.`;
      case "late_team":
        return `${f.name} is late most often: ${f.count} of its ${tickets(f.of)}.`;
      case "late_type":
        return `${typeName(f.key)} tickets are late most often: ${f.count} of ${f.of}.`;
      case "owner_overloaded":
        return `${f.name} has ${tickets(f.count)}. The others have about ${f.of} each.`;
      case "aging":
        return `${tickets(f.of)} ${are(f.of)} over ${oldest} days old. Most (${f.count}) are in "${STEP_LABEL[f.key]}".`;
    }
  };
  const found = (...codes: FindingCode[]) => data.findings.filter((f) => codes.includes(f.code));

  const panel = (title: string, findings: FindingOut[], calm: string, chart: ReactNode) => (
    <Panel title={title}>
      <div className="mb-4 flex flex-col gap-1.5">
        {findings.length === 0 && <p className="text-sm text-muted-foreground">{calm}</p>}
        {findings.map((f) => (
          <Finding key={f.code} tone={f.tone}>
            {sentence(f)}{" "}
            {Object.keys(f.filters).length > 0 && (
              <Link href={listOf(f.filters)} className="text-sm font-normal whitespace-nowrap text-primary hover:underline">
                {f.code === "late" ? "Show late and due soon" : "Show in list"}
              </Link>
            )}
          </Finding>
        ))}
      </div>
      {chart}
    </Panel>
  );

  const leftOut = (shares: ShareOut[]) =>
    shares.length > ROWS_SHOWN && (
      <p className="mt-2 text-xs text-muted-foreground">The {shares.length - ROWS_SHOWN} smallest are not shown.</p>
    );

  const byDeadline = (
    shares: ShareOut[],
    nameOf: (s: ShareOut) => string,
    findings: FindingOut[] = [],
    filter?: string,
  ) => {
    const rows: Row[] = shares.map((s) => ({
      key: s.key,
      name: nameOf(s),
      values: [s.late, s.due_soon, s.count - s.late - s.due_soon],
      href: filter && s.key ? listOf({ [filter]: s.key }) : undefined,
      strong: findings.some((f) => f.key === s.key),
    }));
    return (
      <>
        <StackedRows rows={rows.slice(0, ROWS_SHOWN)} series={DEADLINES} />
        {leftOut(shares)}
      </>
    );
  };

  const bounds = data.age_bounds;
  const ages = [...bounds, 0].map((bound, i) =>
    i === 0
      ? `Under ${bound} ${bound === 1 ? "day" : "days"}`
      : i === bounds.length
        ? `Over ${oldest} days`
        : `${bounds[i - 1]}–${bound} days`,
  );
  const rates = (shares: ShareOut[], nameOf: (s: ShareOut) => string, findings: FindingOut[], filter?: string): Rate[] =>
    shares.slice(0, ROWS_SHOWN).map((s) => ({
      key: s.key,
      name: nameOf(s),
      late: s.late,
      count: s.count,
      href: filter && s.key ? listOf({ [filter]: s.key }) : undefined,
      strong: findings.some((f) => f.key === s.key),
    }));
  const overloaded = found("owner_overloaded");
  const lateTeam = found("late_team");
  const lateType = found("late_type");
  const byPriority = [...data.by_priority].sort((a, b) => (a.key || "P9").localeCompare(b.key || "P9"));
  const notDue = data.total - data.late - (data.due_soon - data.late);

  return (
    <div className="flex flex-col gap-4" data-tour="work-summary">
      <p className="text-lg">
        <span className="font-semibold">{tickets(data.total)}</span>
        <span className="text-muted-foreground">
          {`: ${data.late} late, ${data.due_soon - data.late} due soon, ${notDue} not due yet`}
        </span>
      </p>
      <div className="grid gap-4 lg:grid-cols-2">
        {panel(
          t("summary.deadlines"),
          found("at_risk_unowned", "late"),
          t("summary.noLate"),
          <div className="flex flex-wrap items-start gap-x-6 gap-y-4">
            <Ring series={DEADLINES} values={[data.late, data.due_soon - data.late, notDue]} label="late" />
            <div className="min-w-64 flex-1">
              {byDeadline(byPriority, (s) => (s.key ? (PRIORITY_WORD[s.key] ?? s.key) : "Not set"), [], "priority")}
            </div>
          </div>,
        )}
        {panel(
          t("summary.queueGrowing"),
          found("backlog_growing", "backlog_shrinking"),
          data.flow.length > 0
            ? "About as many tickets are finished as opened."
            : "This chart needs finished tickets too. Clear the step and deadline filters, or open My work or All.",
          data.flow.length > 0 && <FlowChart days={data.flow} />,
        )}
        {panel(
          t("summary.whereWait"),
          found("aging"),
          `No ticket is over ${oldest} days old.`,
          <HeatGrid
            columns={ages}
            rows={data.ages.map((r) => ({
              key: r.step,
              name: STEP_LABEL[r.step] ?? humanize(r.step),
              values: r.counts,
              href: listOf({ step: r.step }),
              strong: found("aging").some((f) => f.key === r.step),
            }))}
          />,
        )}
        {panel(
          t("summary.whoHasWork"),
          overloaded,
          "No one person has far more than the others.",
          byDeadline(data.by_owner, (s) => s.name || "Nobody yet", overloaded, "owner"),
        )}
        {panel(
          t("summary.teams"),
          lateTeam,
          "No team is late much more than the others.",
          <>
            <RateDots rows={rates(data.by_team, (s) => s.name || "No team", lateTeam, "team")} usual={data.total ? (100 * data.late) / data.total : 0} />
            {leftOut(data.by_team)}
          </>,
        )}
        {panel(
          t("summary.types"),
          lateType,
          "No type is late much more than the others.",
          <>
            <Tiles rows={rates(data.by_category, (s) => typeName(s.key), lateType)} />
            {leftOut(data.by_category)}
          </>,
        )}
      </div>
    </div>
  );
}
