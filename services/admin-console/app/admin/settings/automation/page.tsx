"use client";

// Automation (F18, ADR-0062): n8n's principals and their tokens, idle timers, and the writes
// automations sent.

import { useCallback, useEffect, useState } from "react";
import Switch from "@/components/Switch";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, TableStatus } from "@/components/ui/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { P, can } from "@/lib/permissions";
import type {
  AutomationGrantableOut,
  AutomationIdleTimerOut,
  AutomationPrincipalOut,
  AutomationTokenOut,
  AutomationWriteOut,
} from "@/lib/types/generated";

interface WorkflowRow {
  id: string;
  name: string;
}

interface WorkflowDetail extends WorkflowRow {
  statuses: { key: string; name: string }[];
}

interface PrincipalDraft {
  name: string;
  description: string;
  permissions: string[];
  reason: string;
}

interface TimerDraft {
  workflow_id: string;
  status_key: string;
  business_minutes: number;
  reason: string;
}

const NO_PRINCIPAL: PrincipalDraft = { name: "", description: "", permissions: [], reason: "" };

function refusal(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  if (err.code === "permission_not_grantable") return "An automation holds only the permissions listed here.";
  if (err.code === "cannot_grant_unheld") return "You can only grant permissions you hold.";
  if (err.code === "principal_name_taken") return "That name is taken.";
  if (err.code === "principal_name_invalid") return "A name is 2 to 49 lower-case letters, digits or dashes.";
  if (err.code === "timer_exists") return "That timer exists already.";
  if (err.code === "timer_status_unknown") return "The workflow has no such status.";
  if (err.status === 403) return "You don't have permission for this.";
  return err.message;
}

function askReason(what: string): string | null {
  const reason = window.prompt(`Why ${what}?`)?.trim();
  return reason ? reason : null;
}

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString() : "—";
}

export default function AutomationPage() {
  const user = useRequireAuth();
  const manages = !!user && can(user, P.automationManage);
  const setsTimers = !!user && can(user, P.workflowsManage);

  const [principals, setPrincipals] = useState<AutomationPrincipalOut[] | null>(null);
  const [grantable, setGrantable] = useState<AutomationGrantableOut[]>([]);
  const [writes, setWrites] = useState<AutomationWriteOut[] | null>(null);
  const [timers, setTimers] = useState<AutomationIdleTimerOut[] | null>(null);
  const [workflows, setWorkflows] = useState<WorkflowRow[]>([]);
  const [statuses, setStatuses] = useState<WorkflowDetail["statuses"]>([]);
  const [draft, setDraft] = useState<PrincipalDraft | null>(null);
  const [timerDraft, setTimerDraft] = useState<TimerDraft | null>(null);
  const [secret, setSecret] = useState<AutomationTokenOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      if (manages) {
        const [p, g, w] = await Promise.all([
          api.get<AutomationPrincipalOut[]>("/api/automation/principals"),
          api.get<AutomationGrantableOut[]>("/api/automation/grantable"),
          api.get<AutomationWriteOut[]>("/api/automation/writes"),
        ]);
        setPrincipals(p);
        setGrantable(g);
        setWrites(w.slice(0, 50));
      }
      if (setsTimers) {
        const [t, wf] = await Promise.all([
          api.get<AutomationIdleTimerOut[]>("/api/automation/idle-timers"),
          api.get<WorkflowRow[]>("/api/lifecycle/workflows"),
        ]);
        setTimers(t);
        setWorkflows(wf);
      }
    } catch (err) {
      setError(refusal(err, "Couldn't load automation."));
    }
  }, [manages, setsTimers]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  useEffect(() => {
    if (!timerDraft?.workflow_id) return setStatuses([]);
    api
      .get<WorkflowDetail>(`/api/lifecycle/workflows/${timerDraft.workflow_id}`)
      .then((w) => setStatuses(w.statuses))
      .catch(() => setStatuses([]));
  }, [timerDraft?.workflow_id]);

  if (!user) return null;

  const act = async (run: () => Promise<unknown>, fallback: string) => {
    setError(null);
    try {
      await run();
      await load();
    } catch (err) {
      setError(refusal(err, fallback));
    }
  };

  const createPrincipal = () =>
    draft &&
    act(async () => {
      await api.post("/api/automation/principals", draft);
      setDraft(null);
    }, "Couldn't create the automation.");

  const issueToken = (p: AutomationPrincipalOut) => {
    const reason = askReason(`issue a new token for ${p.name} (its current one stops working)`);
    if (!reason) return;
    void act(async () => setSecret(await api.post<AutomationTokenOut>(`/api/automation/principals/${p.id}/tokens`, { reason })), "Couldn't issue a token.");
  };

  const changeState = (p: AutomationPrincipalOut, action: "suspend" | "resume" | "revoke") => {
    const reason = askReason(`${action} ${p.name}${action === "revoke" ? " for good" : ""}`);
    if (!reason) return;
    void act(() => api.post(`/api/automation/principals/${p.id}/${action}`, { reason }), `Couldn't ${action} it.`);
  };

  const createTimer = () =>
    timerDraft &&
    act(async () => {
      await api.post("/api/automation/idle-timers", timerDraft);
      setTimerDraft(null);
    }, "Couldn't create the timer.");

  const setTimerActive = (t: AutomationIdleTimerOut, is_active: boolean) => {
    const reason = askReason(`turn this timer ${is_active ? "on" : "off"}`);
    if (!reason) return;
    void act(() => api.patch(`/api/automation/idle-timers/${t.id}`, { is_active, reason }), "Couldn't change the timer.");
  };

  const togglePermission = (urn: string) =>
    draft && setDraft({ ...draft, permissions: draft.permissions.includes(urn) ? draft.permissions.filter((p) => p !== urn) : [...draft.permissions, urn] });

  return (
    <Page width="record" className="flex flex-col gap-4">
      <PageHeader
        className="mb-2"
        eyebrow="Admin / Settings"
        title="Automation"
        description={
          <>
            n8n flows act through their own accounts, only on the routes automation may call, behind the automation flag in Rollout. Every write is
            recorded below.
          </>
        }
        actions={manages && !draft ? <Button onClick={() => setDraft({ ...NO_PRINCIPAL })}>New automation account</Button> : null}
      />

      {error && <ErrorState title={error} />}

      {secret && (
        <Card className="flex flex-col gap-2 border-warning p-4">
          <p className="text-sm font-medium">Copy this token now; it is never shown again.</p>
          <code className="break-all rounded bg-muted px-2 py-1 text-xs">{secret.secret}</code>
          <p className="text-xs text-muted-foreground">
            n8n sends it as <code>Authorization: Automation &lt;token&gt;</code>.
          </p>
          <div>
            <Button variant="outline" onClick={() => setSecret(null)}>
              Done
            </Button>
          </div>
        </Card>
      )}

      {draft && (
        <Card asChild>
          <form
            className="flex flex-col gap-3 p-4"
            onSubmit={(e) => {
              e.preventDefault();
              void createPrincipal();
            }}
          >
            <h2 className="eyebrow !text-foreground/80">New automation account</h2>
            <div className="flex flex-wrap gap-3">
              <label className="flex w-[240px] flex-col gap-1">
                <span className="text-xs font-medium text-foreground/80">Name (one per n8n flow)</span>
                <Input required maxLength={49} pattern="[a-z0-9][a-z0-9-]{1,48}" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} placeholder="remind-waiting" />
              </label>
              <label className="flex min-w-[280px] flex-1 flex-col gap-1">
                <span className="text-xs font-medium text-foreground/80">Description</span>
                <Input maxLength={500} value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
              </label>
            </div>
            <fieldset className="flex flex-col gap-1">
              <legend className="text-[11px] text-muted-foreground">What it may do</legend>
              <div className="flex flex-wrap gap-x-4 gap-y-1.5 pt-1">
                {grantable.map((g) => (
                  <label key={g.permission} className="flex items-center gap-1.5 text-xs" title={g.permission}>
                    <Checkbox checked={draft.permissions.includes(g.permission)} onCheckedChange={() => togglePermission(g.permission)} />
                    {g.label}
                  </label>
                ))}
              </div>
            </fieldset>
            <label className="flex max-w-[640px] flex-col gap-1">
              <span className="text-xs font-medium text-foreground/80">Reason</span>
              <Input required maxLength={500} value={draft.reason} onChange={(e) => setDraft({ ...draft, reason: e.target.value })} />
            </label>
            <div className="flex gap-2">
              <Button variant="outline" type="button" onClick={() => setDraft(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={draft.permissions.length === 0}>
                Create
              </Button>
            </div>
          </form>
        </Card>
      )}

      {manages && (
        <Card className="overflow-x-auto">
          <Table className="min-w-[860px] text-xs">
            <TableHeader>
              <TableRow>
                <TableHead>Account</TableHead>
                <TableHead>State</TableHead>
                <TableHead>May do</TableHead>
                <TableHead>Token</TableHead>
                <TableHead>Last used</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {principals?.map((p) => (
                <TableRow key={p.id}>
                  <TableCell>
                    <div className="font-medium">{p.name}</div>
                    <div className="text-muted-foreground">{p.description}</div>
                  </TableCell>
                  <TableCell>{p.state}</TableCell>
                  <TableCell>{p.permissions.map((urn) => grantable.find((g) => g.permission === urn)?.label ?? urn).join(", ")}</TableCell>
                  <TableCell className="num">{p.token_prefix ? `${p.token_prefix}…` : "none"}</TableCell>
                  <TableCell>{when(p.token_last_used_at)}</TableCell>
                  <TableCell className="space-x-2 whitespace-nowrap text-right">
                    {p.state !== "revoked" && (
                      <>
                        <Button variant="link" size="inline" className="text-xs" onClick={() => issueToken(p)}>
                          New token
                        </Button>
                        <Button variant="link" size="inline" className="text-xs" onClick={() => changeState(p, p.state === "active" ? "suspend" : "resume")}>
                          {p.state === "active" ? "Suspend" : "Resume"}
                        </Button>
                        <Button variant="link" size="inline" className="text-xs text-danger" onClick={() => changeState(p, "revoke")}>
                          Revoke
                        </Button>
                      </>
                    )}
                  </TableCell>
                </TableRow>
              ))}
              <TableStatus colSpan={6} rows={principals} error={!!error} empty={<EmptyState compact title="No automation accounts yet" />} />
            </TableBody>
          </Table>
        </Card>
      )}

      {setsTimers && (
        <section className="flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <h2 className="eyebrow !text-foreground/80">Idle timers: ticket.idle after this long in a status (business time)</h2>
            {!timerDraft && (
              <Button variant="outline" onClick={() => setTimerDraft({ workflow_id: "", status_key: "", business_minutes: 1440, reason: "" })}>
                New timer
              </Button>
            )}
          </div>
          {timerDraft && (
            <Card asChild>
              <form
                className="flex flex-wrap items-end gap-3 p-4"
                onSubmit={(e) => {
                  e.preventDefault();
                  void createTimer();
                }}
              >
                <label className="flex flex-col gap-1 text-xs">
                  Workflow
                  <select required className="rounded border px-2 py-1" value={timerDraft.workflow_id} onChange={(e) => setTimerDraft({ ...timerDraft, workflow_id: e.target.value, status_key: "" })}>
                    <option value="">Choose…</option>
                    {workflows.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-xs">
                  Status
                  <select required className="rounded border px-2 py-1" value={timerDraft.status_key} onChange={(e) => setTimerDraft({ ...timerDraft, status_key: e.target.value })}>
                    <option value="">Choose…</option>
                    {statuses.map((s) => (
                      <option key={s.key} value={s.key}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex w-[160px] flex-col gap-1 text-xs">
                  Business minutes
                  <Input required type="number" min={1} value={timerDraft.business_minutes} onChange={(e) => setTimerDraft({ ...timerDraft, business_minutes: Number(e.target.value) })} />
                </label>
                <label className="flex min-w-[240px] flex-1 flex-col gap-1 text-xs">
                  Reason
                  <Input required maxLength={500} value={timerDraft.reason} onChange={(e) => setTimerDraft({ ...timerDraft, reason: e.target.value })} />
                </label>
                <Button variant="outline" type="button" onClick={() => setTimerDraft(null)}>
                  Cancel
                </Button>
                <Button type="submit">Create</Button>
              </form>
            </Card>
          )}
          <Card className="overflow-x-auto">
            <Table className="min-w-[640px] text-xs">
              <TableHeader>
                <TableRow>
                  <TableHead>Workflow</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Business minutes</TableHead>
                  <TableHead>Active</TableHead>
                  <TableHead>Reason</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {timers?.map((t) => (
                  <TableRow key={t.id}>
                    <TableCell>{t.workflow}</TableCell>
                    <TableCell className="font-mono">{t.status_key}</TableCell>
                    <TableCell className="num">{t.business_minutes}</TableCell>
                    <TableCell>
                      <Switch checked={t.is_active} label="Timer active" onChange={(next) => setTimerActive(t, next)} />
                    </TableCell>
                    <TableCell>{t.change_reason}</TableCell>
                  </TableRow>
                ))}
                <TableStatus colSpan={5} rows={timers} error={!!error} empty={<EmptyState compact title="No idle timers yet" />} />
              </TableBody>
            </Table>
          </Card>
        </section>
      )}

      {manages && (
        <section className="flex flex-col gap-2">
          <h2 className="eyebrow !text-foreground/80">Recent automation writes</h2>
          <Card className="overflow-x-auto">
            <Table className="min-w-[860px] text-xs">
              <TableHeader>
                <TableRow>
                  <TableHead>When</TableHead>
                  <TableHead>Account</TableHead>
                  <TableHead>Call</TableHead>
                  <TableHead>Hops</TableHead>
                  <TableHead>Answer</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {writes?.map((w) => (
                  <TableRow key={w.id}>
                    <TableCell>{when(w.created_at)}</TableCell>
                    <TableCell>{w.principal}</TableCell>
                    <TableCell className="font-mono">
                      {w.method} {w.path}
                    </TableCell>
                    <TableCell className="num">{w.hops}</TableCell>
                    <TableCell className={w.refusal ? "text-danger" : ""}>{w.refusal || w.status_code}</TableCell>
                  </TableRow>
                ))}
                <TableStatus colSpan={5} rows={writes} error={!!error} empty={<EmptyState compact title="No writes yet" />} />
              </TableBody>
            </Table>
          </Card>
        </section>
      )}
    </Page>
  );
}
