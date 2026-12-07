"use client";

// How a team copes: what stands out, its flow, and who has what (F2 · Team workload 9-450).

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Users } from "lucide-react";
import Switch from "@/components/Switch";
import TeamPicker, { useVisibleTeams } from "@/components/TeamPicker";
import { findingText } from "@/components/teams/findings";
import { STRATEGY_LABEL } from "@/components/teams/TeamForm";
import { TeamAssignment } from "@/components/teams/TeamAssignment";
import { FlowChart, StackedRows, DEADLINES, type Series } from "@/components/ticket/SummaryCharts";
import { DeadlinesPanel, TypesPanel, WhereWaitPanel, useTicketSummary } from "@/components/ticket/SummaryPanels";
import { Stat } from "@/components/reports/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Finding } from "@/components/ui/finding";
import { Page, PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { dateTime } from "@/lib/format";
import { P, can, supervises } from "@/lib/permissions";
import type { TeamWorkloadOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const HELD: Series[] = [...DEADLINES, { label: "In other teams", color: "repeating-linear-gradient(45deg, var(--chart-calm) 0 2px, transparent 2px 5px)" }];

export default function WorkloadPage() {
  const user = useRequireAuth();
  const router = useRouter();
  const slug = String(useParams().slug ?? "");
  const teams = useVisibleTeams(user);
  const [data, setData] = useState<TeamWorkloadOut | null>(null);
  const { data: summary } = useTicketSummary(slug);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api.get<TeamWorkloadOut>(`/api/teams/${encodeURIComponent(slug)}/workload`));
      setError(null);
    } catch (err) {
      setData(null);
      setError(err instanceof ApiError && err.code === "not_a_member" ? "You're not in this team." : "Couldn't load the workload.");
    }
  }, [slug]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!user) return null;

  const team = teams.find((t) => t.slug === slug);
  const canEdit = supervises(user, slug);
  const inMyTeams = (user.teams ?? []).some((t) => t.team === slug);
  const tickets = (more: Record<string, string>) => {
    const rest = inMyTeams
      ? Object.fromEntries(Object.entries(more).filter(([k]) => k !== "team"))
      : { team: slug, ...more };
    return `/tickets?${new URLSearchParams(inMyTeams ? { scope: `team:${slug}`, ...rest } : { scope: "everyone", ...rest })}`;
  };
  const listOf = (more: Record<string, string>) => tickets({ layout: "list", ...more });

  const setAvailable = async (member: string, available: boolean) => {
    let refused = false;
    try {
      await api.put(`/api/teams/${encodeURIComponent(slug)}/members/${encodeURIComponent(member)}/availability`, {
        is_available: available,
      });
    } catch {
      refused = true;
    }
    await load();
    if (refused) setError(`Couldn't change ${member}'s availability.`);
  };

  const figures = data?.load;
  const byWork = [...(data?.members ?? [])].sort((a, b) => b.here - a.here || a.user.localeCompare(b.user));
  const stuck = byWork.filter((m) => m.flagged);
  const links: Partial<Record<TeamWorkloadOut["findings"][number]["code"], Record<string, string>>> = {
    late: { team: slug, due_soon: "true" },
  };

  return (
    <Page className="flex flex-col gap-4">
      <PageHeader
        className="mb-0"
        eyebrow="Workspace / Teams"
        title={`${team?.name ?? slug} workload`}
        description="Team capacity, ticket bottlenecks, and individual load."
        actions={
          <div className="flex flex-wrap items-end gap-2">
            {teams.length > 1 && (
              <Button asChild variant="outline">
                <Link href="/teams">All teams</Link>
              </Button>
            )}
            <Button asChild variant="outline">
              <Link href={tickets({ team: slug })}>Open tickets</Link>
            </Button>
            <TeamPicker teams={teams} value={slug} onChange={(next) => router.push(`/teams/${next}/workload`)} />
          </div>
        }
      />

      {error && <ErrorState title={error} onRetry={error.startsWith("Couldn't load") ? () => void load() : undefined} />}
      {!data ? (
        !error && <LoadingState rows={6} label="Loading the workload" />
      ) : (
        <>
          {figures && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-4">
              <Stat label="Open tickets" value={String(figures.open)} note={`${figures.unowned} with no owner`} />
              <Stat
                label="Late"
                value={String(figures.late)}
                tone={figures.late > 0 ? "danger" : undefined}
                note="past SLA deadline"
              />
              <Stat
                label="Due soon"
                value={String(figures.due_soon)}
                tone={figures.due_soon > 0 ? "warn" : undefined}
                note="approaching SLA deadline"
              />
              <Stat
                label="Staff available"
                value={`${figures.available} / ${figures.members}`}
                tone={figures.available === 0 && figures.members > 0 ? "danger" : undefined}
                note={figures.per_person === null ? "nobody available" : `${figures.per_person.toFixed(1).replace(/\.0$/, "")} open each`}
              />
            </div>
          )}
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="What stands out">
              <div className="flex flex-col gap-2">
                {data.findings.length === 0 && <p className="text-sm text-muted-foreground">Nothing unusual. The team is keeping up.</p>}
                {data.findings.map((f) => {
                  const more = links[f.code] ?? (f.user ? { team: slug, owner: f.user } : null);
                  return (
                    <Finding key={f.code} tone={f.tone}>
                      {findingText(f, data.flow.length)}{" "}
                      {more && (
                        <Link href={tickets(more)} className="text-sm font-normal whitespace-nowrap text-primary hover:underline">
                          {f.code === "late" ? "Show late and due soon" : "Show in list"}
                        </Link>
                      )}
                    </Finding>
                  );
                })}
              </div>
            </Panel>
            <Panel title="Is the queue growing?">
              <FlowChart days={data.flow} />
            </Panel>

            {summary && summary.total > 0 && (
              <>
                <DeadlinesPanel data={summary} listOf={listOf} />
                <WhereWaitPanel data={summary} listOf={listOf} />
              </>
            )}

            <Panel
              title="Who has what"
              data-tour="team-load"
              className={!summary || summary.total === 0 ? "lg:col-span-2" : undefined}
            >
              {byWork.length === 0 ? (
                <EmptyState compact icon={Users} title="No members yet">
                  Members are added on the team&apos;s settings page.
                </EmptyState>
              ) : (
                <StackedRows
                  series={HELD}
                  mark={data.average > 0 ? { at: data.average, label: `Team average: ${data.average.toFixed(1).replace(/\.0$/, "")}` } : undefined}
                  rows={byWork.map((m) => ({
                    key: m.user,
                    name: m.user,
                    values: [m.late, m.due_soon, m.here - m.late - m.due_soon, m.elsewhere],
                    href: tickets({ owner: m.user }),
                    strong: data.findings.some((f) => f.user === m.user),
                  }))}
                />
              )}
            </Panel>

            {summary && summary.total > 0 && <TypesPanel data={summary} listOf={listOf} />}
          </div>

          {stuck.length > 0 && (
            <Panel title="Held by someone away">
              <ul className="flex flex-col gap-2 text-sm">
                {stuck.map((m) => (
                  <li key={m.user} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <span className="font-medium">{m.user}</span>
                    <span className="text-muted-foreground">
                      {m.on_leave ? "On leave today" : "Unavailable"}, {m.open} open
                    </span>
                    <Link href={tickets({ owner: m.user })} className="text-primary hover:underline">
                      Open them to hand over
                    </Link>
                  </li>
                ))}
              </ul>
            </Panel>
          )}

          {byWork.length > 0 && (
            <Panel title="People" aside={team && <span className="text-xs text-muted-foreground">Tickets go by: {(STRATEGY_LABEL[team.strategy] ?? team.strategy).toLowerCase()}</span>}>
              <ul className="divide-y divide-border text-sm">
                {byWork.map((m) => (
                  <li key={m.user} className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-3 gap-y-1 py-2 sm:grid-cols-[auto_12rem_minmax(0,1fr)_auto]">
                    <Switch checked={m.available} disabled={!canEdit} label={`${m.user} available`} onChange={(next) => void setAvailable(m.user, next)} />
                    <span className="flex min-w-0 items-center gap-2">
                      <span className="truncate">{m.user}</span>
                      {m.role === "lead" && <Badge variant="neutral">Lead</Badge>}
                    </span>
                    <span className="col-start-2 text-xs text-muted-foreground sm:col-start-auto">
                      Next deadline {dateTime(m.oldest_due)} · last given a ticket {dateTime(m.last_assigned_at)}
                      {m.cap !== null && ` · limit ${m.cap}`}
                    </span>
                    <span className={cn("col-start-2 text-xs sm:col-start-auto", m.next_pick ? "text-ok" : "text-muted-foreground")}>
                      {m.next_pick ? "Gets the next ticket" : m.on_leave ? "On leave today" : !m.available ? "Unavailable" : ""}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="mt-3 text-xs text-muted-foreground">Going unavailable or on leave doesn&apos;t move anyone&apos;s tickets.</p>
            </Panel>
          )}

          {can(user, P.reportsOperations) && <TeamAssignment slug={slug} />}
        </>
      )}
    </Page>
  );
}
