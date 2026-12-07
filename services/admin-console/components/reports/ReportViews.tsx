"use client";

// One view per F10 report; each reads /api/reports/* and exports the same filters as CSV.

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth, type CurrentUser } from "@/lib/auth";
import { duration, percent } from "@/lib/format";
import type {
  ComplianceOut,
  CsatReportOut,
  IncidentReportOut,
  KbReportOut,
  NotificationReportOut,
  ReviewerReportOut,
  RolloutReportOut,
  SecurityReportOut,
  SlaCellOut,
  SlaReportOut,
  SlaTicketPageOut,
  TeamOut,
} from "@/lib/types/generated";
import {
  Bar,
  Empty,
  ExportButton,
  Field,
  Header,
  MonthPicker,
  ReportLoading,
  ReportTable,
  Stat,
  Takeaway,
  TrendLine,
  pickableTeams,
  query,
  thisMonth,
  useReport,
  type BarTone,
} from "./shared";
import { DepartmentPicker, teamNodes, type PickerNode } from "@/components/DepartmentPicker";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Card } from "@/components/ui/card";
import { TableCell, TableRow } from "@/components/ui/table";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { P, can, canEverywhere } from "@/lib/permissions";

function ratio(c: ComplianceOut): string {
  return `${c.met}/${c.met + c.breached}`;
}

function num(v: number | null | undefined, digits = 1): string {
  return v === null || v === undefined ? "—" : v.toFixed(digits);
}

function ppDelta(current: number | null, previous: number | null): string {
  if (current === null || previous === null) return "—";
  const diff = Math.round((current - previous) * 100);
  return `${diff > 0 ? "+" : ""}${diff} pp`;
}

function Failed({ error }: { error: string | null }) {
  return error ? (
    <Alert variant="danger" className="mb-3 text-sm">
      <AlertDescription>{error}</AlertDescription>
    </Alert>
  ) : null;
}

function useTeams(user: CurrentUser): PickerNode[] {
  const [all, setAll] = useState<TeamOut[]>([]);
  useEffect(() => {
    if (!canEverywhere(user, P.reportsTeams)) return;
    api
      .get<TeamOut[]>("/api/teams")
      .then(setAll)
      .catch(() => setAll([]));
  }, [user]);
  const known = new Map(teamNodes(all).map((n) => [n.value, n]));
  const names = new Map((user.teams ?? []).map((t) => [t.team, t.name ?? ""]));
  return pickableTeams(
    user,
    all.map((t) => t.slug),
  ).map((slug) => known.get(slug) ?? { value: slug, code: slug, parent: null, label: names.get(slug) || slug });
}

function TeamPicker({
  user,
  value,
  onChange,
  allowAll,
}: {
  user: CurrentUser;
  value: string;
  onChange: (v: string) => void;
  allowAll: boolean;
}) {
  const teams = useTeams(user);
  return (
    <Field label="Team">
      <DepartmentPicker className="w-48" nodes={teams} value={value} blank={allowAll ? "all" : undefined} onValueChange={onChange} />
    </Field>
  );
}

// ── SLA ──

const SLA_TARGET = 0.9;

function slaTone(rate: number | null): BarTone {
  if (rate === null) return "neutral";
  if (rate < 0.75) return "danger";
  if (rate < SLA_TARGET) return "warn";
  return "ok";
}

function slaStatTone(rate: number | null): "danger" | "warn" | "ok" | undefined {
  if (rate === null) return undefined;
  if (rate < 0.75) return "danger";
  if (rate < SLA_TARGET) return "warn";
  return "ok";
}

function cellHeading(prefix: string, cells: SlaCellOut[]): string {
  const scored = cells.filter((c) => c.resolution.compliance !== null);
  if (scored.length === 0) return prefix;
  const lowest = [...scored].sort((a, b) => (a.resolution.compliance ?? 1) - (b.resolution.compliance ?? 1))[0];
  if ((lowest.resolution.compliance ?? 1) < SLA_TARGET) {
    return `${prefix} — ${lowest.key} lowest at ${percent(lowest.resolution.compliance)}`;
  }
  return `${prefix} — all meeting 90% target`;
}

function Cells({ title, cells, onPick }: { title: string; cells: SlaCellOut[]; onPick: (key: string) => void }) {
  return (
    <Card asChild>
      <section className="mb-4 p-4">
        <h2 className="mb-3 text-sm font-medium">{title}</h2>
        {cells.length === 0 ? (
          <p className="text-xs text-muted-foreground">No clock stopped this month.</p>
        ) : (
          <div className="flex flex-col gap-2">
            {cells.map((c) => (
              <button
                key={c.key}
                type="button"
                className="grid grid-cols-[120px_minmax(0,1fr)_150px] items-center gap-3 text-left text-sm hover:text-primary"
                onClick={() => onPick(c.key)}
              >
                <span className="truncate">{c.key}</span>
                <Bar value={c.resolution.compliance} tone={slaTone(c.resolution.compliance)} target={SLA_TARGET} />
                <span className="text-right font-mono text-xs tabular-nums">
                  {percent(c.resolution.compliance)} ({ratio(c.resolution)})
                </span>
              </button>
            ))}
          </div>
        )}
      </section>
    </Card>
  );
}

export function SlaReport({ user }: { user: CurrentUser }) {
  const [month, setMonth] = useState(thisMonth());
  const [team, setTeam] = useState("");
  const [drill, setDrill] = useState<Record<string, string> | null>(null);
  const q = query({ month, team });
  const { data, error, loading } = useReport<SlaReportOut>(`/api/reports/sla${q}`);
  const tickets = useReport<SlaTicketPageOut>(drill ? `/api/reports/sla/tickets${query({ month, team, ...drill })}` : null);

  const lowestTeam = data?.by_team
    .filter((c) => c.resolution.compliance !== null)
    .sort((a, b) => (a.resolution.compliance ?? 1) - (b.resolution.compliance ?? 1))[0];
  const resRate = data?.resolution.compliance ?? null;
  const slaOff = data ? data.open_overdue_now > 0 || (resRate !== null && resRate < SLA_TARGET) : false;

  return (
    <>
      <Header title="SLA compliance" note="Clocks that stopped in the period: met ÷ (met + late), in business hours.">
        <MonthPicker value={month} onChange={setMonth} />
        <TeamPicker
          user={user}
          value={team}
          onChange={setTeam}
          allowAll={canEverywhere(user, P.reportsTeams) || (user.teams ?? []).filter((t) => t.role === "lead").length > 1}
        />
        <ExportButton path={`/api/reports/sla.csv${q}`} filename={`sla-${month}.csv`} />
      </Header>
      <Failed error={error} />
      {loading && !data && <ReportLoading cards={4} />}
      {data && (
        <>
          <Takeaway
            tone={data.open_overdue_now > 0 || (resRate !== null && resRate < 0.75) ? "danger" : slaOff ? "warn" : "ok"}
            action={
              slaOff ? (
                <Button variant="link" size="inline" onClick={() => setDrill({ state: "breached" })}>
                  View breached tickets
                </Button>
              ) : undefined
            }
          >
            {slaOff
              ? `Resolution SLA is ${percent(resRate)} (target 90%), with ${data.open_overdue_now} open tickets overdue${
                  lowestTeam && (lowestTeam.resolution.compliance ?? 1) < SLA_TARGET
                    ? ` — ${lowestTeam.key} is lowest at ${percent(lowestTeam.resolution.compliance)}`
                    : ""
                }.`
              : `Resolution SLA is ${percent(resRate)}, meeting the 90% target with no open tickets overdue.`}
          </Takeaway>

          <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-4">
            <Stat
              label="Resolution"
              value={percent(data.resolution.compliance)}
              note={`met ${ratio(data.resolution)} · target 90%`}
              tone={slaStatTone(data.resolution.compliance)}
            />
            <Stat
              label="Response"
              value={percent(data.response.compliance)}
              note={`met ${ratio(data.response)} · target 90%`}
              tone={slaStatTone(data.response.compliance)}
            />
            <Stat
              label="Breached now"
              value={String(data.open_overdue_now)}
              note="running past due"
              tone={data.open_overdue_now > 0 ? "danger" : undefined}
            />
            <Stat
              label="Warned in time"
              value={percent(data.breaches_warned_in_time.rate)}
              note={`${data.breaches_warned_in_time.warned}/${data.breaches_warned_in_time.breached} breaches warned`}
            />
          </div>

          <Cells title={cellHeading("By priority", data.by_priority)} cells={data.by_priority} onPick={(k) => setDrill({ priority: k })} />
          <Cells title={cellHeading("By team", data.by_team)} cells={data.by_team} onPick={(k) => setDrill({ team: k })} />
          <Cells title={cellHeading("By category", data.by_category)} cells={data.by_category} onPick={(k) => setDrill({ category: k })} />

          <div className="mb-2 flex flex-wrap items-center gap-3 text-xs">
            <Button variant="link" size="inline" onClick={() => setDrill({ state: "breached" })}>
              Breached tickets
            </Button>
            <Button variant="link" size="inline" onClick={() => setDrill({ state: "excluded" })}>
              Excluded tickets ({data.excluded.linked_incident + data.excluded.no_sla_data})
            </Button>
            {drill && (
              <span className="ml-auto flex items-center gap-2 text-muted-foreground">
                Showing: {Object.entries(drill).map(([k, v]) => `${k}=${v}`).join(", ")}
                <Button variant="ghost" size="sm" className="h-6 px-2 text-xs" onClick={() => setDrill(null)}>
                  Clear
                </Button>
              </span>
            )}
          </div>
          {drill && tickets.data && (
            <ReportTable head={["Ticket", "Team", "Priority", "State", "Stopped at"]} align={["left", "left", "left", "left", "right"]}>
              {tickets.data.items.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={5} className="text-center text-xs text-muted-foreground">
                    No matching tickets.
                  </TableCell>
                </TableRow>
              ) : (
                tickets.data.items.map((t) => (
                  <TableRow key={t.id}>
                    <TableCell>
                      <Link className="text-primary hover:underline" href={`/tickets/${t.public_id}`}>
                        {t.public_id}
                      </Link>
                      <div className="text-xs text-muted-foreground">{t.subject}</div>
                    </TableCell>
                    <TableCell>{t.team ?? "—"}</TableCell>
                    <TableCell>{t.priority ?? "—"}</TableCell>
                    <TableCell>{t.linked_incident ? "incident" : t.state}</TableCell>
                    <TableCell>{t.met_at ? new Date(t.met_at).toLocaleString("vi-VN") : "—"}</TableCell>
                  </TableRow>
                ))
              )}
            </ReportTable>
          )}
          <p className="mt-4 text-xs text-muted-foreground">
            Excluded from SLA: {data.excluded.no_sla_data} without SLA data and {data.excluded.linked_incident} linked to an incident (reported on the Incidents tab).
          </p>
        </>
      )}
    </>
  );
}

// ── Reviewers ──

export function ReviewersReport() {
  const [days, setDays] = useState(30);
  const { data, error, loading } = useReport<ReviewerReportOut>(`/api/reports/reviewers?days=${days}`);

  const flagged = data?.rows.filter((r) => r.flagged) ?? [];
  const totalDecisions = data?.rows.reduce((sum, r) => sum + r.decisions, 0) ?? 0;
  const readTimes = (data?.rows ?? [])
    .map((r) => r.median_seconds)
    .filter((v): v is number => v !== null)
    .sort((a, b) => a - b);
  const overallMedian = readTimes.length > 0 ? readTimes[Math.floor(readTimes.length / 2)] : null;

  return (
    <>
      <Header title="Reviewers" note="Flagged when approval rate is high and reading time is short, once there are enough decisions.">
        <Field label="Window">
          <Select value={String(days)} onValueChange={(v) => setDays(Number(v))}>
            <SelectTrigger className="w-32">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {[7, 30, 90].map((d) => (
                <SelectItem key={d} value={String(d)}>
                  {d} days
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <ExportButton path={`/api/reports/reviewers.csv?days=${days}`} filename="reviewers.csv" />
      </Header>
      <Failed error={error} />
      {loading && !data && <ReportLoading cards={4} />}
      {data && (
        <>
          <Takeaway tone={flagged.length > 0 ? "warn" : "ok"}>
            {flagged.length > 0
              ? `${flagged.length} of ${data.rows.length} active reviewers (${flagged.map((r) => r.username).join(", ")}) may be approving by reflex in the last ${data.days} days.`
              : `No reviewers flagged for rubber-stamping across ${totalDecisions} decisions in the last ${data.days} days.`}
          </Takeaway>

          <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-4">
            <Stat label="Active reviewers" value={String(data.rows.length)} note={`last ${data.days} days`} />
            <Stat label="Total decisions" value={String(totalDecisions)} />
            <Stat
              label="Flagged"
              value={String(flagged.length)}
              note={`≥ ${data.min_decisions_for_flag} decisions, > ${percent(data.approve_rate_max)}`}
              tone={flagged.length > 0 ? "warn" : undefined}
            />
            <Stat label="Median read time" value={duration(overallMedian)} note={`threshold ≥ ${data.median_time_min_sec} s`} />
          </div>

          <Card asChild>
            <section className="mb-4 p-4">
              <h2 className="mb-3 text-sm font-medium">
                Approval rate by reviewer (flag threshold {percent(data.approve_rate_max)})
              </h2>
              {data.rows.length === 0 ? (
                <p className="text-xs text-muted-foreground">No review decisions in the last {data.days} days.</p>
              ) : (
                <div className="flex flex-col gap-2">
                  {data.rows.map((r) => (
                    <div key={r.username} className="grid grid-cols-[120px_minmax(0,1fr)_120px] items-center gap-3 text-sm">
                      <span className="truncate">{r.username}</span>
                      <Bar value={r.approve_rate} tone={r.flagged ? "warn" : "primary"} target={data.approve_rate_max} />
                      <span className="text-right font-mono text-xs tabular-nums">
                        {percent(r.approve_rate)} ({r.decisions})
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </Card>

          <ReportTable
            head={["Reviewer", "Decisions", "Approval rate", "Previous", "Change", "Median time", "Status"]}
            align={["left", "right", "right", "right", "right", "right", "left"]}
          >
            {data.rows.map((r) => (
              <TableRow key={r.username}>
                <TableCell>{r.username}</TableCell>
                <TableCell>{r.decisions}</TableCell>
                <TableCell>{percent(r.approve_rate)}</TableCell>
                <TableCell>{percent(r.previous_approve_rate)}</TableCell>
                <TableCell>{ppDelta(r.approve_rate, r.previous_approve_rate)}</TableCell>
                <TableCell>{duration(r.median_seconds)}</TableCell>
                <TableCell className={r.flagged ? "text-xs text-warn" : "text-xs text-muted-foreground"}>
                  {r.flagged ? "May be approving by reflex" : r.decisions < data.min_decisions_for_flag ? "Not enough decisions yet" : "Normal"}
                </TableCell>
              </TableRow>
            ))}
          </ReportTable>
        </>
      )}
    </>
  );
}

// ── KB ──

export function KbReport() {
  const { data, error, loading } = useReport<KbReportOut>("/api/reports/kb");

  const latest = data?.refusals.at(-1);
  const prev = data?.refusals.at(-2);
  const latestRate = latest?.refusal_rate ?? null;
  const prevRate = prev?.refusal_rate ?? null;
  const highRefusal = latestRate !== null && latestRate >= 0.1;
  const topicEntries = Object.entries(data?.open_by_label ?? {}).sort((a, b) => b[1] - a[1]);
  const maxTopic = Math.max(1, ...topicEntries.map(([, v]) => v));

  return (
    <>
      <Header
        title="KB health"
        note={`Last ${data?.weeks ?? 12} weeks: weekly refusal rate, open gap topics, and closure after publication.`}
      >
        <ExportButton path="/api/reports/kb.csv" filename="kb.csv" />
      </Header>
      <Failed error={error} />
      {loading && !data && <ReportLoading cards={4} />}
      {data && (
        <>
          <Takeaway
            tone={highRefusal || data.graph.stale_edges > 0 ? "warn" : "ok"}
            action={
              <Link href="/kb/gaps" className="text-primary hover:underline">
                Review open gaps
              </Link>
            }
          >
            {highRefusal
              ? `Refusal rate is ${percent(latestRate)} this week (above the 10% target), with ${data.open_clusters} open gap topics.`
              : `Refusal rate is ${percent(latestRate)} this week (within the 10% target); ${data.open_clusters} open gap topics remain.`}
          </Takeaway>

          <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-4">
            <Stat
              label="Refused this week"
              value={percent(latestRate)}
              note={`${ppDelta(latestRate, prevRate)} vs prior week · target < 10%`}
              tone={highRefusal ? "warn" : "ok"}
            />
            <Stat label="Open gap topics" value={String(data.open_clusters)} note="unanswered clusters" />
            <Stat label="Gaps closed" value={String(data.closures.length)} note="pages published" />
            <Stat
              label="Stale graph edges"
              value={String(data.graph.stale_edges)}
              tone={data.graph.stale_edges > 0 ? "warn" : undefined}
              note={`${data.graph.pending_requests} rebuilding · ${data.graph.failed_requests} failed`}
            />
          </div>

          <div className="mb-4 grid gap-4 lg:grid-cols-2">
            <Card asChild>
              <section className="p-4">
                <h2 className="mb-3 text-sm font-medium">
                  Weekly refusal rate ({highRefusal ? "above 10% target" : "below 10% target"})
                </h2>
                <TrendLine
                  points={data.refusals.map((w) => ({
                    label: w.week_start.slice(5),
                    value: w.refusal_rate,
                    note: `${w.refused}/${w.decisions}`,
                  }))}
                  target={0.1}
                  targetLabel="10% target"
                  formatValue={(v) => percent(v)}
                />
              </section>
            </Card>

            <Card asChild>
              <section className="flex flex-col justify-between gap-4 p-4">
                <div>
                  <div className="mb-3 flex items-center justify-between gap-2">
                    <h2 className="text-sm font-medium">Open gaps by topic</h2>
                    <Link href="/kb" className="text-xs text-primary hover:underline">
                      Open help pages
                    </Link>
                  </div>
                  {topicEntries.length === 0 ? (
                    <p className="text-xs text-muted-foreground">No open gap topics.</p>
                  ) : (
                    <div className="flex flex-col gap-2">
                      {topicEntries.slice(0, 6).map(([label, count]) => (
                        <div key={label} className="grid grid-cols-[120px_minmax(0,1fr)_40px] items-center gap-3 text-sm">
                          <span className="truncate">{label}</span>
                          <Bar value={count / maxTopic} tone="primary" />
                          <span className="text-right font-mono text-xs tabular-nums">{count}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                <div className="grid grid-cols-3 gap-2 border-t border-border pt-3 text-xs">
                  <div>
                    <p className="text-muted-foreground">Pages with edges</p>
                    <p className="font-mono font-medium">
                      {data.graph.pages_with_edges} / {data.graph.pages}
                    </p>
                  </div>
                  <div>
                    <p className="text-muted-foreground">Links</p>
                    <p className="font-mono font-medium">{data.graph.edges}</p>
                  </div>
                  <div>
                    <p className="text-muted-foreground">Overrides</p>
                    <p className="font-mono font-medium">
                      {data.graph.hidden + data.graph.added} ({data.graph.hidden} hid · {data.graph.added} add)
                    </p>
                  </div>
                </div>
              </section>
            </Card>
          </div>

          {data.closures.length === 0 ? (
            <Card>
              <Empty>No page has been written from a gap topic yet.</Empty>
            </Card>
          ) : (
            <ReportTable head={["Page", "Before", "After", "Closed", "Window"]} align={["left", "right", "right", "right", "left"]}>
              {data.closures.map((c) => (
                <TableRow key={c.cluster_id}>
                  <TableCell className="font-mono">
                    {c.article_slug ? (
                      <Link href={`/kb/graph/${c.article_slug}`} className="text-primary hover:underline">
                        {c.article_slug}
                      </Link>
                    ) : (
                      c.cluster_id
                    )}
                  </TableCell>
                  <TableCell>{c.before}</TableCell>
                  <TableCell>{c.after}</TableCell>
                  <TableCell>{percent(c.closure, 0)}</TableCell>
                  <TableCell className="text-xs text-muted-foreground">{c.complete ? "Complete (4+ weeks)" : "Less than 4 weeks"}</TableCell>
                </TableRow>
              ))}
            </ReportTable>
          )}
        </>
      )}
    </>
  );
}

// ── CSAT ──

function starTone(star: number): BarTone {
  if (star >= 4) return "ok";
  if (star === 3) return "neutral";
  return "danger";
}

function csatStatTone(mean: number | null): "danger" | "warn" | "ok" | undefined {
  if (mean === null) return undefined;
  if (mean < 3.0) return "danger";
  if (mean < 4.0) return "warn";
  return "ok";
}

export function CsatReport({ user }: { user: CurrentUser }) {
  const [month, setMonth] = useState(thisMonth());
  const [team, setTeam] = useState("");
  const q = query({ month, team });
  const { data, error, loading } = useReport<CsatReportOut>(`/api/reports/csat${q}`);

  const mean = data?.csat.mean ?? null;
  const maxDist = data ? Math.max(1, ...Object.values(data.csat.distribution)) : 1;

  return (
    <>
      <Header title="CSAT" note="Ratings requesters gave resolved tickets in the selected month.">
        <MonthPicker value={month} onChange={setMonth} />
        <TeamPicker user={user} value={team} onChange={setTeam} allowAll />
        <ExportButton path={`/api/reports/csat.csv${q}`} filename={`csat-${month}.csv`} />
      </Header>
      <Failed error={error} />
      {loading && !data && <ReportLoading cards={4} />}
      {data && (
        <>
          <Takeaway
            tone={mean !== null && mean < 3 ? "danger" : (mean !== null && mean < 4) || data.low_rated.length > 0 ? "warn" : "ok"}
          >
            {data.csat.ratings === 0
              ? `No CSAT ratings recorded for ${month}.`
              : `Mean CSAT is ${num(mean, 2)} / 5 across ${data.csat.ratings} ratings (${percent(data.csat.response_rate)} response rate)${
                  data.low_rated.length > 0 ? `; ${data.low_rated.length} low ratings (≤ 2★) need follow-up.` : "."
                }`}
          </Takeaway>

          <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-4">
            <Stat label="Mean CSAT" value={mean === null ? "—" : `${num(mean, 2)} / 5`} note="target ≥ 4.00" tone={csatStatTone(mean)} />
            <Stat label="Ratings" value={String(data.csat.ratings)} note={`of ${data.csat.resolved} resolved`} />
            <Stat label="Response rate" value={percent(data.csat.response_rate)} />
            <Stat
              label="Low ratings (≤ 2★)"
              value={String(data.low_rated.length)}
              tone={data.low_rated.length > 0 ? "danger" : undefined}
            />
          </div>

          <div className="mb-4 grid gap-4 lg:grid-cols-2">
            <Card asChild>
              <section className="p-4">
                <h2 className="mb-3 text-sm font-medium">Rating distribution</h2>
                <div className="flex flex-col gap-2">
                  {["5", "4", "3", "2", "1"].map((s) => (
                    <div key={s} className="grid grid-cols-[28px_minmax(0,1fr)_48px] items-center gap-3 text-xs">
                      <span>{s}★</span>
                      <Bar value={(data.csat.distribution[s] ?? 0) / maxDist} tone={starTone(Number(s))} />
                      <span className="text-right font-mono tabular-nums">{data.csat.distribution[s] ?? 0}</span>
                    </div>
                  ))}
                </div>
              </section>
            </Card>

            <Card asChild>
              <section className="p-4">
                <h2 className="mb-3 text-sm font-medium">CSAT by team</h2>
                {data.by_team.length === 0 ? (
                  <p className="text-xs text-muted-foreground">No per-team breakdown for this filter.</p>
                ) : (
                  <div className="flex flex-col gap-2">
                    {data.by_team.map((t) => (
                      <div key={t.team} className="grid grid-cols-[120px_minmax(0,1fr)_96px] items-center gap-3 text-sm">
                        <span className="truncate">{t.team}</span>
                        <Bar
                          value={t.csat.mean !== null ? t.csat.mean / 5 : null}
                          tone={t.csat.mean === null ? "neutral" : t.csat.mean >= 4 ? "ok" : t.csat.mean >= 3 ? "warn" : "danger"}
                          target={0.8}
                        />
                        <span className="text-right font-mono text-xs tabular-nums">
                          {num(t.csat.mean, 2)} ({t.csat.ratings})
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </Card>
          </div>

          <Card asChild>
            <section className="p-4">
              <h2 className="eyebrow mb-2 !text-foreground/80">Low ratings (personal data masked)</h2>
              {data.low_rated.length === 0 ? (
                <p className="text-xs text-muted-foreground">None.</p>
              ) : (
                <ul className="divide-y divide-border text-sm">
                  {data.low_rated.map((r) => (
                    <li key={`${r.ticket_public_id}-${r.rated_at}`} className="py-2 first:pt-0 last:pb-0">
                      <Link href={`/tickets/${r.ticket_public_id}`} className="font-mono text-xs text-primary hover:underline">
                        {r.ticket_public_id}
                      </Link>{" "}
                      · {r.score}★ · {r.team ?? "—"}
                      <p className="mt-0.5 text-muted-foreground">{r.comment}</p>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </Card>
        </>
      )}
    </>
  );
}

// ── Rollout readiness ──

export function RolloutReport() {
  const { data, error, loading } = useReport<RolloutReportOut>("/api/reports/rollout");

  const branches = data?.branches ?? [];
  const liveCount = branches.filter((b) => b.live).length;
  const readyCount = branches.filter((b) => b.gates.length > 0 && b.gates.every((g) => g.met)).length;
  const allReady = branches.length > 0 && readyCount === branches.length;

  return (
    <>
      <Header title="Rollout readiness" note={`Last ${data?.days ?? 30} days. The same figures the rollout gates read.`}>
        <ExportButton path="/api/reports/rollout.csv" filename="rollout.csv" />
      </Header>
      <Failed error={error} />
      {loading && !data && <ReportLoading cards={4} />}
      {data && (
        <>
          <Takeaway
            tone={allReady ? "ok" : "warn"}
            action={
              <Link href="/admin/settings/rollout" className="text-primary hover:underline">
                Open rollout controls
              </Link>
            }
          >
            {allReady
              ? `All ${branches.length} branches meet their readiness gates (${liveCount} live).`
              : `${readyCount} of ${branches.length} branches meet all readiness gates; ${liveCount} currently live.`}
          </Takeaway>

          <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-4">
            <Stat label="Branches live" value={`${liveCount} / ${branches.length}`} />
            <Stat label="All gates met" value={`${readyCount} / ${branches.length}`} tone={allReady ? "ok" : "warn"} />
            <Stat label="Automation live" value={percent(data.automation.live_rate)} note="not a target" />
            <Stat label="Would-have" value={percent(data.automation.would_have_rate)} note="not a target" />
          </div>

          <Card asChild>
            <section className="mb-4 p-4">
              <h2 className="mb-3 text-sm font-medium">Gate readiness by branch</h2>
              <div className="flex flex-col gap-2">
                {branches.map((b) => {
                  const met = b.gates.filter((g) => g.met).length;
                  const total = b.gates.length;
                  return (
                    <div key={b.branch} className="grid grid-cols-[160px_minmax(0,1fr)_90px] items-center gap-3 text-sm">
                      <span className="truncate font-mono text-xs">{b.branch}</span>
                      <Bar value={total > 0 ? met / total : 0} tone={total > 0 && met === total ? "ok" : "warn"} />
                      <span className="text-right font-mono text-xs tabular-nums">
                        {met}/{total} gates
                      </span>
                    </div>
                  );
                })}
              </div>
            </section>
          </Card>

          <ReportTable head={["Branch", "Mode", "Agreement", "Reviewed", "Coverage", "Gates met"]} align={["left", "left", "right", "right", "right", "right"]}>
            {branches.map((b) => (
              <TableRow key={b.branch}>
                <TableCell className="font-mono">{b.branch}</TableCell>
                <TableCell>{b.live ? "live" : "shadow"}</TableCell>
                <TableCell>{percent(b.agreement.rate)}</TableCell>
                <TableCell>
                  {b.agreement.agreed}/{b.agreement.decided}
                </TableCell>
                <TableCell>{percent(b.coverage)}</TableCell>
                <TableCell>
                  {b.gates.filter((g) => g.met).length}/{b.gates.length}
                </TableCell>
              </TableRow>
            ))}
          </ReportTable>
        </>
      )}
    </>
  );
}

// ── Security ──

export function SecurityReport() {
  const { user } = useAuth();
  const [month, setMonth] = useState(thisMonth());
  const { data, error, loading } = useReport<SecurityReportOut>(`/api/reports/security?month=${month}`);

  const openTotal = data?.by_kind.reduce((sum, k) => sum + k.open, 0) ?? 0;
  const topKind = data ? [...data.by_kind].sort((a, b) => b.count - a.count)[0] : undefined;
  const maxKind = data ? Math.max(1, ...data.by_kind.map((k) => k.count)) : 1;

  return (
    <>
      <Header title="Security" note="Managers see counts by kind only; the alerts themselves are for security.">
        <MonthPicker value={month} onChange={setMonth} />
        <ExportButton path={`/api/reports/security.csv?month=${month}`} filename={`security-${month}.csv`} />
      </Header>
      <Failed error={error} />
      {loading && !data && <ReportLoading cards={3} />}
      {data && (
        <>
          <Takeaway
            tone={openTotal > 0 ? "warn" : "ok"}
            action={
              can(user, P.securityQueue) ? (
                <Link href="/security/alerts" className="text-primary hover:underline">
                  Open alerts queue
                </Link>
              ) : undefined
            }
          >
            {data.total === 0
              ? `No security alerts recorded in ${month}.`
              : `${data.total} security alerts in ${month} (${openTotal} still open)${
                  topKind ? `; most frequent kind is ${topKind.kind} (${topKind.count}).` : "."
                }`}
          </Takeaway>

          <div className={`mb-4 grid grid-cols-1 gap-3 ${data.detail ? "md:grid-cols-4" : "md:grid-cols-3"}`}>
            <Stat label="Alerts" value={String(data.total)} note={month} />
            {data.detail ? (
              <>
                <Stat label="Ack p50" value={duration(data.ack_p50_sec)} note={`p90 ${duration(data.ack_p90_sec)}`} />
                <Stat label="Ack in target (K12)" value={`${data.ack_in_target ?? 0}/${data.acknowledged ?? 0}`} />
                <Stat label="False positive" value={percent(data.false_positive_rate)} note={`${data.false_positive ?? 0}/${data.closed ?? 0} closed`} />
              </>
            ) : (
              <>
                <Stat label="Still open" value={String(openTotal)} tone={openTotal > 0 ? "warn" : undefined} />
                <Stat label="Alert kinds" value={String(data.by_kind.length)} />
              </>
            )}
          </div>

          <Card asChild>
            <section className="mb-4 p-4">
              <h2 className="mb-3 text-sm font-medium">Alerts by kind</h2>
              {data.by_kind.length === 0 ? (
                <p className="text-xs text-muted-foreground">No alerts in {month}.</p>
              ) : (
                <div className="flex flex-col gap-2">
                  {data.by_kind.map((k) => (
                    <div key={k.kind} className="grid grid-cols-[160px_minmax(0,1fr)_110px] items-center gap-3 text-sm">
                      <span className="truncate font-mono text-xs">{k.kind}</span>
                      <Bar value={k.count / maxKind} tone={k.open > 0 ? "warn" : "neutral"} />
                      <span className="text-right font-mono text-xs tabular-nums">
                        {k.count} ({k.open} open)
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </Card>

          <ReportTable head={["Kind", "Total", "Open", "% of total"]} align={["left", "right", "right", "right"]}>
            {data.by_kind.map((k) => (
              <TableRow key={k.kind}>
                <TableCell className="font-mono">{k.kind}</TableCell>
                <TableCell>{k.count}</TableCell>
                <TableCell>{k.open}</TableCell>
                <TableCell>{data.total > 0 ? percent(k.count / data.total) : "—"}</TableCell>
              </TableRow>
            ))}
          </ReportTable>
        </>
      )}
    </>
  );
}

// ── Incidents ──

export function IncidentsReport() {
  const [month, setMonth] = useState(thisMonth());
  const { data, error, loading } = useReport<IncidentReportOut>(`/api/reports/incidents?month=${month}`);

  const broadcastMiss = (data?.first_broadcast_p50_sec ?? 0) > 900;
  const pending = data ? Math.max(0, data.detected - data.confirmed - data.dismissed) : 0;

  return (
    <>
      <Header title="Incidents" note="Time to confirm, time to the first broadcast, and the unlink rate (detector precision).">
        <MonthPicker value={month} onChange={setMonth} />
        <ExportButton path={`/api/reports/incidents.csv?month=${month}`} filename={`incidents-${month}.csv`} />
      </Header>
      <Failed error={error} />
      {loading && !data && <ReportLoading cards={4} />}
      {data && (
        <>
          <Takeaway
            tone={broadcastMiss ? "danger" : (data.unlink_rate ?? 0) > 0.2 ? "warn" : "ok"}
            action={
              <Link href="/incidents" className="text-primary hover:underline">
                Open incidents
              </Link>
            }
          >
            {data.detected === 0
              ? `No incidents detected in ${month}.`
              : `${data.confirmed} of ${data.detected} detected incidents confirmed (${data.linked_tickets} linked tickets); first broadcast p50 is ${duration(
                  data.first_broadcast_p50_sec,
                )} (target ≤ 15 min).`}
          </Takeaway>

          <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-4">
            <Stat
              label="Confirmed incidents"
              value={String(data.confirmed)}
              note={`of ${data.detected} detected · ${data.dismissed} dismissed`}
            />
            <Stat label="Linked tickets" value={String(data.linked_tickets)} />
            <Stat
              label="First broadcast (p50)"
              value={duration(data.first_broadcast_p50_sec)}
              note={`p90 ${duration(data.first_broadcast_p90_sec)} · target ≤ 15 min`}
              tone={broadcastMiss ? "danger" : undefined}
            />
            <Stat
              label="Detector unlink rate"
              value={percent(data.unlink_rate)}
              note={`${data.links_unlinked}/${data.links_created} links`}
              tone={(data.unlink_rate ?? 0) > 0.2 ? "warn" : undefined}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card asChild>
              <section className="p-4">
                <h2 className="mb-3 text-sm font-medium">Detection outcomes</h2>
                {data.detected === 0 ? (
                  <p className="text-xs text-muted-foreground">No incidents detected in {month}.</p>
                ) : (
                  <div className="flex flex-col gap-2">
                    <div className="grid grid-cols-[100px_minmax(0,1fr)_56px] items-center gap-3 text-sm">
                      <span>Confirmed</span>
                      <Bar value={data.confirmed / data.detected} tone="ok" />
                      <span className="text-right font-mono text-xs tabular-nums">{data.confirmed}</span>
                    </div>
                    <div className="grid grid-cols-[100px_minmax(0,1fr)_56px] items-center gap-3 text-sm">
                      <span>Dismissed</span>
                      <Bar value={data.dismissed / data.detected} tone="neutral" />
                      <span className="text-right font-mono text-xs tabular-nums">{data.dismissed}</span>
                    </div>
                    {pending > 0 && (
                      <div className="grid grid-cols-[100px_minmax(0,1fr)_56px] items-center gap-3 text-sm">
                        <span>Pending</span>
                        <Bar value={pending / data.detected} tone="warn" />
                        <span className="text-right font-mono text-xs tabular-nums">{pending}</span>
                      </div>
                    )}
                  </div>
                )}
              </section>
            </Card>

            <Card asChild>
              <section className="p-4">
                <h2 className="mb-3 text-sm font-medium">Response speed vs 15 min broadcast target</h2>
                <dl className="divide-y divide-border text-sm">
                  <div className="flex items-center justify-between py-2 first:pt-0">
                    <dt className="text-muted-foreground">Time to confirm (p50)</dt>
                    <dd className="font-mono tabular-nums">{duration(data.confirm_p50_sec)}</dd>
                  </div>
                  <div className="flex items-center justify-between py-2">
                    <dt className="text-muted-foreground">First broadcast (p50)</dt>
                    <dd className="font-mono tabular-nums">{duration(data.first_broadcast_p50_sec)}</dd>
                  </div>
                  <div className="flex items-center justify-between py-2 last:pb-0">
                    <dt className="text-muted-foreground">First broadcast (p90)</dt>
                    <dd className="font-mono tabular-nums">{duration(data.first_broadcast_p90_sec)}</dd>
                  </div>
                </dl>
              </section>
            </Card>
          </div>
        </>
      )}
    </>
  );
}

// ── Notifications ──

export function NotificationsReport() {
  const [days, setDays] = useState(7);
  const { data, error, loading } = useReport<NotificationReportOut>(`/api/reports/notifications?days=${days}`);

  const totalMessages = data?.channels.reduce((sum, c) => sum + c.messages, 0) ?? 0;
  const totalDelivered = data?.channels.reduce((sum, c) => sum + c.delivered, 0) ?? 0;
  const totalFailed = data?.channels.reduce((sum, c) => sum + c.failed, 0) ?? 0;
  const deliveryRate = totalMessages > 0 ? totalDelivered / totalMessages : null;
  const worstLatency = (data?.channels ?? []).reduce<number | null>(
    (worst, c) => (c.latency_p95_sec !== null && (worst === null || c.latency_p95_sec > worst) ? c.latency_p95_sec : worst),
    null,
  );
  const deliveryTone =
    deliveryRate === null ? undefined : deliveryRate < 0.95 ? "danger" : deliveryRate < 0.99 ? "warn" : "ok";

  return (
    <>
      <Header title="Notifications" note="p95 delay from creation to sending, and failures by channel.">
        <Field label="Window">
          <Select value={String(days)} onValueChange={(v) => setDays(Number(v))}>
            <SelectTrigger className="w-32">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {[1, 7, 30].map((d) => (
                <SelectItem key={d} value={String(d)}>
                  {d} {d === 1 ? "day" : "days"}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <ExportButton path={`/api/reports/notifications.csv?days=${days}`} filename="notifications.csv" />
      </Header>
      <Failed error={error} />
      {loading && !data && <ReportLoading cards={4} />}
      {data && (
        <>
          <Takeaway
            tone={totalFailed > 0 ? (deliveryTone === "danger" ? "danger" : "warn") : "ok"}
            action={
              <Link href="/admin/settings/deliveries" className="text-primary hover:underline">
                Open delivery log
              </Link>
            }
          >
            {totalMessages === 0
              ? `No notifications sent in the last ${data.days} ${data.days === 1 ? "day" : "days"}.`
              : totalFailed > 0
                ? `${percent(deliveryRate)} delivered (${totalFailed} failed of ${totalMessages}) in the last ${data.days} ${data.days === 1 ? "day" : "days"}.`
                : `All ${totalMessages} notifications delivered with zero failures in the last ${data.days} ${data.days === 1 ? "day" : "days"}.`}
          </Takeaway>

          <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-4">
            <Stat label="Messages" value={String(totalMessages)} note={`last ${data.days} ${data.days === 1 ? "day" : "days"}`} />
            <Stat label="Delivery rate" value={percent(deliveryRate)} note={`${totalDelivered}/${totalMessages} sent`} tone={deliveryTone} />
            <Stat label="Failed" value={String(totalFailed)} tone={totalFailed > 0 ? "danger" : undefined} />
            <Stat label="Worst p95 delay" value={duration(worstLatency)} />
          </div>

          <Card asChild>
            <section className="mb-4 p-4">
              <h2 className="mb-3 text-sm font-medium">Delivery rate by channel</h2>
              {data.channels.length === 0 ? (
                <p className="text-xs text-muted-foreground">No channel activity in this window.</p>
              ) : (
                <div className="flex flex-col gap-2">
                  {data.channels.map((c) => {
                    const rate = c.messages > 0 ? c.delivered / c.messages : null;
                    return (
                      <div key={c.channel} className="grid grid-cols-[120px_minmax(0,1fr)_140px] items-center gap-3 text-sm">
                        <span className="truncate font-mono text-xs">{c.channel}</span>
                        <Bar value={rate} tone={c.failed === 0 ? "ok" : "danger"} />
                        <span className="text-right font-mono text-xs tabular-nums">
                          {percent(rate)} ({c.delivered}/{c.messages})
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </Card>

          <ReportTable
            head={["Channel", "Messages", "Sent", "Failed", "Delivery rate", "p95 delay"]}
            align={["left", "right", "right", "right", "right", "right"]}
          >
            {data.channels.map((c) => (
              <TableRow key={c.channel}>
                <TableCell className="font-mono">{c.channel}</TableCell>
                <TableCell>{c.messages}</TableCell>
                <TableCell>{c.delivered}</TableCell>
                <TableCell className={c.failed ? "text-danger" : ""}>{c.failed}</TableCell>
                <TableCell>{c.messages > 0 ? percent(c.delivered / c.messages) : "—"}</TableCell>
                <TableCell>{duration(c.latency_p95_sec)}</TableCell>
              </TableRow>
            ))}
          </ReportTable>
        </>
      )}
    </>
  );
}
