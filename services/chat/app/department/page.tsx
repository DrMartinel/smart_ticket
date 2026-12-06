"use client";

// My department's tickets (F14, BR-F14-11): what people in the departments a head heads have asked for, masked.

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type CSSProperties } from "react";
import { Building2 } from "lucide-react";
import { day } from "@/components/Rating";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { requesterApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { DEPARTMENT_READ } from "@/lib/session";
import type { DepartmentTicketOut } from "@/lib/types/generated";

export default function DepartmentTicketsPage() {
  const { user, loading } = useAuth();
  const { t, locale } = useI18n();
  const router = useRouter();
  const [rows, setRows] = useState<DepartmentTicketOut[] | null>(null);
  const [openOnly, setOpenOnly] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const allowed = !!user?.permissions?.includes(DEPARTMENT_READ);

  const load = useCallback(() => {
    setError(false);
    setRows(null);
    requesterApi
      .departmentTickets(openOnly)
      .then(setRows)
      .catch(() => setError(true));
  }, [openOnly]);

  useEffect(() => {
    if (user && allowed) load();
  }, [user, allowed, load]);

  if (!user) return null;
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <main id="main" className="flex-1">
        <Page width="form" className="motion-page flex flex-col gap-6 px-4 py-6 sm:px-6">
          <PageHeader
            eyebrow={t("dept.eyebrow")}
            title={t("dept.title")}
            description={t("dept.desc")}
            actions={
              allowed && (
                <div className="flex gap-1">
                  <Button size="sm" variant={openOnly ? "default" : "outline"} onClick={() => setOpenOnly(true)}>
                    {t("dept.open")}
                  </Button>
                  <Button size="sm" variant={openOnly ? "outline" : "default"} onClick={() => setOpenOnly(false)}>
                    {t("dept.all")}
                  </Button>
                </div>
              )
            }
          />
          {!allowed && (
            <EmptyState icon={Building2} title={t("dept.notHead")}>
              {t("dept.notHeadDesc")}
            </EmptyState>
          )}
          {allowed && error && <ErrorState title={t("dept.loadError")} onRetry={load} />}
          {allowed && !rows && !error && <LoadingState rows={4} />}
          {allowed && rows && rows.length === 0 && <EmptyState title={openOnly ? t("dept.emptyOpen") : t("dept.emptyAll")} />}
          {allowed && rows && rows.length > 0 && (
            <Card className="divide-y divide-border">
              {rows.map((row, idx) => (
                <div
                  key={row.public_id}
                  className="motion-stagger flex flex-wrap items-start justify-between gap-2 px-4 py-3 transition-colors hover:bg-muted/40"
                  style={{ "--stagger-i": idx } as CSSProperties}
                >
                  <div className="min-w-0">
                    <p className="truncate font-medium">{row.subject_masked}</p>
                    <p className="text-xs text-muted-foreground">
                      <span className="font-mono">{row.public_id}</span> · {row.requester_name || row.requester}
                      {row.department ? ` · ${row.department}` : ""} · {day(row.created_at, locale)}
                    </p>
                  </div>
                  <div className="text-right text-sm">
                    <span>{row.status_label}</span>
                    {row.team && <span className="block text-xs text-muted-foreground">{row.team}</span>}
                  </div>
                </div>
              ))}
            </Card>
          )}
        </Page>
      </main>
    </div>
  );
}
