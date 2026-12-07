"use client";

// Every team the user may see: what stands out across them, whether their queue is growing, and each team,
// the hardest pressed first.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Users } from "lucide-react";
import { findingText } from "@/components/teams/findings";
import { DEADLINES, FlowChart } from "@/components/ticket/SummaryCharts";
import { DeadlinesPanel, TeamsRatePanel, TypesPanel, WhereWaitPanel, useTicketSummary } from "@/components/ticket/SummaryPanels";
import { Stat } from "@/components/reports/shared";
import { Finding } from "@/components/ui/finding";
import { Panel } from "@/components/ui/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { P, can } from "@/lib/permissions";
import type { TeamLoadOut, TeamsOverviewOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const each = (n: number) => n.toFixed(1).replace(/\.0$/, "");
const FINDINGS_SHOWN = 8;
const idle = (t: TeamLoadOut) => t.members === 0 && t.open === 0 && t.opened === 0;

export default function TeamsPage() {
  const user = useRequireAuth();
  const router = useRouter();
  const [data, setData] = useState<TeamsOverviewOut | null>(null);
  const { data: summary } = useTicketSummary();
  const [failed, setFailed] = useState(false);
  const [allFindings, setAllFindings] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    api
      .get<TeamsOverviewOut>("/api/teams/overview")
      .then((all) => (all.teams.length === 1 ? router.replace(`/teams/${all.teams[0].slug}/workload`) : setData(all)))
      .catch(() => setFailed(true));
  }, [router]);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  if (!user) return null;

  const teams = data?.teams.filter((t) => !idle(t)) ?? null;
  const quiet = data ? data.teams.length - (teams?.length ?? 0) : 0;
  const most = Math.max(1, ...(teams ?? []).map((t) => t.per_person ?? 0));
  const total = (k: "open" | "late" | "due_soon" | "available" | "members") => (teams ?? []).reduce((n, t) => n + t[k], 0);
  const findings = data?.findings ?? [];
  const shownFindings = allFindings ? findings : findings.slice(0, FINDINGS_SHOWN);
  const tickets = (more: Record<string, string>) =>
    `/tickets?${new URLSearchParams({ scope: more.team ? `team:${more.team}` : "everyone", ...more })}`;
  const listOf = (more: Record<string, string>) =>
    `/tickets?${new URLSearchParams({ scope: "everyone", layout: "list", ...more })}`;

  return (
    <Page className="flex flex-col gap-4">
      <PageHeader
        className="mb-0"
        eyebrow="Workspace / Teams"
        title="All teams"
        description="How much work each available person has. The hardest pressed team comes first."
      />
      {failed ? (
        <ErrorState title="Couldn't load the teams" onRetry={load} />
      ) : !data || !teams ? (
        <LoadingState rows={6} label="Loading the teams" />
      ) : data.teams.length === 0 ? (
        <Card>
          <EmptyState
            icon={Users}
            title={can(user, P.teamsManage) ? "There are no teams yet" : "You're not in a team yet"}
            action={
              can(user, P.teamsManage) && (
                <Button asChild>
                  <Link href="/admin/settings/departments">Set up departments</Link>
                </Button>
              )
            }
          >
            {can(user, P.teamsManage)
              ? "Give a department categories under Departments; tickets in those categories go to its queue."
              : "Ask a manager or your team lead to add you to a team."}
          </EmptyState>
        </Card>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-4">
            <Stat label="Open tickets" value={String(total("open"))} note={`across ${teams.length} active teams`} />
            <Stat
              label="Late"
              value={String(total("late"))}
              tone={total("late") > 0 ? "danger" : undefined}
              note="past SLA deadline"
            />
            <Stat
              label="Due soon"
              value={String(total("due_soon"))}
              tone={total("due_soon") > 0 ? "warn" : undefined}
              note="approaching SLA deadline"
            />
            <Stat
              label="Staff available"
              value={`${total("available")} / ${total("members")}`}
              tone={total("available") === 0 && total("members") > 0 ? "danger" : undefined}
              note="for ticket assignment"
            />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="What stands out" data-tour="teams-findings">
              <div className="flex flex-col gap-2">
                {findings.length === 0 && <p className="text-sm text-muted-foreground">Nothing unusual. Every team is keeping up.</p>}
                {shownFindings.map((f) => {
                  const more: Record<string, string> | null =
                    f.code === "late" ? { team: f.team, due_soon: "true" } : f.user ? { team: f.team, owner: f.user } : null;
                  return (
                    <Finding key={`${f.team}-${f.code}`} tone={f.tone}>
                      <Link href={`/teams/${f.team}/workload`} className="hover:underline">
                        {f.team_name}:
                      </Link>{" "}
                      {findingText(f, data.flow.length)}{" "}
                      {more && (
                        <Link href={tickets(more)} className="text-sm font-normal whitespace-nowrap text-primary hover:underline">
                          {f.code === "late" ? "Show late and due soon" : "Show in list"}
                        </Link>
                      )}
                    </Finding>
                  );
                })}
                {findings.length > FINDINGS_SHOWN && (
                  <Button variant="ghost" size="sm" className="self-start" onClick={() => setAllFindings(!allFindings)}>
                    {allFindings ? "Show fewer" : `Show all ${findings.length}`}
                  </Button>
                )}
              </div>
            </Panel>
            <Panel title="Is the queue growing?">
              <FlowChart days={data.flow} />
            </Panel>
            {summary && summary.total > 0 && (
              <>
                <DeadlinesPanel data={summary} listOf={listOf} />
                <WhereWaitPanel data={summary} listOf={listOf} />
                <TeamsRatePanel data={summary} listOf={listOf} />
                <TypesPanel data={summary} listOf={listOf} />
              </>
            )}
          </div>
          <Card className="p-2 sm:p-4" data-tour="all-teams">
          <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 px-2 text-xs text-muted-foreground">
            {DEADLINES.map((s) => (
              <li key={s.label} className="flex items-center gap-1.5">
                <span aria-hidden className="size-2.5 rounded-[2px]" style={{ background: s.color }} />
                {s.label}
              </li>
            ))}
          </ul>
          <ul className="divide-y divide-border">
            {teams.map((t) => (
              <li key={t.slug}>
                <Link
                  href={`/teams/${t.slug}/workload`}
                  className="grid items-center gap-x-5 gap-y-1.5 rounded px-2 py-3 text-sm hover:bg-muted/60 md:grid-cols-[11rem_minmax(0,1fr)_15rem]"
                >
                  <span className="min-w-0">
                    <span className="block truncate font-semibold">{t.name}</span>
                    <span className={cn("text-xs", t.available === 0 ? "text-danger" : "text-muted-foreground")}>
                      {t.available} of {t.members} people available
                    </span>
                  </span>
                  <span className="min-w-0">
                    <span aria-hidden className="flex h-4 w-full rounded bg-muted/60">
                      {t.open > 0 && (
                        <span className="flex h-full gap-0.5" style={{ width: t.per_person === null ? "100%" : `${(100 * t.per_person) / most}%` }}>
                          {[t.late, t.due_soon, t.open - t.late - t.due_soon].map((v, i) =>
                            v > 0 ? (
                              <span key={DEADLINES[i].label} className="h-full last:rounded-r" style={{ flex: `${v} 1 0`, background: DEADLINES[i].color }} />
                            ) : null,
                          )}
                        </span>
                      )}
                    </span>
                    <span className="mt-1 block text-xs text-muted-foreground">
                      {t.open === 0 ? (
                        "No open tickets"
                      ) : (
                        <>
                          <span className="font-medium text-foreground">
                            {t.per_person === null ? "Nobody available" : `${each(t.per_person)} each`}
                          </span>
                          {` · ${t.open} open, ${t.late} late, ${t.due_soon} due soon`}
                        </>
                      )}
                    </span>
                  </span>
                  <span className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground md:justify-end">
                    {t.unowned > 0 && <Badge variant="warn">{t.unowned} with no owner</Badge>}
                    <span>
                      14 days: {t.opened} opened, {t.finished} finished
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          {quiet > 0 && (
            <p className="mt-2 px-2 text-xs text-muted-foreground">
              {quiet} {quiet === 1 ? "department has" : "departments have"} no support staff and no tickets, so {quiet === 1 ? "it isn't" : "they aren't"} listed.
            </p>
          )}
          </Card>
        </>
      )}
    </Page>
  );
}
