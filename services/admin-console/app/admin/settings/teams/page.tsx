"use client";

import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, TableStatus } from "@/components/ui/states";

// Teams (F2, ADR-0067): every department as a team, the categories it owns and who works there.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { SectionTabs } from "@/components/TabNav";
import { STRATEGY_LABEL } from "@/components/teams/TeamForm";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import type { TeamOut } from "@/lib/types/generated";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

export default function TeamsPage() {
  const user = useRequireAuth();
  const [teams, setTeams] = useState<TeamOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setTeams(await api.get<TeamOut[]>("/api/teams"));
    } catch {
      setError("Couldn't load the teams.");
    }
  }, []);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!user) return null;

  const active = teams?.filter((t) => t.is_active).length ?? 0;
  const members = teams?.reduce((n, t) => n + t.members_count, 0) ?? 0;

  return (
    <Page width="record" className="flex flex-col gap-4">
      <SectionTabs className="mb-1" />
      <PageHeader
        className="mb-2"
        eyebrow="Admin / People & access"
        title="Teams"
        description={<>{teams ? `${active} teams · ${members} people who take tickets. ` : ""}Every department is a team: its support staff take its tickets. Add a team or a person under Departments.</>}
      />

      {error && <ErrorState title={error} onRetry={() => { setError(null); void load(); }} />}

      <Card className="overflow-x-auto">
        <Table className="min-w-[820px]">
          <TableHeader>
            <TableRow>
              <TableHead>Team</TableHead>
              <TableHead>Categories</TableHead>
              <TableHead>Who gets the next ticket</TableHead>
              <TableHead>Members</TableHead>
              <TableHead>Leads</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            <TableStatus colSpan={6} rows={teams} error={!!error} empty={<EmptyState compact title="No teams yet" />} />
            {teams?.map((t) => (
              <TableRow key={t.slug} className={`${t.is_active ? "" : "text-muted-foreground"}`}>
                <TableCell>
                  <Link href={`/admin/settings/teams/${t.slug}`} className="font-medium text-primary hover:underline">
                    {t.name}
                  </Link>
                  <span className="block font-mono text-[11px] text-muted-foreground">
                    {t.code}
                    {t.parent ? ` · in ${t.parent}` : ""}
                  </span>
                </TableCell>
                <TableCell>
                  <span className="flex flex-wrap gap-1">
                    {t.categories.length === 0 && <span className="text-muted-foreground">—</span>}
                    {t.categories.map((c) => (
                      <Badge variant="neutral" key={c}>
                        {c}
                      </Badge>
                    ))}
                  </span>
                </TableCell>
                <TableCell>
                  {STRATEGY_LABEL[t.strategy] ?? t.strategy}
                  {t.max_open_per_member ? <span className="text-muted-foreground"> · cap {t.max_open_per_member}</span> : null}
                </TableCell>
                <TableCell className="tabular-nums">{t.members_count}</TableCell>
                <TableCell>{t.leads.join(", ") || <span className="text-muted-foreground">—</span>}</TableCell>
                <TableCell>
                  <span className="flex flex-wrap justify-end gap-1">
                    {t.is_active && t.categories.length > 0 && t.on_duty_count === 0 && (
                      <Badge variant="warn" title="Its tickets still come here, and nobody can be given them.">
                        nobody available
                      </Badge>
                    )}
                    {t.is_active && t.leads.length === 0 && (
                      <Badge variant="warn" title="Managers are told instead when nobody has a ticket here.">
                        no lead
                      </Badge>
                    )}
                    {t.is_fallback && <Badge variant="info">fallback</Badge>}
                    {!t.is_active && <Badge variant="neutral">inactive</Badge>}
                  </span>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>

    </Page>
  );
}
