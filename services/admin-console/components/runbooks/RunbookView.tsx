"use client";

// One runbook: whether it is on, the plan that runs it by itself, and its settings.

import { useCallback, useEffect, useState } from "react";
import { RunbookForm } from "@/components/runbooks/RunbookForm";
import { RunbookWorkspace } from "@/components/runbooks/RunbookWorkspace";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Finding } from "@/components/ui/finding";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { P, can } from "@/lib/permissions";
import { catalogRefusal } from "@/lib/runbooks";
import type { RunbookOut } from "@/lib/types/generated";

export function RunbookView({
  code,
  back,
  onChanged,
}: {
  code: string;
  /** Where the page's back link goes; none in a panel. */
  back?: { href: string; label: string };
  /** Called after the runbook or its plan was changed. */
  onChanged?: () => void;
}) {
  const { user } = useAuth();
  const toast = useToast();
  const [rows, setRows] = useState<RunbookOut[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  // Starts the form again from what was saved.
  const [saves, setSaves] = useState(0);

  const load = useCallback(async () => {
    try {
      setRows(await api.get<RunbookOut[]>("/api/itsm/runbooks"));
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!user) return null;
  const runbook = rows?.find((r) => r.code === code);
  const manager = can(user, P.runbooksManage);
  const url = `/api/itsm/runbooks/${code}`;

  const send = async (call: () => Promise<unknown>, said: string) => {
    setBusy(true);
    setRefused(null);
    try {
      await call();
      await load();
      setSaves((n) => n + 1);
      onChanged?.();
      toast.success(said);
    } catch (err) {
      setRefused(catalogRefusal(err));
    } finally {
      setBusy(false);
    }
  };
  const turnOn = () =>
    send(() => (manager ? api.patch(url, { is_active: true }) : api.post(`${url}/activate`)), "The runbook is on");

  if (!runbook)
    return (
      <>
        <PageHeader back={back} title="Runbook" />
        {failed ? (
          <ErrorState title="Couldn't load the runbooks" onRetry={() => void load()} />
        ) : rows ? (
          <EmptyState title="This runbook doesn't exist" />
        ) : (
          <LoadingState rows={4} label="Loading runbooks" />
        )}
      </>
    );

  const canTurnOn = manager || (can(user, P.runbooksActivate) && runbook.is_active);
  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        className="mb-0"
        back={back}
        title={runbook.title}
        meta={<Badge variant={runbook.runnable ? "ok" : "neutral"}>{runbook.runnable ? "On" : "Off"}</Badge>}
      />
      {refused && (
        <Alert variant="danger" className="text-sm">
          <AlertDescription>{refused}</AlertDescription>
        </Alert>
      )}
      {!runbook.runnable && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Finding tone="warn">This runbook is off, so nobody can run it</Finding>
          {canTurnOn && (
            <Button size="sm" disabled={busy} onClick={() => void turnOn()}>
              Turn on
            </Button>
          )}
        </div>
      )}
      <RunbookWorkspace
        key={runbook.code}
        code={runbook.code}
        runbookOn={runbook.runnable}
        onChanged={onChanged}
        settings={
          <div className="flex max-w-2xl flex-col gap-4">
            {runbook.pending_change && (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Finding tone="warn">The changes below are not applied yet</Finding>
                {can(user, P.runbooksActivate) && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    onClick={() => void send(() => api.post(`${url}/activate`), "Saved")}
                  >
                    Apply them
                  </Button>
                )}
              </div>
            )}
            <RunbookForm
              key={saves}
              runbook={runbook}
              busy={busy}
              readOnly={!manager}
              onSave={(_, body) => void send(() => api.patch(url, body), "Saved")}
            />
          </div>
        }
      />
    </div>
  );
}
