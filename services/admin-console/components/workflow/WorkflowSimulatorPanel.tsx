"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Lock,
  Play,
  RotateCcw,
  Sparkles,
  Undo2,
  XCircle,
  Zap,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useCategories } from "@/lib/categories";
import type {
  Field,
  SimArmedTimer,
  SimMoveOption,
  SimSlaState,
  SimTicketState,
  SimTraceEntry,
  SimTriggerMatch,
  WorkflowDetail,
} from "@/lib/lifecycle";
import type { ConditionCatalogOut } from "@/lib/types/generated";

export interface TraceGroup {
  id: number;
  label: string;
  entries: SimTraceEntry[];
}

const SLA_META: Record<SimSlaState, { label: string; variant: "ok" | "warn" | "neutral" }> = {
  running: { label: "SLA running", variant: "ok" },
  paused: { label: "SLA paused", variant: "warn" },
  stopped: { label: "SLA stopped", variant: "neutral" },
  not_started: { label: "SLA idle", variant: "neutral" },
};

const BRANCH_OPTIONS = [
  { value: "auto_route", label: "Auto-routed" },
  { value: "hitl", label: "Pending review (HITL)" },
  { value: "escalate", label: "Escalated" },
  { value: "block", label: "Blocked" },
];

const TRACE_BADGE: Record<SimTraceEntry["status"], "info" | "ok" | "fail" | "warn" | "brand"> = {
  info: "info",
  pass: "ok",
  fail: "fail" as never,
  warn: "warn",
  dry_run: "brand",
};

function traceVariant(status: SimTraceEntry["status"]): "info" | "ok" | "danger" | "warn" | "brand" {
  if (status === "fail") return "danger";
  return TRACE_BADGE[status] as "info" | "ok" | "warn" | "brand";
}

function TraceIcon({ entry }: { entry: SimTraceEntry }) {
  if (entry.status === "pass") return <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />;
  if (entry.status === "fail") return <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-600 dark:text-red-400" />;
  if (entry.status === "warn") return <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />;
  if (entry.status === "dry_run") return <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />;
  if (entry.kind === "sla_change") return <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-blue-600 dark:text-blue-400" />;
  return <Zap className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />;
}

function TraceEntryRow({ entry }: { entry: SimTraceEntry }) {
  const [expanded, setExpanded] = useState(false);
  const clauses = Array.isArray(entry.data?.clauses)
    ? (entry.data.clauses as { path: string; op: string; expected: unknown; actual: unknown; passed: boolean }[])
    : null;
  const actionParams =
    entry.kind === "action" && entry.data?.params && typeof entry.data.params === "object"
      ? (entry.data.params as Record<string, unknown>)
      : null;
  const hasDetails = Boolean((clauses && clauses.length > 0) || (actionParams && Object.keys(actionParams).length > 0));

  return (
    <div className="rounded-md border border-border/80 bg-card px-2.5 py-2 text-xs">
      <div className="flex items-start gap-2">
        <TraceIcon entry={entry} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium text-foreground">{entry.title}</span>
            <Badge variant={traceVariant(entry.status)} className="px-1.5 py-0 text-[10px] uppercase">
              {entry.status === "dry_run" ? "dry-run" : entry.kind.replace("_", " ")}
            </Badge>
          </div>
          {entry.detail && <p className="mt-0.5 whitespace-pre-wrap break-words text-muted-foreground">{entry.detail}</p>}
          {hasDetails && (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="mt-1 inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline"
            >
              {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
              {clauses ? `Inspect ${clauses.length} condition(s)` : "Inspect rendered payload"}
            </button>
          )}
          {expanded && clauses && (
            <div className="mt-1.5 overflow-x-auto rounded border border-border bg-muted/40 p-1.5">
              <table className="w-full text-[11px]">
                <thead>
                  <tr className="text-left text-muted-foreground">
                    <th className="pr-2 font-medium">Path</th>
                    <th className="pr-2 font-medium">Op</th>
                    <th className="pr-2 font-medium">Expected</th>
                    <th className="pr-2 font-medium">Actual</th>
                    <th className="font-medium">Result</th>
                  </tr>
                </thead>
                <tbody>
                  {clauses.map((c, idx) => (
                    <tr key={idx} className="border-t border-border/60">
                      <td className="py-1 pr-2 font-mono">{c.path}</td>
                      <td className="py-1 pr-2 font-mono">{c.op}</td>
                      <td className="py-1 pr-2 font-mono">{JSON.stringify(c.expected)}</td>
                      <td className="py-1 pr-2 font-mono">{JSON.stringify(c.actual)}</td>
                      <td className={`py-1 font-semibold ${c.passed ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400"}`}>
                        {c.passed ? "PASS" : "FAIL"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {expanded && actionParams && (
            <pre className="mt-1.5 overflow-x-auto rounded border border-border bg-muted/40 p-2 font-mono text-[11px] text-foreground">
              {JSON.stringify(actionParams, null, 2)}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}

function FieldInput({
  field,
  value,
  onChange,
}: {
  field: Field;
  value: unknown;
  onChange: (val: unknown) => void;
}) {
  const strVal = value === null || value === undefined ? "" : String(value);
  if (field.field_type === "checkbox") {
    return (
      <label className="flex items-center gap-2 text-xs">
        <input
          type="checkbox"
          checked={value === true}
          onChange={(e) => onChange(e.target.checked)}
          className="h-3.5 w-3.5 rounded border-border"
        />
        <span>{field.name}</span>
      </label>
    );
  }
  if (field.field_type === "select") {
    return (
      <div className="space-y-1">
        <label className="text-[11px] font-medium text-muted-foreground">{field.name}</label>
        <Select value={strVal || "__empty__"} onValueChange={(v) => onChange(v === "__empty__" ? null : v)}>
          <SelectTrigger className="h-8 text-xs">
            <SelectValue placeholder="Unset" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="__empty__">— Unset —</SelectItem>
            {field.options.map((opt) => (
              <SelectItem key={opt} value={opt}>
                {opt}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
    );
  }
  if (field.field_type === "textarea") {
    return (
      <div className="space-y-1">
        <label className="text-[11px] font-medium text-muted-foreground">{field.name}</label>
        <Textarea
          rows={2}
          className="text-xs"
          value={strVal}
          onChange={(e) => onChange(e.target.value)}
          placeholder={`Enter ${field.name}…`}
        />
      </div>
    );
  }
  const inputType = field.field_type === "number" ? "number" : field.field_type === "date" ? "date" : "text";
  return (
    <div className="space-y-1">
      <label className="text-[11px] font-medium text-muted-foreground">{field.name}</label>
      <Input
        type={inputType}
        className="h-8 text-xs"
        value={strVal}
        onChange={(e) => {
          const raw = e.target.value;
          if (field.field_type === "number") {
            onChange(raw === "" ? null : Number(raw));
          } else {
            onChange(raw);
          }
        }}
        placeholder={`Enter ${field.name}…`}
      />
    </div>
  );
}

export function WorkflowTracePanel({ traceLog }: { traceLog: TraceGroup[] }) {
  return (
    <div className="flex h-full flex-col divide-y divide-border overflow-hidden">
      <div className="flex items-center justify-between px-3 py-2.5">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          What the System Did
        </h3>
        <span className="text-[11px] text-muted-foreground">{traceLog.length} step(s)</span>
      </div>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
        {traceLog.map((group) => (
          <div key={group.id} className="space-y-1.5 rounded-md bg-muted/30 p-2">
            <div className="text-[11px] font-semibold text-muted-foreground">
              Step {group.id}: {group.label}
            </div>
            <div className="space-y-1">
              {group.entries.map((entry, idx) => (
                <TraceEntryRow key={idx} entry={entry} />
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function WorkflowSimulatorPanel({
  wf,
  conditionCatalog,
  state,
  triggerMatch,
  moves,
  armedTimers,
  busy,
  canStepBack,
  onStepBack,
  onRestart,
  onMove,
  onSetFields,
  onFireEvent,
  onFireIdleTimer,
  onExit,
}: {
  wf: WorkflowDetail;
  conditionCatalog: ConditionCatalogOut | null;
  state: SimTicketState;
  triggerMatch: SimTriggerMatch;
  moves: SimMoveOption[];
  armedTimers: SimArmedTimer[];
  busy: boolean;
  canStepBack: boolean;
  onStepBack: () => void;
  onRestart: (setup: Partial<SimTicketState>) => void;
  onMove: (targetStatusId: string, simulateBeforeAbort: boolean) => void;
  onSetFields: (updates: Record<string, unknown>) => void;
  onFireEvent: (eventName: string, eventData: Record<string, unknown>) => void;
  onFireIdleTimer: (timerId: string) => void;
  onExit: () => void;
}) {
  const { categories } = useCategories();
  const [setupOpen, setSetupOpen] = useState(false);
  const [fieldsOpen, setFieldsOpen] = useState(wf.fields.length > 0);
  const [eventsOpen, setEventsOpen] = useState(true);

  const [category, setCategory] = useState<string>(state.category ?? "__none__");
  const [branch, setBranch] = useState<string>(state.branch ?? "auto_route");
  const [priority, setPriority] = useState<"P1" | "P2" | "P3" | "P4">(state.priority);
  const [assignedTeam, setAssignedTeam] = useState<string>(state.assigned_team ?? "");
  const [assignee, setAssignee] = useState<string>(state.assignee ?? "");
  const [simulateBeforeAbort, setSimulateBeforeAbort] = useState(false);

  const [draftFields, setDraftFields] = useState<Record<string, unknown>>(state.fields);
  useEffect(() => {
    setDraftFields(state.fields);
  }, [state.fields]);

  const sortedEvents = useMemo(() => {
    const list = conditionCatalog?.events ?? [];
    const configured = new Set((wf.event_rules ?? []).filter((r) => r.is_active).map((r) => r.event));
    return [...list].sort((a, b) => Number(configured.has(b.code)) - Number(configured.has(a.code)));
  }, [conditionCatalog, wf.event_rules]);

  const [selectedEvent, setSelectedEvent] = useState<string>("");
  useEffect(() => {
    if (!selectedEvent && sortedEvents.length > 0) {
      setSelectedEvent(sortedEvents[0].code);
    }
  }, [sortedEvents, selectedEvent]);
  const [eventDataText, setEventDataText] = useState("{}");
  const [eventJsonError, setEventJsonError] = useState<string | null>(null);

  const slaMeta = SLA_META[state.sla_state] ?? SLA_META.not_started;
  const hasWaitingMove = moves.some((m) => m.waits);

  const handleApplyFields = () => {
    const changed: Record<string, unknown> = {};
    for (const f of wf.fields) {
      if (draftFields[f.name] !== state.fields[f.name]) {
        changed[f.name] = draftFields[f.name] ?? null;
      }
    }
    if (Object.keys(changed).length > 0) {
      onSetFields(changed);
    }
  };

  const handleFireEvent = () => {
    if (!selectedEvent) return;
    try {
      const parsed = eventDataText.trim() ? JSON.parse(eventDataText) : {};
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        setEventJsonError("Event data must be a JSON object.");
        return;
      }
      setEventJsonError(null);
      onFireEvent(selectedEvent, parsed as Record<string, unknown>);
    } catch {
      setEventJsonError("Invalid JSON in event payload.");
    }
  };

  return (
    <div className="flex h-full flex-col divide-y divide-border overflow-hidden">
      {/* Top Bar */}
      <div className="space-y-2 p-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <Badge variant="brand" className="font-mono text-[11px]">
              {state.public_id}
            </Badge>
            <Badge variant={slaMeta.variant}>{slaMeta.label}</Badge>
          </div>
          <div className="flex items-center gap-1">
            <Button size="sm" variant="ghost" disabled={!canStepBack || busy} onClick={onStepBack} title="Step back">
              <Undo2 className="h-3.5 w-3.5" />
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() =>
                onRestart({
                  category: category === "__none__" ? null : category,
                  branch,
                  priority,
                  assigned_team: assignedTeam.trim() || null,
                  assignee: assignee.trim() || null,
                })
              }
              title="Reset demo ticket"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </Button>
            <Button size="sm" variant="outline" onClick={onExit}>
              Exit
            </Button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div>
            <span className="text-muted-foreground">At: </span>
            <span className="font-semibold">{state.status_name ?? "—"}</span>
            <span className="ml-1.5 text-muted-foreground">({state.priority})</span>
          </div>
          {state.assignee && <span className="text-muted-foreground">Owner: {state.assignee}</span>}
        </div>

        <div
          className={`rounded-md border px-2.5 py-1.5 text-xs ${
            triggerMatch.matched_this_workflow
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200"
              : "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200"
          }`}
        >
          {triggerMatch.explanation}
        </div>
      </div>

      {/* Scrollable Controls */}
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        {/* Entry Setup */}
        <section className="rounded-md border border-border">
          <button
            type="button"
            onClick={() => setSetupOpen((v) => !v)}
            className="flex w-full items-center justify-between px-2.5 py-2 text-left text-xs font-semibold hover:bg-muted/50"
          >
            <span>Demo Ticket Entry Setup</span>
            {setupOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          </button>
          {setupOpen && (
            <div className="space-y-2 border-t border-border p-2.5 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-muted-foreground">Category</label>
                  <Select value={category} onValueChange={setCategory}>
                    <SelectTrigger className="h-8 text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="__none__">None</SelectItem>
                      {categories.map((c) => (
                        <SelectItem key={c.slug} value={c.slug}>
                          {c.name}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-muted-foreground">Handoff branch</label>
                  <Select value={branch} onValueChange={setBranch}>
                    <SelectTrigger className="h-8 text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {BRANCH_OPTIONS.map((b) => (
                        <SelectItem key={b.value} value={b.value}>
                          {b.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-muted-foreground">Priority</label>
                  <Select value={priority} onValueChange={(v) => setPriority(v as "P1" | "P2" | "P3" | "P4")}>
                    <SelectTrigger className="h-8 text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {(["P1", "P2", "P3", "P4"] as const).map((p) => (
                        <SelectItem key={p} value={p}>
                          {p}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-muted-foreground">Team slug</label>
                  <Input className="h-8 text-xs" value={assignedTeam} onChange={(e) => setAssignedTeam(e.target.value)} placeholder="e.g. network" />
                </div>
              </div>
              <div className="space-y-1">
                <label className="text-[11px] font-medium text-muted-foreground">Initial assignee</label>
                <Input className="h-8 text-xs" value={assignee} onChange={(e) => setAssignee(e.target.value)} placeholder="Unassigned" />
              </div>
              <Button
                size="sm"
                className="w-full"
                disabled={busy}
                onClick={() =>
                  onRestart({
                    category: category === "__none__" ? null : category,
                    branch,
                    priority,
                    assigned_team: assignedTeam.trim() || null,
                    assignee: assignee.trim() || null,
                  })
                }
              >
                <Play className="mr-1.5 h-3 w-3" /> Apply &amp; Restart
              </Button>
            </div>
          )}
        </section>

        {/* Outgoing Transitions */}
        <section className="space-y-1.5">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Next Moves ({moves.length})
            </h3>
            <span className="text-[11px] text-muted-foreground">Or click green edges on canvas</span>
          </div>
          {hasWaitingMove && (
            <label className="flex items-center gap-2 rounded border border-border bg-muted/30 px-2 py-1 text-[11px]">
              <input
                type="checkbox"
                checked={simulateBeforeAbort}
                onChange={(e) => setSimulateBeforeAbort(e.target.checked)}
              />
              <span>Simulate BEFORE-action aborting (4xx)</span>
            </label>
          )}
          {moves.length === 0 ? (
            <p className="rounded-md border border-dashed border-border p-2.5 text-xs text-muted-foreground">
              No outgoing transitions from this status.
            </p>
          ) : (
            <div className="space-y-1.5">
              {moves.map((m) => (
                <div
                  key={`${m.transition_id ?? "open"}-${m.status_id}`}
                  className={`rounded-md border p-2 text-xs ${
                    m.allowed ? "border-border bg-card" : "border-amber-500/40 bg-amber-500/5"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 font-medium">
                        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: m.status_color }} />
                        <span className="truncate">{m.transition_name || m.status_name}</span>
                        {m.is_usual && <Badge variant="info" className="px-1 py-0 text-[10px]">Usual</Badge>}
                      </div>
                      <div className="mt-0.5 flex items-center gap-1 text-[11px] text-muted-foreground">
                        <ArrowRight className="h-3 w-3" />
                        <span>{m.status_name}</span>
                        {m.pauses_sla && <span>· pauses SLA</span>}
                        {m.waits && <span>· waits on action</span>}
                      </div>
                    </div>
                    <Button
                      size="sm"
                      variant={m.allowed ? "default" : "outline"}
                      disabled={!m.allowed || busy}
                      onClick={() => onMove(m.status_id, simulateBeforeAbort)}
                      className="shrink-0"
                    >
                      {m.allowed ? "Move" : <Lock className="h-3.5 w-3.5" />}
                    </Button>
                  </div>
                  {m.rules.length > 0 && (
                    <ul className="mt-1.5 space-y-0.5 border-t border-border/60 pt-1 text-[11px]">
                      {m.rules.map((r, i) => (
                        <li
                          key={i}
                          className={r.passed ? "text-emerald-600 dark:text-emerald-400" : "text-amber-700 dark:text-amber-300"}
                        >
                          {r.passed ? "✓" : "✗"} {r.message}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Custom Fields */}
        {wf.fields.length > 0 && (
          <section className="rounded-md border border-border">
            <button
              type="button"
              onClick={() => setFieldsOpen((v) => !v)}
              className="flex w-full items-center justify-between px-2.5 py-2 text-left text-xs font-semibold hover:bg-muted/50"
            >
              <span>Custom Fields ({wf.fields.length})</span>
              {fieldsOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
            </button>
            {fieldsOpen && (
              <div className="space-y-2 border-t border-border p-2.5">
                {wf.fields.map((f) => (
                  <FieldInput
                    key={f.id}
                    field={f}
                    value={draftFields[f.name]}
                    onChange={(val) => setDraftFields((prev) => ({ ...prev, [f.name]: val }))}
                  />
                ))}
                <Button size="sm" variant="outline" className="w-full" disabled={busy} onClick={handleApplyFields}>
                  Update fields
                </Button>
              </div>
            )}
          </section>
        )}

        {/* Armed Idle Timers & Fire Event */}
        <section className="rounded-md border border-border">
          <button
            type="button"
            onClick={() => setEventsOpen((v) => !v)}
            className="flex w-full items-center justify-between px-2.5 py-2 text-left text-xs font-semibold hover:bg-muted/50"
          >
            <span>Simulate Events &amp; Idle Timers</span>
            {eventsOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          </button>
          {eventsOpen && (
            <div className="space-y-2.5 border-t border-border p-2.5 text-xs">
              {armedTimers.length > 0 && (
                <div className="space-y-1">
                  <p className="text-[11px] font-medium text-muted-foreground">Armed idle timers here</p>
                  <div className="flex flex-wrap gap-1.5">
                    {armedTimers.map((t) => (
                      <Button
                        key={t.id}
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={() => onFireIdleTimer(t.id)}
                      >
                        <Clock className="mr-1 h-3 w-3" />
                        Fire {t.business_minutes}m idle (#{t.next_occurrence})
                      </Button>
                    ))}
                  </div>
                </div>
              )}
              <div className="space-y-1.5">
                <label className="text-[11px] font-medium text-muted-foreground">Fire domain event</label>
                <Select value={selectedEvent} onValueChange={setSelectedEvent}>
                  <SelectTrigger className="h-8 text-xs">
                    <SelectValue placeholder="Choose event…" />
                  </SelectTrigger>
                  <SelectContent>
                    {sortedEvents.map((ev) => (
                      <SelectItem key={ev.code} value={ev.code}>
                        {ev.label_en} ({ev.code})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Textarea
                  rows={2}
                  className="font-mono text-[11px]"
                  value={eventDataText}
                  onChange={(e) => setEventDataText(e.target.value)}
                  placeholder='Optional JSON data, e.g. {"rating": 1}'
                />
                {eventJsonError && <p className="text-[11px] text-red-600">{eventJsonError}</p>}
                <Button size="sm" variant="outline" className="w-full" disabled={busy || !selectedEvent} onClick={handleFireEvent}>
                  <Zap className="mr-1 h-3 w-3" /> Fire event
                </Button>
              </div>
            </div>
          )}
        </section>

      </div>
    </div>
  );
}
