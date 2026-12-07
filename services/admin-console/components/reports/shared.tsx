"use client";

import { PageHeader } from "@/components/ui/page-header";

// The Reports section's tabs and building blocks (F10): who sees each tab follows the routes' gates.

import { useEffect, useState, type ReactNode } from "react";
import { api, ApiError, download } from "@/lib/api";
import type { CurrentUser } from "@/lib/auth";
import type { FindingTone } from "@/lib/types/generated";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Finding } from "@/components/ui/finding";
import { Skeleton } from "@/components/ui/states";
import { Table, TableBody, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Input } from "@/components/ui/input";
import { TabNav } from "@/components/TabNav";
import { P, can, canEverywhere } from "@/lib/permissions";
import { cn } from "@/lib/utils";

export type ReportTab =
  | "sla"
  | "reviewers"
  | "kb"
  | "csat"
  | "rollout"
  | "security"
  | "incidents"
  | "notifications"
  | "tags";

const leads = (user: CurrentUser) => (user.teams ?? []).filter((t) => t.role === "lead").map((t) => t.team);
const allTeams = (user: CurrentUser) => canEverywhere(user, P.reportsTeams);
const byDepartment = (user: CurrentUser) => can(user, P.reportsOperations) && !canEverywhere(user, P.reportsOperations);

/** The tabs `user` may open, in display order. */
export function reportTabs(user: CurrentUser): { key: ReportTab; label: string }[] {
  const supervisor = allTeams(user) || leads(user).length > 0 || byDepartment(user);
  const tabs: { key: ReportTab; label: string; show: boolean }[] = [
    { key: "sla", label: "SLA", show: supervisor },
    { key: "reviewers", label: "Reviewers", show: canEverywhere(user, P.reportsOperations) },
    { key: "kb", label: "KB", show: can(user, P.reportsKb) },
    { key: "csat", label: "CSAT", show: supervisor },
    { key: "tags", label: "Tags", show: can(user, P.categoriesRead) || canEverywhere(user, P.reportsOperations) },
    { key: "rollout", label: "Rollout", show: can(user, P.reportsRollout) },
    { key: "security", label: "Security", show: can(user, P.reportsSecurity) },
    { key: "incidents", label: "Incidents", show: can(user, P.reportsIncidents) },
    { key: "notifications", label: "Notifications", show: can(user, P.reportsNotifications) },
  ];
  return tabs.filter((t) => t.show);
}

export function ReportTabs({ user, active }: { user: CurrentUser; active: ReportTab }) {
  return (
    <TabNav
      tabs={reportTabs(user).map((t) => ({ href: `/admin/reports/${t.key}`, label: t.label, active: active === t.key }))}
    />
  );
}

/** The teams a report's team picker offers: every team for a manager, else the ones `user` leads. */
export function pickableTeams(user: CurrentUser, all: string[]): string[] {
  return allTeams(user) ? all : leads(user);
}

export function Stat({ label, value, note, tone }: { label: string; value: string; note?: ReactNode; tone?: "warn" | "danger" | "ok" }) {
  const color = tone === "danger" ? "text-danger" : tone === "warn" ? "text-warn" : tone === "ok" ? "text-ok" : "";
  return (
    <Card className="p-4">
      <p className="eyebrow">{label}</p>
      <p className={`num mt-1.5 text-2xl font-medium ${color}`}>{value}</p>
      {note && <p className="mt-1 text-xs text-muted-foreground">{note}</p>}
    </Card>
  );
}

export function Takeaway({ tone, action, children }: { tone: FindingTone; action?: ReactNode; children: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-card px-4 py-3">
      <Finding tone={tone}>{children}</Finding>
      {action && <div className="shrink-0 text-sm">{action}</div>}
    </div>
  );
}

export function ReportLoading({ cards = 4 }: { cards?: number }) {
  return (
    <div role="status" aria-label="Loading report" className="flex flex-col gap-4">
      <div className={cn("grid grid-cols-1 gap-3", cards === 3 ? "md:grid-cols-3" : "md:grid-cols-4")}>
        {Array.from({ length: cards }, (_, i) => (
          <Card key={i} className="flex flex-col gap-2.5 p-4">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-7 w-16" />
            <Skeleton className="h-3 w-32" />
          </Card>
        ))}
      </div>
      <Card className="flex flex-col gap-3 p-4">
        <Skeleton className="h-4 w-48" />
        <Skeleton className="h-32 w-full" />
      </Card>
    </div>
  );
}

export function Header({ title, note, children }: { title: string; note: string; children?: ReactNode }) {
  return (
    <PageHeader
      className="mb-4"
      eyebrow="Admin / Reports"
      title={title}
      description={note}
      actions={children ? <div className="flex w-full flex-wrap items-end gap-2 sm:w-auto">{children}</div> : undefined}
    />
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1.5 text-sm">
      <span className="text-xs font-medium text-foreground/80">{label}</span>
      {children}
    </label>
  );
}

/** "2026-10" for this month in Asia/Ho_Chi_Minh. */
export function thisMonth(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Ho_Chi_Minh", year: "numeric", month: "2-digit" })
    .format(new Date())
    .slice(0, 7);
}

export function MonthPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <Field label="Month">
      <Input type="month" className="w-40" value={value} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

export function query(params: Record<string, string | number | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
}

export function ExportButton({ path, filename }: { path: string; filename: string }) {
  const [error, setError] = useState(false);
  const run = async () => {
    setError(false);
    try {
      const blob = await download(path);
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = filename;
      link.click();
      URL.revokeObjectURL(link.href);
    } catch {
      setError(true);
    }
  };
  return (
    <div className="flex flex-col items-end">
      <Button variant="outline" onClick={() => void run()}>
        Export CSV
      </Button>
      {error && <span role="alert" className="mt-1 text-xs text-danger">Couldn&apos;t export the CSV. Try again.</span>}
    </div>
  );
}

/** Loads `path` whenever it changes; the error is the server's code and message. */
export function useReport<T>(path: string | null): { data: T | null; error: string | null; loading: boolean } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(path));
  useEffect(() => {
    if (!path) {
      setLoading(false);
      return;
    }
    let live = true;
    setError(null);
    setLoading(true);
    api
      .get<T>(path)
      .then((r) => {
        if (!live) return;
        setData(r);
        setLoading(false);
      })
      .catch((err) => {
        if (!live) return;
        setData(null);
        setError(err instanceof ApiError ? `${err.message}${err.code ? ` (${err.code})` : ""}` : "Couldn't load this report.");
        setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [path]);
  return { data, error, loading };
}

export type BarTone = "ok" | "warn" | "danger" | "neutral" | "primary";

const BAR_TONE: Record<BarTone, string> = {
  ok: "bg-ok",
  warn: "bg-warn",
  danger: "bg-danger",
  primary: "bg-primary",
  neutral: "bg-muted-foreground/45",
};

export function Bar({
  value,
  good,
  tone,
  target,
}: {
  value: number | null;
  good?: boolean;
  tone?: BarTone;
  target?: number;
}) {
  const pct = value === null ? 0 : Math.max(0, Math.min(1, value)) * 100;
  const resolved: BarTone = tone ?? (good ? "ok" : "warn");
  return (
    <div className="relative h-2 w-full rounded-full bg-muted">
      <div className={cn("h-2 rounded-full", BAR_TONE[resolved])} style={{ width: `${pct}%` }} />
      {target !== undefined && (
        <span
          aria-hidden
          title={`Target ${Math.round(target * 100)}%`}
          className="absolute -inset-y-1 w-px bg-foreground/75"
          style={{ left: `${Math.max(0, Math.min(1, target)) * 100}%` }}
        />
      )}
    </div>
  );
}

export interface TrendPoint {
  label: string;
  value: number | null;
  note?: string;
}

export function TrendLine({
  points,
  target,
  targetLabel,
  formatValue = (v) => `${Math.round(v * 100)}%`,
}: {
  points: TrendPoint[];
  target?: number;
  targetLabel?: string;
  formatValue?: (v: number) => string;
}) {
  const valid = points.filter((p): p is TrendPoint & { value: number } => p.value !== null);
  if (valid.length === 0) {
    return <p className="py-6 text-center text-xs text-muted-foreground">No trend data yet.</p>;
  }
  const W = 520;
  const H = 140;
  const PAD_L = 8;
  const PAD_R = 8;
  const PAD_T = 14;
  const PAD_B = 10;
  const plotW = W - PAD_L - PAD_R;
  const plotH = H - PAD_T - PAD_B;
  const maxVal = Math.max(target ?? 0, ...valid.map((p) => p.value), 0.05) * 1.15;
  const xAt = (i: number) =>
    points.length <= 1 ? PAD_L + plotW / 2 : PAD_L + (i / (points.length - 1)) * plotW;
  const yAt = (v: number) => PAD_T + plotH - (Math.max(0, v) / maxVal) * plotH;

  const coords = points
    .map((p, i) => (p.value === null ? null : { x: xAt(i), y: yAt(p.value), p }))
    .filter((c): c is { x: number; y: number; p: TrendPoint & { value: number } } => c !== null);

  const linePath = coords.map((c, idx) => `${idx === 0 ? "M" : "L"} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(" ");
  const areaPath =
    coords.length > 1
      ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(PAD_T + plotH).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(PAD_T + plotH).toFixed(1)} Z`
      : "";
  const targetY = target !== undefined ? yAt(target) : null;
  const midIdx = Math.floor((points.length - 1) / 2);

  return (
    <div>
      <div className="mb-1 flex items-center justify-between text-[11px] text-muted-foreground tabular-nums">
        <span>{formatValue(maxVal)}</span>
        {target !== undefined && targetLabel && <span>{targetLabel}</span>}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="h-36 w-full overflow-visible" role="img" aria-label="Trend over time">
        <line x1={PAD_L} x2={W - PAD_R} y1={PAD_T + plotH} y2={PAD_T + plotH} stroke="var(--border)" strokeWidth="1" />
        {targetY !== null && (
          <line
            x1={PAD_L}
            x2={W - PAD_R}
            y1={targetY}
            y2={targetY}
            stroke="var(--foreground)"
            strokeOpacity="0.45"
            strokeDasharray="4 4"
            strokeWidth="1"
          />
        )}
        {areaPath && <path d={areaPath} fill="var(--primary)" fillOpacity="0.12" />}
        {coords.length > 1 && (
          <path d={linePath} fill="none" stroke="var(--primary)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
        )}
        {coords.map((c) => {
          const overTarget = target !== undefined && c.p.value >= target;
          return (
            <circle
              key={c.p.label}
              cx={c.x}
              cy={c.y}
              r="3.5"
              fill={overTarget ? "var(--warn)" : "var(--primary)"}
              stroke="var(--card)"
              strokeWidth="1.5"
            >
              <title>{`${c.p.label}: ${formatValue(c.p.value)}${c.p.note ? ` (${c.p.note})` : ""}`}</title>
            </circle>
          );
        })}
      </svg>
      <div className="mt-1 flex justify-between text-[11px] text-muted-foreground tabular-nums">
        <span>{points[0]?.label}</span>
        {points.length > 2 && <span>{points[midIdx]?.label}</span>}
        {points.length > 1 && <span>{points[points.length - 1]?.label}</span>}
      </div>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="px-4 py-6 text-center text-sm text-muted-foreground">{children}</p>;
}

const RIGHT_COL_CLASSES = [
  "[&_td:nth-child(1)]:text-right [&_td:nth-child(1)]:font-mono [&_td:nth-child(1)]:tabular-nums",
  "[&_td:nth-child(2)]:text-right [&_td:nth-child(2)]:font-mono [&_td:nth-child(2)]:tabular-nums",
  "[&_td:nth-child(3)]:text-right [&_td:nth-child(3)]:font-mono [&_td:nth-child(3)]:tabular-nums",
  "[&_td:nth-child(4)]:text-right [&_td:nth-child(4)]:font-mono [&_td:nth-child(4)]:tabular-nums",
  "[&_td:nth-child(5)]:text-right [&_td:nth-child(5)]:font-mono [&_td:nth-child(5)]:tabular-nums",
  "[&_td:nth-child(6)]:text-right [&_td:nth-child(6)]:font-mono [&_td:nth-child(6)]:tabular-nums",
  "[&_td:nth-child(7)]:text-right [&_td:nth-child(7)]:font-mono [&_td:nth-child(7)]:tabular-nums",
  "[&_td:nth-child(8)]:text-right [&_td:nth-child(8)]:font-mono [&_td:nth-child(8)]:tabular-nums",
];

export function ReportTable({
  head,
  align,
  children,
}: {
  head: string[];
  align?: ("left" | "right")[];
  children: ReactNode;
}) {
  const bodyAlign = align
    ? align.flatMap((a, i) => (a === "right" && RIGHT_COL_CLASSES[i] ? [RIGHT_COL_CLASSES[i]] : [])).join(" ")
    : "[&_td+td]:text-right [&_td+td]:font-mono [&_td+td]:tabular-nums";
  return (
    <Card className="overflow-x-auto">
      <Table className="min-w-[640px]">
        <TableHeader>
          <TableRow>
            {head.map((h, i) => {
              const isRight = align ? align[i] === "right" : i > 0;
              return (
                <TableHead key={i} className={cn("px-4 py-2.5 font-medium", isRight && "text-right")}>
                  {h}
                </TableHead>
              );
            })}
          </TableRow>
        </TableHeader>
        <TableBody className={cn("[&_td]:px-4 [&_td]:py-2 [&_tr]:border-t [&_tr]:border-border", bodyAlign)}>
          {children}
        </TableBody>
      </Table>
    </Card>
  );
}
