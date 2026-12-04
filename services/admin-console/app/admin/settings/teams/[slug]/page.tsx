"use client";

import { EmptyState, ErrorState, TableStatus } from "@/components/ui/states";
import { Page, PageHeader } from "@/components/ui/page-header";

// One team (F2, ADR-0067): who in the department takes its tickets, and how they are handed out.

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { SectionTabs } from "@/components/TabNav";
import { TeamForm, bodyOf, draftOf, type TeamDraft } from "@/components/teams/TeamForm";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import Link from "next/link";
import type { AccountOut, TeamDetailOut } from "@/lib/types/generated";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { P, can } from "@/lib/permissions";

export default function TeamPage() {
  const user = useRequireAuth();
  const { slug } = useParams<{ slug: string }>();
  const [team, setTeam] = useState<TeamDetailOut | null>(null);
  const [people, setPeople] = useState<AccountOut[]>([]);
  const [draft, setDraft] = useState<TeamDraft | null>(null);
  const [taken, setTaken] = useState<{ category: string; team: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const load = useCallback(async () => {
    try {
      const t = await api.get<TeamDetailOut>(`/api/teams/${slug}`);
      setTeam(t);
      setDraft(draftOf(t));
      setPeople(await api.get<AccountOut[]>("/api/accounts/people").catch(() => []));
    } catch {
      setError("Couldn't load this team.");
    }
  }, [slug]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!user) return null;
  const canEdit = can(user, P.teamsManage);
  const byName = new Map(people.map((p) => [p.username, p]));

  const save = async (move = false) => {
    if (!draft) return;
    setError(null);
    setSaved(false);
    try {
      const t = await api.patch<TeamDetailOut>(`/api/teams/${slug}`, bodyOf(draft, move));
      setTeam(t);
      setDraft(draftOf(t));
      setTaken(null);
      setSaved(true);
    } catch (err) {
      if (err instanceof ApiError && err.code === "category_taken") {
        setTaken(err.details as { category: string; team: string });
        return;
      }
      setError(err instanceof ApiError ? err.message : "Couldn't save the team.");
    }
  };

  return (
    <Page className="flex flex-col gap-4">
      <SectionTabs className="mb-1" />
      <PageHeader
        className="mb-2"
        eyebrow="Admin / People & access"
        back={{ href: "/admin/settings/teams", label: "All teams" }}
        title={team?.name ?? slug}
        meta={
          <>
            <span className="num rounded-sm bg-muted px-1.5 py-0.5 text-xs text-foreground">{team?.code ?? slug}</span>
            {team?.is_fallback && <Badge variant="info">fallback</Badge>}
            {team && !team.is_active && <Badge variant="neutral">inactive</Badge>}
          </>
        }
      />

      {error && <ErrorState title={error} />}

      <Card className="p-0">
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h2 className="eyebrow !text-foreground/80">Who takes its tickets</h2>
          <span className="text-xs text-muted-foreground">
            {team ? `${team.members.length} ${team.members.length === 1 ? "person" : "people"}` : ""}
          </span>
        </div>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="px-5">Person</TableHead>
              <TableHead className="px-5">Account role</TableHead>
              <TableHead className="px-5">In this team</TableHead>
              <TableHead className="px-5">Taking tickets</TableHead>
                          </TableRow>
          </TableHeader>
          <TableBody>
            <TableStatus colSpan={4} rows={team?.members} error={!!error} empty={<EmptyState compact title="No support staff work in this department yet" />} />
            {team?.members.map((m) => {
              const p = byName.get(m.username);
              return (
                <TableRow key={m.username}>
                  <TableCell className="px-5">
                    <span className="font-medium">{m.username}</span>
                    {p?.name && <span className="block text-xs text-muted-foreground">{p.name}</span>}
                  </TableCell>
                  <TableCell className="px-5 capitalize">{p?.role ?? "—"}</TableCell>
                  <TableCell className="px-5 capitalize">{m.role === "lead" ? "Lead (department head)" : "Member"}</TableCell>
                  <TableCell className="px-5">
                    {m.is_available ? <Badge variant="ok">available</Badge> : <Badge variant="neutral">unavailable</Badge>}
                  </TableCell>
</TableRow>
              );
            })}
          </TableBody>
        </Table>
        <p className="border-t border-border px-5 py-3 text-xs text-muted-foreground">
          The department&apos;s support staff take its tickets, and its head leads them. Move people or change the head
          under{" "}
          <Link href="/admin/settings/departments" className="text-primary hover:underline">
            Departments
          </Link>
          .
        </p>
      </Card>

      <Card className="p-0">
        <div className="border-b border-border px-5 py-3">
          <h2 className="eyebrow !text-foreground/80">Settings</h2>
        </div>
        <div className="flex flex-col gap-3 px-5 py-4">
          {draft && <TeamForm draft={draft} disabled={!canEdit} onChange={(patch) => setDraft({ ...draft, ...patch })} />}
          {taken && (
            <div className="flex flex-wrap items-center gap-3 rounded-md bg-warn-soft px-3 py-2 text-sm text-warn">
              <span>
                {taken.category} belongs to team {taken.team}.
              </span>
              <Button variant="outline" onClick={() => void save(true)}>
                Move it here
              </Button>
            </div>
          )}
          {canEdit && (
            <div className="flex items-center justify-end gap-3">
              {saved && <span className="text-xs text-muted-foreground">Saved.</span>}
              <Button disabled={!draft?.reason.trim()} onClick={() => void save()}>
                Save settings
              </Button>
            </div>
          )}
        </div>
      </Card>
    </Page>
  );
}
