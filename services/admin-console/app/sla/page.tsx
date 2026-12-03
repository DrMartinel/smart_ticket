"use client";

import { AlarmClockCheck } from "lucide-react";
import { Labeled } from "@/components/Modal";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, TableStatus } from "@/components/ui/states";

// SLA at risk and breached (F1 · Breach list 8-685): warned and breached clocks, earliest due first.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import SlaBadge, { PriorityChip } from "@/components/SlaBadge";
import { useVisibleTeams } from "@/components/TeamPicker";
import { api } from "@/lib/api";
import { ownerText } from "@/lib/next-step";
import { useRequireAuth } from "@/lib/auth";
import type { BreachOut } from "@/lib/types/generated";
import { NativeSelect } from "@/components/ui/native-select";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

interface Page {
  items: BreachOut[];
  count: number;
}

const LIMIT = 200;

function vnTime(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-GB", {
    timeZone: "Asia/Ho_Chi_Minh",
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function SlaAtRiskPage() {
  const user = useRequireAuth();
  const teams = useVisibleTeams(user);
  const [team, setTeam] = useState("");
  const [level, setLevel] = useState("");
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: String(LIMIT) });
    if (team) params.set("team", team);
    if (level) params.set("state", level);
    try {
      setPage(await api.get<Page>(`/api/sla/breaches?${params}`));
      setError(null);
    } catch {
      setError("Couldn't load this list.");
    }
  }, [team, level]);

  useEffect(() => {
    if (!user) return;
    void load();
    const timer = setInterval(() => void load(), 60_000);
    return () => clearInterval(timer);
  }, [user, load]);

  if (!user) return null;

  const breached = page?.items.filter((r) => r.breached_at).length ?? 0;

  return (
    <Page className="flex flex-col gap-4">
      <PageHeader
        className="mb-2"
        eyebrow="Workspace / Deadlines"
        title="Late or due soon"
        description="Tickets that are late or close to it, earliest deadline first. Refreshes every minute."
        actions={
        <div className="flex w-full flex-wrap items-end gap-3 sm:w-auto">
          <Labeled label="Team" className="w-full sm:w-[180px]">
            <NativeSelect value={team} onChange={(e) => setTeam(e.target.value)}>
              <option value="">All</option>
              {teams.map((t) => (
                <option key={t.slug} value={t.slug}>
                  {t.name}
                </option>
              ))}
            </NativeSelect>
          </Labeled>
          <Labeled label="Level" className="w-full sm:w-[140px]">
            <NativeSelect value={level} onChange={(e) => setLevel(e.target.value)}>
              <option value="">All</option>
              <option value="warned">Due soon</option>
              <option value="breached">Late</option>
            </NativeSelect>
          </Labeled>
        </div>
        }
      />

      {error && <ErrorState title={error} onRetry={() => void load()} />}

      <Card className="overflow-x-auto">
        <Table className="min-w-[900px]">
          <TableHeader>
            <TableRow>
              <TableHead>Ticket</TableHead>
                            <TableHead>Priority</TableHead>
              <TableHead>Owner</TableHead>
              <TableHead>For</TableHead>
              <TableHead>Due (+07)</TableHead>
              <TableHead>Time left</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {page?.items.map((r) => (
              <TableRow key={`${r.ticket}-${r.kind}`}>
                <TableCell className="max-w-[420px]">
                  <Link href={`/tickets/${r.ticket}`} className="font-medium hover:text-primary">
                    {r.subject}
                  </Link>
                  <p className="num mt-0.5 text-xs text-muted-foreground">{r.ticket}</p>
                </TableCell>
                <TableCell>
                  <PriorityChip priority={r.priority} />
                </TableCell>
                <TableCell>{ownerText(r, user.username)}</TableCell>
                <TableCell>{r.kind === "response" ? "First reply" : "Fix"}</TableCell>
                <TableCell className="num whitespace-nowrap text-xs">{vnTime(r.due_at)}</TableCell>
                <TableCell className="whitespace-nowrap">
                  <SlaBadge badge={r.sla} />
                </TableCell>
              </TableRow>
            ))}
            <TableStatus
              colSpan={6}
              rows={page?.items}
              error={!!error}
              empty={
                <EmptyState compact icon={AlarmClockCheck} title="Nothing is late or due soon">
                  {team || level ? "No tickets match these filters." : "Every ticket has time left."}
                </EmptyState>
              }
            />
          </TableBody>
        </Table>
      </Card>
      <p className="text-xs text-muted-foreground">
        {page ? `${breached} late · ${page.items.length - breached} due soon. ` : ""}Being late never raises a ticket&apos;s priority by itself.
      </p>
    </Page>
  );
}
