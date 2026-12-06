"use client";

// Mass incidents (F7 · Incident list 14-952): proposed first for the incident manager to decide.

import Link from "next/link";
import { Plus, Siren } from "lucide-react";
import { Labeled } from "@/components/Modal";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, TableStatus } from "@/components/ui/states";
import { useEffect, useState } from "react";
import { IncidentStatusChip, StageChip, eta } from "@/components/incidents/chips";
import { vnTime } from "@/components/security/badges";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import type { IncidentRowOut } from "@/lib/types/generated";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { P, can } from "@/lib/permissions";

const ORDER: Record<string, number> = { proposed: 0, confirmed: 1, resolved: 2 };

export default function IncidentsPage() {
  const user = useRequireAuth();
  const { t } = useI18n();
  const [status, setStatus] = useState("");
  const [rows, setRows] = useState<IncidentRowOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const isManager = can(user, P.incidentsManage);

  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!user) return;
    setRows(null);
    api
      .get<IncidentRowOut[]>(`/api/incidents${status ? `?status=${status}` : ""}`)
      .then((r) => {
        setRows([...r].sort((a, b) => (ORDER[a.status] ?? 9) - (ORDER[b.status] ?? 9)));
        setError(null);
      })
      .catch(() => setError("Couldn't load incidents."));
  }, [user, status, attempt]);

  if (!user) return null;

  return (
    <Page className="flex flex-col gap-4">
      <PageHeader
        className="mb-2"
        eyebrow={t("incidents.eyebrow")}
        vi="Sự cố diện rộng"
        title={t("incidents.title")}
        description={t("incidents.desc")}
        actions={
        <div className="flex w-full flex-wrap items-end gap-3 sm:w-auto">
          <Labeled label={t("incidents.status")} className="w-full sm:w-44">
            <Select value={status} onValueChange={(v) => setStatus(v)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="">{t("incidents.openResolved")}</SelectItem>
                <SelectItem value="proposed">proposed</SelectItem>
                <SelectItem value="confirmed">confirmed</SelectItem>
                <SelectItem value="resolved">resolved</SelectItem>
                <SelectItem value="dismissed">dismissed</SelectItem>
                <SelectItem value="closed">closed</SelectItem>
              </SelectContent>
            </Select>
          </Labeled>
          {isManager && (
            <Button asChild>
              <Link href="/incidents/new">
                <Plus aria-hidden /> {t("incidents.declare")}
              </Link>
            </Button>
          )}
        </div>
        }
      />

      {error && <ErrorState title={t("incidents.loadError")} onRetry={() => { setError(null); setAttempt((n) => n + 1); }} />}

      <Card className="overflow-x-auto">
        <Table className="min-w-[860px]">
          <TableHeader>
            <TableRow>
              <TableHead>{t("incidents.col.incident")}</TableHead>
              <TableHead>{t("incidents.col.status")}</TableHead>
              <TableHead>{t("incidents.col.stage")}</TableHead>
              <TableHead>{t("incidents.col.tickets")}</TableHead>
              <TableHead>{t("incidents.col.eta")}</TableHead>
              <TableHead>{t("incidents.col.target")}</TableHead>
              <TableHead>{t("incidents.col.opened")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows?.map((i) => (
              <TableRow key={i.public_id} className={i.status === "proposed" ? "bg-proposal-soft/60" : ""}>
                <TableCell>
                  <Link href={`/incidents/${i.public_id}`} className="num font-medium text-primary hover:underline">
                    {i.public_id}
                  </Link>
                  <div className="text-xs text-muted-foreground">
                    {i.title}
                    {i.service ? ` · ${i.service}` : ""}
                  </div>
                </TableCell>
                <TableCell>
                  <IncidentStatusChip status={i.status} />
                </TableCell>
                <TableCell>{i.status === "proposed" ? "—" : <StageChip stage={i.stage} />}</TableCell>
                <TableCell>{i.ticket_count}</TableCell>
                <TableCell>{eta(i.eta, i.eta_unknown)}</TableCell>
                <TableCell>
                  {i.target_resolve_at ? (
                    <span className={i.target_breached ? "text-danger" : ""}>
                      {vnTime(i.target_resolve_at)}
                      {i.target_breached ? " · breached" : ""}
                    </span>
                  ) : (
                    "—"
                  )}
                </TableCell>
                <TableCell>{vnTime(i.created_at)}</TableCell>
              </TableRow>
            ))}
            <TableStatus
              colSpan={7}
              rows={rows}
              error={!!error}
              empty={
                <EmptyState compact icon={Siren} title={status ? `${t("incidents.emptyAll")} (${status})` : t("incidents.emptyAll")}>
                  {t("incidents.emptyDesc")}
                </EmptyState>
              }
            />
          </TableBody>
        </Table>
      </Card>
    </Page>
  );
}
