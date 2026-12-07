"use client";

import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRequireAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { duration, percent } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Bar, Takeaway } from "@/components/reports/shared";

interface DashboardData {
  quality: {
    override_rate: number | null;
    reroute_rate: number | null;
    refusal_rate: number | null;
    override_rate_by_category: { review_item__ticket__category: string | null; n: number }[];
  };
  hitl_health: {
    queue_depth_by_queue: { queue: string; n: number }[];
    time_in_queue_p50_sec: number | null;
    time_in_queue_p95_sec: number | null;
    approve_rate_per_reviewer: { reviewer__username: string; total: number; approve_rate: number | null; median_time_spent_sec: number | null }[];
  };
  ops: {
    latency_p50_ms: number | null;
    latency_p95_ms: number | null;
    cost_per_ticket_usd: number | null;
    degraded_run_ratio: number | null;
    circuit_open_events: number;
  };
  business: {
    automation_rate_live: number | null;
    automation_rate_would_have: number | null;
    sla_compliance: number | null;
  };
}

function Headline({ label, value, note, warn = false }: { label: string; value: string; note: string; warn?: boolean }) {
  return (
    <Card className="p-5">
      <p className="text-sm text-muted-foreground">{label}</p>
      <p className={`mt-1 text-3xl font-semibold tabular-nums tracking-tight ${warn ? "text-danger" : ""}`}>{value}</p>
      <p className="mt-2 text-xs leading-5 text-muted-foreground">{note}</p>
    </Card>
  );
}

function Rows({
  title,
  action,
  rows,
}: {
  title: string;
  action?: { href: string; label: string };
  rows: { label: string; value: string; note: string; bar?: number | null }[];
}) {
  return (
    <Card asChild>
      <section>
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h2 className="eyebrow">{title}</h2>
          {action && (
            <Link href={action.href} className="text-xs text-primary hover:underline">
              {action.label}
            </Link>
          )}
        </div>
        <dl>
          {rows.map((r) => (
            <div key={r.label} className="grid grid-cols-[minmax(0,1fr)_110px] gap-4 border-b border-border px-5 py-3 last:border-0">
              <div>
                <dt className="text-sm">{r.label}</dt>
                <p className="text-xs text-muted-foreground">{r.note}</p>
                {r.bar !== undefined && (
                  <div className="mt-1.5 max-w-xs">
                    <Bar value={r.bar} tone="primary" />
                  </div>
                )}
              </div>
              <dd className="text-right font-mono text-sm tabular-nums">{r.value}</dd>
            </div>
          ))}
        </dl>
      </section>
    </Card>
  );
}

const WINDOW_DAYS = 30;

export default function DashboardPage() {
  const user = useRequireAuth();
  const { t } = useI18n();
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    api
      .get<DashboardData>(`/api/metrics/dashboard?window_days=${WINDOW_DAYS}`)
      .then(setData)
      .catch(() => setError(t("dashboard.loadError")));
  }, [user, t]);

  if (!user) return null;
  if (error || !data)
    return (
      <Page width="record">
        <PageHeader eyebrow={t("dashboard.eyebrow")} title={t("dashboard.title")} description={t("dashboard.desc", { days: WINDOW_DAYS })} />
        {error ? (
          <ErrorState title={error} onRetry={() => window.location.reload()} />
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3" role="status" aria-label={t("dashboard.loading")}>
            {[0, 1, 2].map((i) => (
              <Card key={i} className="flex flex-col gap-3 p-4">
                <Skeleton className="h-3 w-24" />
                <Skeleton className="h-7 w-16" />
                <Skeleton className="h-3 w-full" />
              </Card>
            ))}
          </div>
        )}
      </Page>
    );

  const waiting = data.hitl_health.queue_depth_by_queue.reduce((sum, q) => sum + q.n, 0);
  const slaLow = data.business.sla_compliance !== null && data.business.sla_compliance < 0.9;
  const degradedHigh = (data.ops.degraded_run_ratio ?? 0) > 0.05 || data.ops.circuit_open_events > 0;
  const rushedCount = data.hitl_health.approve_rate_per_reviewer.filter(
    (r) => r.median_time_spent_sec !== null && r.median_time_spent_sec < 10,
  ).length;

  const takeaway = slaLow
    ? {
        tone: "warn" as const,
        text: `Resolution SLA is ${percent(data.business.sla_compliance)} over the last ${WINDOW_DAYS} days (below the 90% target).`,
        href: "/admin/reports/sla",
        label: "Inspect SLA report",
      }
    : degradedHigh
      ? {
          tone: "warn" as const,
          text: `${percent(data.ops.degraded_run_ratio)} degraded AI runs and ${data.ops.circuit_open_events} circuit-open events in the last ${WINDOW_DAYS} days.`,
          href: "/admin/reports/rollout",
          label: "Inspect rollout",
        }
      : rushedCount > 0
        ? {
            tone: "warn" as const,
            text: `${rushedCount} reviewer${rushedCount === 1 ? "" : "s"} averaged under 10s per review.`,
            href: "/admin/reports/reviewers",
            label: "Inspect reviewers",
          }
        : {
            tone: "ok" as const,
            text: `Operations are healthy over the last ${WINDOW_DAYS} days: ${percent(data.business.sla_compliance)} SLA compliance and ${waiting} tickets waiting in review.`,
            href: "/admin/reports/sla",
            label: "Open reports",
          };

  return (
    <Page width="record" className="flex flex-col gap-4">
      <PageHeader
        className="mb-2"
        eyebrow={t("dashboard.eyebrow")}
        title={t("dashboard.title")}
        description={<>{t("dashboard.desc", { days: WINDOW_DAYS })} ·{" "}
          <Link href="/admin/reports" className="text-primary hover:underline">
            {t("dashboard.reportsLink")}
          </Link></>}
      />

      <Takeaway
        tone={takeaway.tone}
        action={
          <Link href={takeaway.href} className="text-primary hover:underline">
            {takeaway.label}
          </Link>
        }
      >
        {takeaway.text}
      </Takeaway>

      <div className="mb-2 grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        <Headline
          label={t("dashboard.automationLive")}
          value={percent(data.business.automation_rate_live)}
          note={`Carried out without a person. Would have, counting shadow decisions: ${percent(data.business.automation_rate_would_have)}. Not a target (BR-F10-09).`}
        />
        <Headline
          label={t("dashboard.resolutionSla")}
          value={percent(data.business.sla_compliance)}
          warn={slaLow}
          note="Resolution clocks stopped in the period that met their target, in business time; incident-linked tickets excluded (BR-F10-02)."
        />
        <Headline
          label={t("dashboard.waitingReview")}
          value={String(waiting)}
          note={`Half wait under ${duration(data.hitl_health.time_in_queue_p50_sec)}; the slowest 5% wait over ${duration(data.hitl_health.time_in_queue_p95_sec)}.`}
        />
      </div>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Rows
          title={t("dashboard.aiQuality")}
          action={{ href: "/admin/reports/kb", label: "KB & quality →" }}
          rows={[
            { label: "Overridden by a reviewer", value: percent(data.quality.override_rate), bar: data.quality.override_rate, note: "Reviews where the person did something other than approve." },
            { label: "Rerouted", value: percent(data.quality.reroute_rate), bar: data.quality.reroute_rate, note: "Sent to a different team than proposed." },
            { label: "Refused to answer", value: percent(data.quality.refusal_rate), bar: data.quality.refusal_rate, note: "No help page matched well enough, so no answer was attempted." },
          ]}
        />
        <Rows
          title={t("dashboard.system")}
          action={{ href: "/admin/reports/sla", label: "SLA report →" }}
          rows={[
            { label: "Time to triage (median)", value: duration((data.ops.latency_p50_ms ?? 0) / 1000), note: "From submission to a routing decision." },
            { label: "Time to triage (slowest 5%)", value: duration((data.ops.latency_p95_ms ?? 0) / 1000), note: "Cold model loads land here." },
            { label: "AI cost per ticket", value: data.ops.cost_per_ticket_usd === null ? "—" : `$${data.ops.cost_per_ticket_usd.toFixed(4)}`, note: "Model and API spend, averaged." },
            { label: "Degraded runs", value: percent(data.ops.degraded_run_ratio), note: "Runs where part of the AI was down, so a person took over." },
          ]}
        />
      </div>

      <Card asChild>
        <section className="mt-6">
          <div className="flex items-center justify-between border-b border-border px-5 py-3">
            <h2 className="eyebrow">{t("dashboard.reviewers")}</h2>
            <Link href="/admin/reports/reviewers" className="text-xs text-primary hover:underline">
              Reviewers report →
            </Link>
          </div>
          {data.hitl_health.approve_rate_per_reviewer.length === 0 ? (
            <EmptyState compact title={t("dashboard.noReviews")} />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="px-5">{t("dashboard.col.reviewer")}</TableHead>
                  <TableHead className="px-5 text-right">{t("dashboard.col.reviews")}</TableHead>
                  <TableHead className="px-5 text-right">{t("dashboard.col.approved")}</TableHead>
                  <TableHead className="px-5 text-right">{t("dashboard.col.medianTime")}</TableHead>
                  <TableHead className="px-5" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.hitl_health.approve_rate_per_reviewer.map((r) => {
                  const rushed = r.median_time_spent_sec !== null && r.median_time_spent_sec < 10;
                  return (
                    <TableRow key={r.reviewer__username}>
                      <TableCell className="px-5">{r.reviewer__username}</TableCell>
                      <TableCell className="px-5 text-right num tabular-nums">{r.total}</TableCell>
                      <TableCell className="px-5 text-right num tabular-nums">{percent(r.approve_rate)}</TableCell>
                      <TableCell className="px-5 text-right num tabular-nums">{duration(r.median_time_spent_sec)}</TableCell>
                      <TableCell className="px-5 text-xs text-warn">{rushed ? "Under 10 s: may not be reading" : ""}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </section>
      </Card>
    </Page>
  );
}
