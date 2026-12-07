"use client";

// Reusable Summary finding + chart panels for department overview and workload pages.

import Link from "next/link";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { DEADLINES, HeatGrid, RateDots, Ring, StackedRows, Tiles, type Rate, type Row } from "@/components/ticket/SummaryCharts";
import { Finding } from "@/components/ui/finding";
import { Panel } from "@/components/ui/panel";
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
const ROWS_SHOWN = 8;

const tickets = (n: number) => `${n} ${n === 1 ? "ticket" : "tickets"}`;
const are = (n: number) => (n === 1 ? "is" : "are");

export type SummaryListUrl = (more: Record<string, string>) => string;

/** Fetches open-ticket summary figures across all visible teams or for a single `team`. */
export function useTicketSummary(team?: string): { data: TicketSummaryOut | null; reload: () => void } {
  const [data, setData] = useState<TicketSummaryOut | null>(null);
  const [attempt, setAttempt] = useState(0);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    let current = true;
    setData(null);
    const params = new URLSearchParams({ view: "open" });
    if (team) params.set("team", team);
    api
      .get<TicketSummaryOut>(`/api/tickets/summary?${params}`)
      .then((result) => {
        if (current) setData(result);
      })
      .catch(() => {
        if (current) setData(null);
      });
    return () => {
      current = false;
    };
  }, [team, attempt]);

  return { data, reload };
}

function findingSentence(f: FindingOut, oldest: number, typeName: (key: string) => string): string {
  switch (f.code) {
    case "at_risk_unowned":
      return `${f.count} of the ${f.of} late or due-soon tickets ${f.count === 1 ? "has" : "have"} no owner.`;
    case "late":
      return `${f.count} of ${tickets(f.of)} ${are(f.count)} already late.`;
    case "late_team":
      return `${f.name} is late most often: ${f.count} of its ${tickets(f.of)}.`;
    case "late_type":
      return `${typeName(f.key)} tickets are late most often: ${f.count} of ${f.of}.`;
    case "aging":
      return `${tickets(f.of)} ${are(f.of)} over ${oldest} days old. Most (${f.count}) are in "${STEP_LABEL[f.key] ?? humanize(f.key)}".`;
    default:
      return "";
  }
}

function SummaryPanel({
  title,
  findings,
  calm,
  oldest,
  typeName,
  listOf,
  children,
}: {
  title: string;
  findings: FindingOut[];
  calm: string;
  oldest: number;
  typeName: (key: string) => string;
  listOf: SummaryListUrl;
  children: ReactNode;
}) {
  return (
    <Panel title={title}>
      <div className="mb-4 flex flex-col gap-1.5">
        {findings.length === 0 && <p className="text-sm text-muted-foreground">{calm}</p>}
        {findings.map((f) => (
          <Finding key={f.code} tone={f.tone}>
            {findingSentence(f, oldest, typeName)}{" "}
            {Object.keys(f.filters).length > 0 && (
              <Link href={listOf(f.filters)} className="text-sm font-normal whitespace-nowrap text-primary hover:underline">
                {f.code === "late" ? "Show late and due soon" : "Show in list"}
              </Link>
            )}
          </Finding>
        ))}
      </div>
      {children}
    </Panel>
  );
}

function useSummaryHelpers(data: TicketSummaryOut | null) {
  const { categories } = useCategories();
  const { t } = useI18n();
  const typeName = (key: string) =>
    key ? (categories.find((c) => c.slug === key)?.name ?? humanize(key)) : "Not set";
  const oldest = data?.age_bounds[data.age_bounds.length - 1] ?? 0;
  const found = (...codes: FindingCode[]) => (data?.findings ?? []).filter((f) => codes.includes(f.code));
  const leftOut = (shares: ShareOut[]) =>
    shares.length > ROWS_SHOWN && (
      <p className="mt-2 text-xs text-muted-foreground">The {shares.length - ROWS_SHOWN} smallest are not shown.</p>
    );
  return { t, typeName, oldest, found, leftOut };
}

function toRates(
  shares: ShareOut[],
  nameOf: (s: ShareOut) => string,
  findings: FindingOut[],
  listOf: SummaryListUrl,
  filter?: string,
): Rate[] {
  return shares.slice(0, ROWS_SHOWN).map((s) => ({
    key: s.key,
    name: nameOf(s),
    late: s.late,
    count: s.count,
    href: filter && s.key ? listOf({ [filter]: s.key }) : undefined,
    strong: findings.some((f) => f.key === s.key),
  }));
}

export function DeadlinesPanel({ data, listOf }: { data: TicketSummaryOut | null; listOf: SummaryListUrl }) {
  const { t, typeName, oldest, found, leftOut } = useSummaryHelpers(data);
  if (!data || data.total === 0) return null;

  const notDue = data.total - data.late - (data.due_soon - data.late);
  const byPriority = [...data.by_priority].sort((a, b) => (a.key || "P9").localeCompare(b.key || "P9"));
  const rows: Row[] = byPriority.map((s) => ({
    key: s.key,
    name: s.key ? (PRIORITY_WORD[s.key] ?? s.key) : "Not set",
    values: [s.late, s.due_soon, s.count - s.late - s.due_soon],
    href: s.key ? listOf({ priority: s.key }) : undefined,
  }));

  return (
    <SummaryPanel
      title={t("summary.deadlines")}
      findings={found("at_risk_unowned", "late")}
      calm={t("summary.noLate")}
      oldest={oldest}
      typeName={typeName}
      listOf={listOf}
    >
      <div className="flex flex-wrap items-start gap-x-6 gap-y-4">
        <Ring series={DEADLINES} values={[data.late, data.due_soon - data.late, notDue]} label="late" />
        <div className="min-w-64 flex-1">
          <StackedRows rows={rows.slice(0, ROWS_SHOWN)} series={DEADLINES} />
          {leftOut(byPriority)}
        </div>
      </div>
    </SummaryPanel>
  );
}

export function WhereWaitPanel({ data, listOf }: { data: TicketSummaryOut | null; listOf: SummaryListUrl }) {
  const { t, typeName, oldest, found } = useSummaryHelpers(data);
  if (!data || data.total === 0) return null;

  const bounds = data.age_bounds;
  const ages = [...bounds, 0].map((bound, i) =>
    i === 0
      ? `Under ${bound} ${bound === 1 ? "day" : "days"}`
      : i === bounds.length
        ? `Over ${oldest} days`
        : `${bounds[i - 1]}–${bound} days`,
  );
  const aging = found("aging");

  return (
    <SummaryPanel
      title={t("summary.whereWait")}
      findings={aging}
      calm={`No ticket is over ${oldest} days old.`}
      oldest={oldest}
      typeName={typeName}
      listOf={listOf}
    >
      <HeatGrid
        columns={ages}
        rows={data.ages.map((r) => ({
          key: r.step,
          name: STEP_LABEL[r.step] ?? humanize(r.step),
          values: r.counts,
          href: listOf({ step: r.step }),
          strong: aging.some((f) => f.key === r.step),
        }))}
      />
    </SummaryPanel>
  );
}

export function TeamsRatePanel({ data, listOf }: { data: TicketSummaryOut | null; listOf: SummaryListUrl }) {
  const { t, typeName, oldest, found, leftOut } = useSummaryHelpers(data);
  if (!data || data.total === 0) return null;

  const lateTeam = found("late_team");

  return (
    <SummaryPanel
      title={t("summary.teams")}
      findings={lateTeam}
      calm="No team is late much more than the others."
      oldest={oldest}
      typeName={typeName}
      listOf={listOf}
    >
      <RateDots
        rows={toRates(data.by_team, (s) => s.name || "No team", lateTeam, listOf, "team")}
        usual={data.total ? (100 * data.late) / data.total : 0}
      />
      {leftOut(data.by_team)}
    </SummaryPanel>
  );
}

export function TypesPanel({ data, listOf }: { data: TicketSummaryOut | null; listOf: SummaryListUrl }) {
  const { t, typeName, oldest, found, leftOut } = useSummaryHelpers(data);
  if (!data || data.total === 0) return null;

  const lateType = found("late_type");

  return (
    <SummaryPanel
      title={t("summary.types")}
      findings={lateType}
      calm="No type is late much more than the others."
      oldest={oldest}
      typeName={typeName}
      listOf={listOf}
    >
      <Tiles rows={toRates(data.by_category, (s) => typeName(s.key), lateType, listOf)} />
      {leftOut(data.by_category)}
    </SummaryPanel>
  );
}
