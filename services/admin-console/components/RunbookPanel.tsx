"use client";

import { ErrorState, LoadingState } from "@/components/ui/states";

// Runbooks on a ticket (F12 UC-F12-01, 02): AI-proposed runbook reviews and staff-initiated
// catalog runbook executions, with payload editing, allowed-group pickers, and unknown-outcome resolution.

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { LinkedServerOut, ProposedRunbookOut, RunbookExecutionOut, RunbookOut, RunbookPanelOut, TicketRunbooksOut } from "@/lib/types/generated";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Alert, AlertDescription } from "@/components/ui/alert";

const STATE_LABEL: Record<string, { label: string; tone: Tone }> = {
  queued: { label: "Queued", tone: "info" },
  running: { label: "Running", tone: "info" },
  succeeded: { label: "Succeeded", tone: "ok" },
  failed: { label: "Failed", tone: "danger" },
  unknown: { label: "Outcome unknown", tone: "warn" },
};

const UNFINISHED = new Set(["queued", "running", "unknown"]);

/** The runbooks a ticket still waits on: running, or with an outcome nobody has confirmed. */
export function unfinishedRunbooks(executions: RunbookExecutionOut[]): RunbookExecutionOut[] {
  return executions.filter((e) => UNFINISHED.has(e.state));
}

const DECISION_LABEL: Record<string, string> = {
  reject: "rejected",
  reroute: "rerouted",
  escalate: "escalated",
  approve: "approved",
};

const REFUSAL_MSG: Record<string, string> = {
  target_not_reporter: "This runbook can only target the requester themselves.",
  missing_fields: "A required field is missing.",
  group_not_allowed: "That group isn't on the list of groups that can be granted.",
  runbook_not_approved: "This runbook isn't enabled in the catalog.",
  not_approved: "The proposal hasn't been approved yet.",
  server_not_linked: "That server wasn't linked to this ticket when it was handed off.",
  runbook_cannot_operate: "You need permission to change the cloud to run this.",
  execution_exists: "This runbook already has an execution that hasn't failed.",
};

function message(err: unknown): string {
  if (!(err instanceof ApiError)) return "That didn't go through. Try again.";
  return (err.code && REFUSAL_MSG[err.code]) || err.message;
}

function allowedGroupsOf(runbook: RunbookOut | null): string[] {
  const groups = runbook?.config?.allowed_groups;
  return Array.isArray(groups) ? groups.filter((g): g is string => typeof g === "string") : [];
}

function ServerField({
  value,
  servers,
  onChange,
}: {
  value: string;
  servers: LinkedServerOut[];
  onChange: (next: string) => void;
}) {
  if (servers.length === 0) return <p className="text-sm text-muted-foreground">No server is linked to this ticket.</p>;
  return (
    <label className="grid grid-cols-1 items-center gap-1.5 text-sm sm:grid-cols-[160px_1fr]">
      <span className="text-xs">Server</span>
      <Select value={value} onValueChange={(v) => onChange(v)}>
        <SelectTrigger className="text-sm">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="">Choose a server…</SelectItem>
          {servers.map((s) => (
            <SelectItem key={s.resource_id} value={s.resource_id}>
              {s.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </label>
  );
}

function PayloadField({
  field,
  value,
  runbook,
  servers = [],
  onChange,
}: {
  field: string;
  value: string;
  runbook: RunbookOut | null;
  servers?: LinkedServerOut[];
  onChange: (next: string) => void;
}) {
  const allowedGroups = field === "group" ? allowedGroupsOf(runbook) : [];
  if (field === "server_id") return <ServerField value={value} servers={servers} onChange={onChange} />;
  return (
    <label className="grid grid-cols-1 items-center gap-1.5 text-sm sm:grid-cols-[160px_1fr]">
      <span className="font-mono text-xs">
        {field}
        {field === "target_username" && runbook?.target_rule === "reporter" && (
          <span className="ml-1 font-sans text-[11px] text-muted-foreground">(requester)</span>
        )}
      </span>
      {allowedGroups.length > 0 ? (
        <Select value={value} onValueChange={(v) => onChange(v)}>
          <SelectTrigger className="font-mono text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="">Select a group…</SelectItem>
            {allowedGroups.map((g) => (
              <SelectItem key={g} value={g}>
                {g}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : (
        <Input className="font-mono" value={value} onChange={(e) => onChange(e.target.value)} />
      )}
    </label>
  );
}

function Execution({
  execution,
  busy,
  onResolve,
}: {
  execution: RunbookExecutionOut;
  busy: boolean;
  onResolve: (state: "succeeded" | "failed", note: string) => void;
}) {
  const [note, setNote] = useState("");
  const state = STATE_LABEL[execution.state] ?? { label: execution.state, tone: "" };
  return (
    <li className="rounded-md border border-border p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={state.tone}>{state.label}</Badge>
          <span className="font-mono text-xs font-medium">{execution.runbook_id}</span>
          <span className="text-xs text-muted-foreground">{execution.runbook_title}</span>
        </div>
        <span className="text-xs text-muted-foreground">
          Attempt {execution.attempt} · {dateTime(execution.executed_at)}
        </span>
      </div>
      <dl className="mt-2 grid grid-cols-[140px_1fr] gap-x-3 gap-y-1 text-xs">
        <dt className="text-muted-foreground">Data it ran with</dt>
        <dd className="font-mono break-all">{JSON.stringify(execution.executed_payload)}</dd>
        <dt className="text-muted-foreground">Approved by</dt>
        <dd>
          {execution.approved_by ?? "—"} · run by {execution.executed_by}
          {execution.second_approver && ` · second approver: ${execution.second_approver}`}
        </dd>
        {execution.external_ref && (
          <>
            <dt className="text-muted-foreground">Reference</dt>
            <dd className="font-mono">{execution.external_ref}</dd>
          </>
        )}
        {execution.error && (
          <>
            <dt className="text-muted-foreground">Error</dt>
            <dd className="text-danger">{execution.error}</dd>
          </>
        )}
        {execution.resolved_by && (
          <>
            <dt className="text-muted-foreground">Confirmation</dt>
            <dd>
              {execution.resolved_by}: “{execution.resolution_note}”
            </dd>
          </>
        )}
      </dl>
      {execution.state === "unknown" && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Input
            className="min-w-[240px] flex-1"
            placeholder="What you checked on the target system (required)"
            aria-label="Confirmation note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <Button variant="outline" disabled={busy || !note.trim()} onClick={() => onResolve("succeeded", note)}>
            It succeeded
          </Button>
          <Button variant="outline" disabled={busy || !note.trim()} onClick={() => onResolve("failed", note)}>
            It failed
          </Button>
        </div>
      )}
    </li>
  );
}

export default function RunbookPanel({
  itemId,
  onChanged,
}: {
  itemId: string;
  onChanged: () => void;
}) {
  const [panel, setPanel] = useState<RunbookPanelOut | null>(null);
  const [payload, setPayload] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api
      .get<RunbookPanelOut>(`/api/itsm/review-items/${itemId}/runbook`)
      .then((p) => {
        setPanel(p);
        const fields = new Set([...(p.runbook?.required_fields ?? []), ...Object.keys(p.draft_payload)]);
        setPayload(Object.fromEntries([...fields].map((f) => [f, String(p.draft_payload[f] ?? "")])));
      })
      .catch((err) => setError(message(err)));
  }, [itemId]);

  useEffect(load, [load]);

  const run = async (call: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await call();
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
      load();
      onChanged();
    }
  };

  if (!panel) return error ? <ErrorState compact title={error} /> : <LoadingState rows={2} label="Loading runbook" />;
  const runbook = panel.runbook;
  const open = panel.executions.some((e) => e.state !== "failed");
  const declined = panel.review_state === "resolved" && !panel.approved;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">AI proposal · {panel.runbook_id ?? "—"}</span>
        {runbook && (
          <>
            <span className="text-muted-foreground">{runbook.title}</span>
            <Badge variant={runbook.risk === "high" ? "danger" : "info"}>
              {runbook.risk === "high" ? "High risk" : "Low risk"}
            </Badge>
            {runbook.target_rule === "reporter" && <Badge variant="neutral">Requester only</Badge>}
            <Badge variant="neutral">{runbook.executor}</Badge>
          </>
        )}
      </div>
      {declined && (
        <Alert variant="info" className="text-xs">
          <AlertDescription>
            This runbook proposal was {DECISION_LABEL[panel.review_decision ?? ""] ?? "not approved"} during review and will not run.
          </AlertDescription>
        </Alert>
      )}
      {!declined && !runbook && (
        <Alert variant="warn" className="text-xs">
          <AlertDescription>
            Runbook <span className="font-mono">{panel.runbook_id ?? "(unknown)"}</span> is not in the catalog, so it cannot run.
          </AlertDescription>
        </Alert>
      )}
      {!declined && runbook && !runbook.runnable && (
        <Alert variant="warn" className="text-xs">
          <AlertDescription>This runbook isn&apos;t enabled in the catalog yet, so it can&apos;t run.</AlertDescription>
        </Alert>
      )}
      {!declined && runbook && !open && (
        <form
          className="flex flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => api.post(`/api/itsm/review-items/${itemId}/execute`, { payload }));
          }}
        >
          <p className="text-xs text-muted-foreground">
            The AI proposed this data. Check and correct it before running: what runs is exactly what you see here.
          </p>
          {Object.keys(payload).map((field) => (
            <PayloadField
              key={field}
              field={field}
              value={payload[field]}
              runbook={runbook}
              onChange={(next) => setPayload({ ...payload, [field]: next })}
            />
          ))}
          <div>
            <Button type="submit" disabled={busy || !panel.approved || !runbook.runnable}>
              Run runbook
            </Button>
            {!panel.approved && (
              <span className="ml-3 text-xs text-muted-foreground">
                Approve it under Your decision first.
              </span>
            )}
          </div>
        </form>
      )}
      {error && (
        <Alert variant="danger" className="text-sm">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {panel.executions.length > 0 && (
        <ul className="flex flex-col gap-2">
          {panel.executions.map((e) => (
            <Execution
              key={e.id}
              execution={e}
              busy={busy}
              onResolve={(state, note) => void run(() => api.post(`/api/itsm/executions/${e.id}/resolve`, { state, note }))}
            />
          ))}
        </ul>
      )}
    </div>
  );
}

export function ManualRunbooks({
  publicId,
  reporter,
  canRun,
  suggestion,
  onChanged,
}: {
  publicId: string;
  reporter: string;
  canRun: boolean;
  /** The runbook the AI suggests, and the values it would fill in. */
  suggestion?: ProposedRunbookOut | null;
  onChanged: () => void;
}) {
  const [data, setData] = useState<TicketRunbooksOut | null>(null);
  const [selectedCode, setSelectedCode] = useState("");
  const [payload, setPayload] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api
      .get<TicketRunbooksOut>(`/api/itsm/tickets/${encodeURIComponent(publicId)}/runbooks`)
      .then(setData)
      .catch((err) => setError(message(err)));
  }, [publicId]);

  useEffect(load, [load]);

  const selected = data?.catalog.find((r) => r.code === selectedCode) ?? null;

  const choose = (code: string) => {
    setSelectedCode(code);
    setError(null);
    const rb = data?.catalog.find((r) => r.code === code) ?? null;
    if (!rb) {
      setPayload({});
      return;
    }
    const groups = allowedGroupsOf(rb);
    const next: Record<string, string> = {};
    const servers = data?.servers ?? [];
    for (const f of rb.run_fields) {
      if (f === "target_username") next[f] = reporter;
      else if (f === "group" && groups.length > 0) next[f] = groups[0];
      else if (f === "server_id" && servers.length === 1) next[f] = servers[0].resource_id;
      else next[f] = "";
    }
    setPayload(next);
  };

  const suggested = suggestion ? (data?.catalog.find((r) => r.code === suggestion.proposed_runbook_id) ?? null) : null;
  const useSuggestion = () => {
    if (!suggestion || !suggested) return;
    choose(suggested.code);
    setPayload((filled) => {
      const next = { ...filled };
      for (const [k, v] of Object.entries(suggestion.proposed_payload)) if (k in next && v != null) next[k] = String(v);
      return next;
    });
  };

  const run = async (call: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await call();
      setSelectedCode("");
      setPayload({});
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
      load();
      onChanged();
    }
  };

  if (!data) return error ? <ErrorState compact title={error} /> : null;
  if (!canRun && data.executions.length === 0) return null;

  return (
    <div className="flex flex-col gap-3">
      {suggestion && selectedCode === "" && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-dashed border-proposal/50 bg-proposal-soft/45 px-3 py-2.5">
          <p className="min-w-0 text-sm">
            <span className="font-semibold text-proposal">The AI suggests</span>{" "}
            {suggested ? (
              <>
                <span className="font-medium">{suggested.title}</span>
                <span className="text-muted-foreground"> · check the values before you run it</span>
              </>
            ) : (
              <span className="text-muted-foreground">
                {suggestion.proposed_runbook_id}, which isn&apos;t in the catalog or can&apos;t run now
              </span>
            )}
          </p>
          {suggested && canRun && (
            <Button size="sm" variant="outline" disabled={busy} onClick={useSuggestion}>
              Use this runbook
            </Button>
          )}
        </div>
      )}
      {canRun && (
        <div className="flex flex-col gap-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="manual-runbook-select" className="text-xs font-medium text-muted-foreground">
              Run a catalog runbook
            </label>
            {data.catalog.length === 0 ? (
              <span className="text-xs text-muted-foreground">No enabled runbooks in the catalog.</span>
            ) : (
              <Select value={selectedCode} onValueChange={(v) => choose(v)} disabled={busy}>
                <SelectTrigger className="max-w-sm text-sm" id="manual-runbook-select">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="">Choose a runbook…</SelectItem>
                  {data.catalog.map((r) => (
                    <SelectItem key={r.code} value={r.code}>
                      {r.code} — {r.title}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </div>
          {selected && (
            <form
              className="flex flex-col gap-2 rounded-md border border-border bg-muted/20 p-3"
              onSubmit={(e) => {
                e.preventDefault();
                void run(() =>
                  api.post(
                    `/api/itsm/tickets/${encodeURIComponent(publicId)}/runbooks/${encodeURIComponent(selected.code)}/execute`,
                    { payload },
                  ),
                );
              }}
            >
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-medium">{selected.title}</span>
                <Badge variant={selected.risk === "high" ? "danger" : "info"}>
                  {selected.risk === "high" ? "High risk" : "Low risk"}
                </Badge>
                {selected.target_rule === "reporter" && <Badge variant="neutral">Requester only</Badge>}
                <Badge variant="neutral">{selected.executor}</Badge>
              </div>
              {Object.keys(payload).map((field) => (
                <PayloadField
                  key={field}
                  field={field}
                  value={payload[field]}
                  runbook={selected}
                  servers={data.servers}
                  onChange={(next) => setPayload({ ...payload, [field]: next })}
                />
              ))}
              <div className="flex items-center gap-2 pt-1">
                <Button type="submit" size="sm" disabled={busy || ("server_id" in payload && !payload.server_id)}>
                  Run {selected.code}
                </Button>
                <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => choose("")}>
                  Cancel
                </Button>
              </div>
            </form>
          )}
        </div>
      )}
      {error && (
        <Alert variant="danger" className="text-sm">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {data.executions.length > 0 && (
        <ul className="flex flex-col gap-2">
          {data.executions.map((e) => (
            <Execution
              key={e.id}
              execution={e}
              busy={busy}
              onResolve={(state, note) => void run(() => api.post(`/api/itsm/executions/${e.id}/resolve`, { state, note }))}
            />
          ))}
        </ul>
      )}
    </div>
  );
}
