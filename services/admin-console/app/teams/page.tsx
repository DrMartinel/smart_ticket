"use client";

// Every team the user may see: the department tree as a map, then the teams, the hardest pressed first.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Users } from "lucide-react";
import { DEADLINES } from "@/components/ticket/TicketSummary";
import { DepartmentMap } from "@/components/teams/DepartmentMap";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { P, can } from "@/lib/permissions";
import type { TeamLoadOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const each = (n: number) => n.toFixed(1).replace(/\.0$/, "");

export default function TeamsPage() {
  const user = useRequireAuth();
  const router = useRouter();
  const [teams, setTeams] = useState<TeamLoadOut[] | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    api
      .get<TeamLoadOut[]>("/api/teams/workload")
      .then((all) => (all.length === 1 ? router.replace(`/teams/${all[0].slug}/workload`) : setTeams(all)))
      .catch(() => setFailed(true));
  }, [router]);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  if (!user) return null;

  const most = Math.max(1, ...(teams ?? []).map((t) => t.per_person ?? 0));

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
      ) : !teams ? (
        <LoadingState rows={6} label="Loading the teams" />
      ) : teams.length === 0 ? (
        <Card>
          <EmptyState
            icon={Users}
            title={can(user, P.teamsManage) ? "There are no teams yet" : "You're not in a team yet"}
            action={
              can(user, P.teamsManage) && (
                <Button asChild>
                  <Link href="/admin/settings/teams">Set up teams</Link>
                </Button>
              )
            }
          >
            {can(user, P.teamsManage)
              ? "Create a team and give it categories; tickets in those categories go to its queue."
              : "Ask a manager or your team lead to add you to a team."}
          </EmptyState>
        </Card>
      ) : (
        <>
          {teams.some((t) => t.parent && teams.some((p) => p.slug === t.parent)) && (
            <Card className="overflow-hidden p-0" data-tour="department-map">
              <div className="flex flex-wrap items-baseline justify-between gap-2 border-b px-4 py-2.5">
                <h2 className="text-sm font-semibold">Departments</h2>
                <p className="text-xs text-muted-foreground">
                  Each department with its open work. A red border: open tickets and nobody in. Click one for its workload.
                </p>
              </div>
              <div className="h-[560px]">
                <DepartmentMap teams={teams} />
              </div>
            </Card>
          )}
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
          </Card>
        </>
      )}
    </Page>
  );
}
