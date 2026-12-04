"use client";

import Link from "next/link";
import { useState } from "react";
import Modal from "@/components/Modal";
import { ActionsEditor } from "@/components/workflow/Editors";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { dateTime, relativeTime } from "@/lib/format";
import type { Action, Catalog, Field, Status, Workflow } from "@/lib/lifecycle";
import type {
  ConditionCatalogOut,
  EventRuleOut,
  EventRuleRunOut,
  IdleTimerOut,
} from "@/lib/types/generated";

interface ClauseDraft {
  path: string;
  op: string;
  value: string;
}

const UNARY_OPS = new Set(["is_empty", "not_empty"]);
const LIST_OPS = new Set(["in", "not_in"]);
const NUM_OPS = new Set(["gt", "gte", "lt", "lte"]);

function serializeClause(
  c: ClauseDraft,
  valueType: string | undefined,
): { path: string; op: string; value: unknown } {
  if (UNARY_OPS.has(c.op)) return { path: c.path, op: c.op, value: null };
  if (LIST_OPS.has(c.op)) {
    const items = c.value
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    return {
      path: c.path,
      op: c.op,
      value:
        valueType === "number"
          ? items.map((s) => {
              const n = Number(s);
              return Number.isFinite(n) ? n : s;
            })
          : items,
    };
  }
  if (NUM_OPS.has(c.op) || valueType === "number") {
    const trimmed = c.value.trim();
    if (trimmed !== "") {
      const num = Number(trimmed);
      if (Number.isFinite(num)) return { path: c.path, op: c.op, value: num };
    }
    return { path: c.path, op: c.op, value: c.value };
  }
  if (valueType === "boolean") {
    if (c.value === "true") return { path: c.path, op: c.op, value: true };
    if (c.value === "false") return { path: c.path, op: c.op, value: false };
  }
  return { path: c.path, op: c.op, value: c.value };
}

function hydrateClause(raw: Record<string, unknown>): ClauseDraft {
  const val = raw.value;
  return {
    path: String(raw.path ?? ""),
    op: String(raw.op ?? "eq"),
    value: Array.isArray(val) ? val.join(", ") : val == null ? "" : String(val),
  };
}

function toActionDrafts(actions: EventRuleOut["actions"]): Action[] {
  return actions.map((a) => ({
    id: a.id,
    action: a.action,
    params: Object.fromEntries(
      Object.entries(a.params ?? {}).map(([k, v]) => [k, v == null ? "" : String(v)]),
    ),
    position: (a.position as Action["position"]) || "after",
    is_active: a.is_active,
  }));
}

export function formatMinutes(mins: number): string {
  if (mins >= 480 && mins % 480 === 0) {
    const days = mins / 480;
    return `${days} biz ${days === 1 ? "day" : "days"} (${mins}m)`;
  }
  if (mins >= 60 && mins % 60 === 0) {
    const hours = mins / 60;
    return `${hours}h (${mins}m)`;
  }
  return `${mins}m`;
}

export interface EventRulePreset {
  name?: string;
  event?: string;
  status_id?: string | null;
  actions?: Action[];
}

export function EventRuleDialog({
  workflowId,
  existing,
  preset,
  conditionCatalog,
  lifecycleCatalog,
  statuses,
  fields,
  workflows,
  onClose,
  onSaved,
}: {
  workflowId: string;
  existing: EventRuleOut | null;
  preset?: EventRulePreset;
  conditionCatalog: ConditionCatalogOut;
  lifecycleCatalog: Catalog;
  statuses: Status[];
  fields: Field[];
  workflows: Workflow[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const nonTriageStatuses = statuses.filter((s) => s.key !== "new");
  const [name, setName] = useState(existing?.name ?? preset?.name ?? "");
  const [event, setEvent] = useState(
    existing?.event ?? preset?.event ?? conditionCatalog.events[0]?.code ?? "ticket.requester_replied",
  );
  const [statusId, setStatusId] = useState<string>(
    existing ? (existing.status_id ?? "") : (preset?.status_id ?? ""),
  );
  const [clauses, setClauses] = useState<ClauseDraft[]>(
    (existing?.conditions ?? []).map((c) => hydrateClause(c as Record<string, unknown>)),
  );
  const [actions, setActions] = useState<Action[]>(
    existing ? toActionDrafts(existing.actions) : (preset?.actions ?? []),
  );
  const [order, setOrder] = useState(String(existing?.order ?? 0));
  const [isActive, setIsActive] = useState(existing?.is_active ?? true);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const allPaths = [
    ...conditionCatalog.paths.map((p) => ({
      value: p.path,
      label: `${p.path} — ${p.label}`,
      valueType: p.value_type,
    })),
    ...fields.map((f) => ({
      value: `field.${f.name}`,
      label: `field.${f.name} — Custom field`,
      valueType: f.field_type === "number" ? "number" : f.field_type === "boolean" ? "boolean" : "string",
    })),
  ];
  const typeByPath = Object.fromEntries(allPaths.map((p) => [p.value, p.valueType]));

  const submit = async () => {
    if (!name.trim()) {
      setError("Give this event rule a name.");
      return;
    }
    if (actions.length === 0) {
      setError("Add at least one action to run when this event fires.");
      return;
    }
    if (!reason.trim()) {
      setError("Say why this event rule is being added or changed.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const body = {
        name: name.trim(),
        event,
        status_id: statusId || null,
        conditions: clauses.map((c) => serializeClause(c, typeByPath[c.path])),
        actions: actions.map((a) => ({
          action: a.action,
          params: a.params,
          position: "after",
          is_active: a.is_active,
        })),
        order: Number(order) || 0,
        is_active: isActive,
        reason: reason.trim(),
      };
      if (existing) {
        await api.patch(`/api/lifecycle/event-rules/${existing.id}`, body);
      } else {
        await api.post(`/api/lifecycle/workflows/${workflowId}/event-rules`, body);
      }
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save event rule.");
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!existing) return;
    if (!reason.trim()) {
      setError("Say why this event rule is being deleted.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.delete(`/api/lifecycle/event-rules/${existing.id}`, { reason: reason.trim() });
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete event rule.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open title={existing ? `Edit event rule · ${existing.name}` : "New event rule"} onClose={onClose}>
      <div className="flex max-h-[75vh] flex-col gap-4 overflow-y-auto pr-1">
        {error && <p className="rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{error}</p>}

        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium">Rule name</span>
          <Input value={name} placeholder="e.g. 3-day waiting reminder" onChange={(e) => setName(e.target.value)} />
        </label>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium">When event fires</span>
            <Select value={event} onValueChange={(v) => setEvent(v)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {conditionCatalog.events.map((ev) => (
                  <SelectItem key={ev.code} value={ev.code}>
                    {ev.code} — {ev.label_en}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium">At status</span>
            <Select value={statusId} onValueChange={(v) => setStatusId(v)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="">Any status (non-triage)</SelectItem>
                {nonTriageStatuses.map((s) => (
                  <SelectItem key={s.id} value={s.id}>
                    {s.name} ({s.key})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
        </div>

        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium">Conditions (all must hold)</span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() =>
                setClauses((prev) => [
                  ...prev,
                  { path: allPaths[0]?.value ?? "ticket.priority", op: "eq", value: "" },
                ])
              }
            >
              + Condition
            </Button>
          </div>
          {clauses.length === 0 && (
            <p className="text-xs text-muted-foreground">No conditions — runs whenever this event occurs.</p>
          )}
          {clauses.map((c, idx) => (
            <div key={idx} className="grid grid-cols-[1fr_110px_1fr_auto] items-center gap-2">
              <Select value={c.path} onValueChange={(v) =>
                  setClauses((prev) => prev.map((item, i) => (i === idx ? { ...item, path: v } : item)))}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {allPaths.map((p) => (
                    <SelectItem key={p.value} value={p.value}>
                      {p.value}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select value={c.op} onValueChange={(v) =>
                  setClauses((prev) => prev.map((item, i) => (i === idx ? { ...item, op: v } : item)))}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {conditionCatalog.operators.map((op) => (
                    <SelectItem key={op} value={op}>
                      {op}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {UNARY_OPS.has(c.op) ? (
                <span className="text-xs text-muted-foreground">—</span>
              ) : (
                <Input
                  value={c.value}
                  placeholder={LIST_OPS.has(c.op) ? "P1, P2" : "value"}
                  onChange={(e) =>
                    setClauses((prev) => prev.map((item, i) => (i === idx ? { ...item, value: e.target.value } : item)))
                  }
                />
              )}
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="text-danger"
                onClick={() => setClauses((prev) => prev.filter((_, i) => i !== idx))}
              >
                ×
              </Button>
            </div>
          ))}
        </div>

        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium">Actions (run in order)</span>
          <ActionsEditor
            actions={actions}
            onChange={setActions}
            catalog={lifecycleCatalog}
            where="event"
            context={{ fields, statuses, workflows }}
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium">Order</span>
            <Input type="number" value={order} onChange={(e) => setOrder(e.target.value)} />
          </label>
          <label className="mt-6 flex items-center gap-2 text-sm">
            <input type="checkbox" checked={isActive} onChange={(e) => setIsActive(e.target.checked)} />
            <span>Active</span>
          </label>
        </div>

        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium">Reason (required)</span>
          <Input value={reason} placeholder="Why are you changing this event rule?" onChange={(e) => setReason(e.target.value)} />
        </label>

        <div className="flex items-center justify-between gap-2 pt-2">
          {existing ? (
            <Button variant="outline" className="text-danger" disabled={busy} onClick={() => void remove()}>
              Delete
            </Button>
          ) : (
            <span />
          )}
          <div className="flex gap-2">
            <Button variant="outline" disabled={busy} onClick={onClose}>
              Cancel
            </Button>
            <Button disabled={busy} onClick={() => void submit()}>
              {busy ? "Saving…" : "Save"}
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}

export function IdleTimerDialog({
  workflowId,
  statuses,
  defaultStatusKey,
  onClose,
  onSaved,
}: {
  workflowId: string;
  statuses: Status[];
  defaultStatusKey?: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const eligible = statuses.filter((s) => s.key !== "new");
  const [statusKey, setStatusKey] = useState(
    defaultStatusKey ?? eligible.find((s) => !s.is_pipeline)?.key ?? eligible[0]?.key ?? "",
  );
  const [minutes, setMinutes] = useState("1440");
  const [repeat, setRepeat] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!reason.trim()) {
      setError("Say why this idle timer is being added.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.post(`/api/lifecycle/workflows/${workflowId}/idle-timers`, {
        status_key: statusKey,
        business_minutes: Number(minutes),
        repeat,
        reason: reason.trim(),
      });
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create idle timer.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open title="New idle timer" onClose={onClose}>
      <div className="flex flex-col gap-4">
        {error && <p className="rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{error}</p>}
        <p className="text-xs text-muted-foreground">
          Emits <code>ticket.idle</code> on the event bus once a ticket sits in the chosen status for N business minutes.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium">Status</span>
            <Select value={statusKey} onValueChange={(v) => setStatusKey(v)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {eligible.map((s) => (
                  <SelectItem key={s.id} value={s.key}>
                    {s.name} ({s.key})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium">Business minutes</span>
            <Input type="number" min={1} value={minutes} onChange={(e) => setMinutes(e.target.value)} />
            <span className="text-[11px] text-muted-foreground">480 = 1 biz day · 1440 = 3 days · 3360 = 7 days</span>
          </label>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={repeat} onChange={(e) => setRepeat(e.target.checked)} />
          <span>Repeat every interval while the ticket stays in this status</span>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium">Reason (required)</span>
          <Input value={reason} placeholder="e.g. Trigger 3-day waiting reminder" onChange={(e) => setReason(e.target.value)} />
        </label>
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="outline" disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy} onClick={() => void submit()}>
            {busy ? "Adding…" : "Add timer"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

const OUTCOME_VARIANT: Record<string, "ok" | "danger" | "warn" | "neutral"> = {
  succeeded: "ok",
  failed: "danger",
  queued: "warn",
  stale: "neutral",
};

export function AutomationWorkspace({
  statuses,
  rules,
  timers,
  runs,
  canEdit,
  onAddRule,
  onEditRule,
  onAddTimer,
  onReload,
}: {
  statuses: Status[];
  rules: EventRuleOut[];
  timers: IdleTimerOut[];
  runs: EventRuleRunOut[];
  canEdit: boolean;
  onAddRule: (preset?: EventRulePreset) => void;
  onEditRule: (rule: EventRuleOut) => void;
  onAddTimer: (statusKey?: string) => void;
  onReload: () => void;
}) {
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [timerError, setTimerError] = useState<string | null>(null);
  const statusNameByKey = Object.fromEntries(statuses.map((s) => [s.key, s.name]));

  const filteredRules = rules.filter((r) => {
    if (statusFilter === "all") return true;
    if (statusFilter === "any") return !r.status_id;
    return r.status_key === statusFilter;
  });

  const usedStatusKeys = Array.from(
    new Set(rules.map((r) => r.status_key).filter((k): k is string => Boolean(k))),
  );
  const failedRuns = runs.filter((r) => r.outcome === "failed").length;

  const toggleTimer = async (t: IdleTimerOut) => {
    const why = window.prompt(t.is_active ? "Reason to pause this timer:" : "Reason to enable this timer:");
    if (!why?.trim()) return;
    setTimerError(null);
    try {
      await api.patch(`/api/lifecycle/idle-timers/${t.id}`, { is_active: !t.is_active, reason: why.trim() });
      onReload();
    } catch (err) {
      setTimerError(err instanceof ApiError ? err.message : "Could not update idle timer.");
    }
  };

  const toggleRepeat = async (t: IdleTimerOut) => {
    const why = window.prompt(
      t.repeat ? "Reason to switch timer to once per stay:" : "Reason to repeat timer every interval:",
    );
    if (!why?.trim()) return;
    setTimerError(null);
    try {
      await api.patch(`/api/lifecycle/idle-timers/${t.id}`, { repeat: !t.repeat, reason: why.trim() });
      onReload();
    } catch (err) {
      setTimerError(err instanceof ApiError ? err.message : "Could not update idle timer.");
    }
  };

  const deleteTimer = async (t: IdleTimerOut) => {
    const why = window.prompt("Reason to delete this idle timer:");
    if (!why?.trim()) return;
    setTimerError(null);
    try {
      await api.delete(`/api/lifecycle/idle-timers/${t.id}`, { reason: why.trim() });
      onReload();
    } catch (err) {
      setTimerError(err instanceof ApiError ? err.message : "Could not delete idle timer.");
    }
  };

  return (
    <div className="flex flex-col gap-5">
      {/* Section 1: Event rules */}
      <Card className="overflow-hidden" data-tour="wf-event-rules">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold">Event rules ({rules.length})</h2>
            <p className="text-xs text-muted-foreground">
              Run ordered actions (comments, priority, fields, webhooks, or moves) when a domain event commits.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {rules.length > 0 && (
              <Select value={statusFilter} onValueChange={(v) => setStatusFilter(v)}>
                <SelectTrigger className="w-44" aria-label="Filter event rules by status">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All scopes ({rules.length})</SelectItem>
                  <SelectItem value="any">Any status ({rules.filter((r) => !r.status_id).length})</SelectItem>
                  {usedStatusKeys.map((key) => (
                    <SelectItem key={key} value={key}>
                      {statusNameByKey[key] ?? key}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
            {canEdit && (
              <Button size="sm" onClick={() => onAddRule()}>
                + Add rule
              </Button>
            )}
          </div>
        </div>
        {filteredRules.length === 0 ? (
          <p className="px-6 py-10 text-center text-sm text-muted-foreground">
            {rules.length === 0
              ? "No event rules yet. Add one to react to replies, idle timers, SLA breaches, or assignments."
              : "No event rules match that status filter."}
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Rule</TableHead>
                <TableHead>When</TableHead>
                <TableHead>Scope</TableHead>
                <TableHead>Conditions</TableHead>
                <TableHead>Actions</TableHead>
                <TableHead>State</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {filteredRules.map((r) => (
                <TableRow key={r.id}>
                  <TableCell className="font-medium">
                    {r.name}
                    <span className="ml-2 text-xs text-muted-foreground">#{r.order}</span>
                  </TableCell>
                  <TableCell className="font-mono text-xs">⚡ {r.event}</TableCell>
                  <TableCell className="text-xs">
                    {r.status_key ? (
                      <span>{r.status_name ?? r.status_key}</span>
                    ) : (
                      <span className="text-muted-foreground">Any status</span>
                    )}
                  </TableCell>
                  <TableCell className="max-w-xs truncate text-xs text-muted-foreground">
                    {r.conditions.length
                      ? r.conditions
                          .map(
                            (c) =>
                              `${String(c.path)} ${String(c.op)}${c.value != null ? ` ${String(c.value)}` : ""}`,
                          )
                          .join(" AND ")
                      : "Always"}
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      {r.actions.map((a) => (
                        <Badge key={a.id} variant={a.is_active ? "neutral" : "warn"}>
                          {a.action}
                        </Badge>
                      ))}
                    </div>
                  </TableCell>
                  <TableCell>
                    <Badge variant={r.is_active ? "ok" : "neutral"}>{r.is_active ? "Active" : "Off"}</Badge>
                  </TableCell>
                  <TableCell className="text-right">
                    {canEdit && (
                      <Button variant="link" size="inline" onClick={() => onEditRule(r)}>
                        Edit
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>

      {/* Section 2: Idle timers + Recent runs side-by-side */}
      <div className="grid gap-5 xl:grid-cols-2" data-tour="wf-idle-timers">
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold">Idle timers ({timers.length})</h2>
              <p className="text-xs text-muted-foreground">
                Emit <code>ticket.idle</code> after N business minutes in a status.
              </p>
            </div>
            {canEdit && (
              <Button variant="outline" size="sm" onClick={() => onAddTimer()}>
                + Add timer
              </Button>
            )}
          </div>
          {timerError && <p className="mx-4 mt-3 rounded-md bg-danger/10 px-3 py-2 text-xs text-danger">{timerError}</p>}
          {timers.length === 0 ? (
            <p className="px-6 py-8 text-center text-sm text-muted-foreground">
              No idle timers yet. Add one to drive timed reminders, auto-closes, or periodic checks.
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Status</TableHead>
                  <TableHead>After</TableHead>
                  <TableHead>Mode</TableHead>
                  <TableHead>State</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {timers.map((t) => (
                  <TableRow key={t.id}>
                    <TableCell className="text-xs font-medium">
                      {statusNameByKey[t.status_key] ?? t.status_key}
                    </TableCell>
                    <TableCell className="num text-xs">{formatMinutes(t.business_minutes)}</TableCell>
                    <TableCell>
                      <Badge variant="neutral">{t.repeat ? "Repeat" : "Once"}</Badge>
                    </TableCell>
                    <TableCell>
                      <Badge variant={t.is_active ? "ok" : "neutral"}>{t.is_active ? "On" : "Off"}</Badge>
                    </TableCell>
                    <TableCell className="text-right">
                      {canEdit && (
                        <span className="flex justify-end gap-2.5 text-xs">
                          <Button variant="link" size="inline" onClick={() => void toggleRepeat(t)}>
                            {t.repeat ? "Once" : "Repeat"}
                          </Button>
                          <Button variant="link" size="inline" onClick={() => void toggleTimer(t)}>
                            {t.is_active ? "Off" : "On"}
                          </Button>
                          <Button variant="link" size="inline" className="text-danger" onClick={() => void deleteTimer(t)}>
                            Delete
                          </Button>
                        </span>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>

        <Card className="overflow-hidden">
          <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold">
                Recent runs ({runs.length})
                {failedRuns > 0 && (
                  <Badge variant="danger" className="ml-2">
                    {failedRuns} failed
                  </Badge>
                )}
              </h2>
              <p className="text-xs text-muted-foreground">Failures appear first so misconfigured rules stand out.</p>
            </div>
          </div>
          {runs.length === 0 ? (
            <p className="px-6 py-8 text-center text-sm text-muted-foreground">
              No rule runs recorded for this workflow yet.
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Outcome</TableHead>
                  <TableHead>Ticket</TableHead>
                  <TableHead>Rule &amp; event</TableHead>
                  <TableHead>When</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {runs.slice(0, 15).map((r) => (
                  <TableRow key={r.id}>
                    <TableCell>
                      <Badge variant={OUTCOME_VARIANT[r.outcome] ?? "neutral"}>{r.outcome}</Badge>
                    </TableCell>
                    <TableCell>
                      <Link href={`/tickets/${encodeURIComponent(r.ticket_public_id)}`} className="num text-xs text-primary hover:underline">
                        {r.ticket_public_id}
                      </Link>
                    </TableCell>
                    <TableCell className="max-w-[220px] text-xs">
                      <span className="block truncate font-medium">{r.rule_name}</span>
                      <span className="block truncate font-mono text-[11px] text-muted-foreground">
                        {r.event}
                        {typeof r.detail?.message === "string"
                          ? ` · ${r.detail.message}`
                          : typeof r.detail?.failure_reason === "string"
                            ? ` · ${r.detail.failure_reason}`
                            : ""}
                      </span>
                    </TableCell>
                    <TableCell className="num text-xs text-muted-foreground" title={dateTime(r.created_at)}>
                      {relativeTime(r.created_at)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>
      </div>
    </div>
  );
}
