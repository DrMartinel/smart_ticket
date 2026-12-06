"use client";

import { Page, PageHeader } from "@/components/ui/page-header";
import { ErrorState, LoadingState } from "@/components/ui/states";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { Play, Square } from "lucide-react";
import { useRequireAuth } from "@/lib/auth";
import { api, ApiError } from "@/lib/api";
import { humanize } from "@/lib/format";
import StatusChip from "@/components/StatusChip";
import { Tabs } from "@/components/Modal";
import WorkflowCanvas, { handoffEntryKeys, isStatusVisibleOnCanvas } from "@/components/workflow/WorkflowCanvas";
import WorkflowSimulatorPanel, { WorkflowTracePanel, type TraceGroup } from "@/components/workflow/WorkflowSimulatorPanel";
import FieldDialog from "@/components/workflow/FieldDialog";
import { DeleteDialog, ReorderDialog, StatusDialog, TransitionDialog, type TransitionDraft } from "@/components/workflow/Dialogs";
import { TriggerDialog } from "@/components/workflow/Triggers";
import {
  AutomationWorkspace,
  EventRuleDialog,
  IdleTimerDialog,
  formatMinutes,
  type EventRulePreset,
} from "@/components/workflow/EventRules";
import {
  KIND_LABEL,
  type Action,
  type Catalog,
  type Field,
  type SimArmedTimer,
  type SimMoveOption,
  type SimTicketState,
  type SimTriggerMatch,
  type SimulateRequest,
  type SimulateResponse,
  type Status,
  type Transition,
  type Workflow,
  type WorkflowCanvasSimulation,
  type WorkflowDetail,
} from "@/lib/lifecycle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { P, can } from "@/lib/permissions";
import type { ConditionCatalogOut, EventRuleOut, EventRuleRunOut, IdleTimerOut, WorkflowTriggerOut } from "@/lib/types/generated";

type Selection = { kind: "status" | "transition"; id: string } | null;
type SimSnapshot = {
  state: SimTicketState;
  triggerMatch: SimTriggerMatch;
  moves: SimMoveOption[];
  armedTimers: SimArmedTimer[];
  traceLog: TraceGroup[];
};
type Open =
  | { kind: "status"; status: Status | null }
  | { kind: "transition"; transition: Transition | null; draft?: TransitionDraft }
  | { kind: "eventRule"; existing: EventRuleOut | null; preset?: EventRulePreset }
  | { kind: "idleTimer"; statusKey?: string }
  | { kind: "reorder" }
  | { kind: "field"; field: Field | null }
  | { kind: "delete"; status?: Status; transition?: Transition }
  | { kind: "trigger"; trigger: WorkflowTriggerOut | null }
  | null;

export default function WorkflowEditorPage() {
  const user = useRequireAuth();
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const tabParam = search.get("tab");
  const selectParam = search.get("select");
  const [wf, setWf] = useState<WorkflowDetail | null>(null);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [conditionCatalog, setConditionCatalog] = useState<ConditionCatalogOut | null>(null);
  const [runs, setRuns] = useState<EventRuleRunOut[]>([]);
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"diagram" | "automation" | "fields">(
    tabParam === "automation" || tabParam === "fields" ? tabParam : "diagram",
  );
  const [showAllTriage, setShowAllTriage] = useState(false);
  const [selected, setSelected] = useState<Selection>(null);
  const [open, setOpen] = useState<Open>(null);
  const [testMode, setTestMode] = useState(false);
  const [simBusy, setSimBusy] = useState(false);
  const [simCurrent, setSimCurrent] = useState<SimSnapshot | null>(null);
  const [simHistory, setSimHistory] = useState<SimSnapshot[]>([]);

  useEffect(() => {
    if (tabParam === "diagram" || tabParam === "automation" || tabParam === "fields") {
      setTab(tabParam);
    }
  }, [tabParam]);

  useEffect(() => {
    if (!selectParam) {
      if (tabParam === "diagram") setSelected(null);
      return;
    }
    const [kind, targetId] = selectParam.split(":");
    if ((kind === "status" || kind === "transition") && targetId) {
      setSelected({ kind, id: targetId });
    }
  }, [selectParam, tabParam]);

  const load = useCallback(async () => {
    try {
      const [w, c, all, conds, ruleRuns] = await Promise.all([
        api.get<WorkflowDetail>(`/api/lifecycle/workflows/${id}`),
        api.get<Catalog>("/api/lifecycle/catalog"),
        api.get<Workflow[]>("/api/lifecycle/workflows"),
        api.get<ConditionCatalogOut>("/api/lifecycle/event-rules/conditions"),
        api.get<EventRuleRunOut[]>(`/api/lifecycle/workflows/${id}/event-rule-runs`),
      ]);
      setWf(w);
      setCatalog(c);
      setWorkflows(all);
      setConditionCatalog(conds);
      setRuns(ruleRuns);
    } catch {
      setError("Couldn't load this workflow.");
    }
  }, [id]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  const onEditTrigger = useCallback((trigger: WorkflowTriggerOut | null) => setOpen({ kind: "trigger", trigger }), []);

  const runSim = useCallback(
    async (body: SimulateRequest, label: string, resetHistory: boolean) => {
      setSimBusy(true);
      setError(null);
      try {
        const res = await api.post<SimulateResponse>(`/api/lifecycle/workflows/${id}/simulate`, body);
        setSimCurrent((prev) => {
          if (!resetHistory && prev) {
            setSimHistory((h) => [...h, prev]);
          } else if (resetHistory) {
            setSimHistory([]);
          }
          const nextStepId = resetHistory ? 1 : ((prev?.traceLog[0]?.id ?? 0) + 1);
          const nextGroup: TraceGroup = { id: nextStepId, label, entries: res.trace };
          return {
            state: res.state,
            triggerMatch: res.trigger_match,
            moves: res.moves,
            armedTimers: res.armed_timers,
            traceLog: resetHistory ? [nextGroup] : [nextGroup, ...(prev?.traceLog ?? [])],
          };
        });
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Simulation failed.");
      } finally {
        setSimBusy(false);
      }
    },
    [id],
  );

  const startTestMode = useCallback(
    (setup?: Partial<SimTicketState>) => {
      setTestMode(true);
      setTab("diagram");
      setSelected(null);
      void runSim(
        {
          command: "init",
          state: {
            branch: "auto_route",
            priority: "P3",
            ...(setup ?? {}),
          },
        },
        "Demo ticket initialized",
        true,
      );
    },
    [runSim],
  );

  const exitTestMode = useCallback(() => {
    setTestMode(false);
    setSimCurrent(null);
    setSimHistory([]);
  }, []);

  const simStepBack = useCallback(() => {
    setSimHistory((h) => {
      if (h.length === 0) return h;
      const last = h[h.length - 1];
      setSimCurrent(last);
      return h.slice(0, -1);
    });
  }, []);

  const simulationOverlay = useMemo<WorkflowCanvasSimulation | null>(() => {
    if (!testMode || !simCurrent) return null;
    return {
      currentStatusId: simCurrent.state.status_id,
      slaState: simCurrent.state.sla_state,
      visitedStatusIds: simCurrent.state.visited_status_ids,
      traversedTransitionIds: simCurrent.state.traversed_transition_ids,
      availableMoves: simCurrent.moves,
      matchedTriggerId: simCurrent.triggerMatch.matched_trigger_id,
      matchedThisWorkflow: simCurrent.triggerMatch.matched_this_workflow,
      onMoveToStatus: (targetStatusId: string) => {
        if (simBusy) return;
        const targetName = simCurrent.moves.find((m) => m.status_id === targetStatusId)?.status_name ?? "status";
        void runSim(
          { command: "move", state: simCurrent.state, target_status_id: targetStatusId },
          `Move to ${targetName}`,
          false,
        );
      },
    };
  }, [testMode, simCurrent, simBusy, runSim]);

  const context = useMemo(
    () => ({ fields: wf?.fields ?? [], statuses: wf?.statuses ?? [], workflows: workflows.filter((w) => w.id !== id) }),
    [wf, workflows, id],
  );

  if (!user) return null;
  if (!wf || !catalog)
    return (
      <Page width="record">
        <PageHeader eyebrow="Admin / Settings / Workflow" back={{ href: "/admin/settings/workflows", label: "Workflows" }} title={error ? "Workflow" : "Loading workflow…"} />
        {error ? <ErrorState title={error} onRetry={() => void load()} /> : <LoadingState rows={6} label="Loading workflow" />}
      </Page>
    );

  const canEdit = can(user, P.workflowsManage);
  const byId = Object.fromEntries(wf.statuses.map((s) => [s.id, s]));
  const close = () => setOpen(null);
  const saved = () => {
    setOpen(null);
    void load();
  };

  const patchWorkflow = async (body: object) => {
    setError(null);
    try {
      await api.patch(`/api/lifecycle/workflows/${id}`, body);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That didn't work.");
    }
  };

  const savePosition = (status: Status, at: { x: number; y: number }) => {
    const coordinates = `${Math.round(at.x)}|${Math.round(at.y)}`;
    if (coordinates === status.coordinates) return;
    setWf((w) => w && { ...w, statuses: w.statuses.map((s) => (s.id === status.id ? { ...s, coordinates } : s)) });
    api.post(`/api/lifecycle/statuses/${status.id}/position`, at).catch(() => setError("Couldn't save the new position."));
  };

  const selectedStatus = selected?.kind === "status" ? byId[selected.id] : undefined;
  const selectedTransition = selected?.kind === "transition" ? wf.transitions.find((t) => t.id === selected.id) : undefined;
  const entryKeys = handoffEntryKeys(wf.triggers, wf.is_default);
  const hiddenTriageCount = wf.statuses.filter(
    (s) => !isStatusVisibleOnCanvas(s, entryKeys, wf.event_rules ?? [], wf.idle_timers ?? [], selected),
  ).length;

  return (
    <div className="flex min-h-[80dvh] flex-col lg:h-[calc(100dvh-3.5rem)]">
      <PageHeader
        className="mb-0"
        eyebrow="Admin / Settings / Workflow"
        back={{ href: "/admin/settings/workflows", label: "Workflows" }}
        title={wf.name}
        meta={
          <>
            {wf.is_default && <Badge variant="info">Default for new tickets</Badge>}
            <span className="num text-xs">
              {wf.statuses.length} statuses · {wf.transitions.length} transitions · {wf.fields.length} fields
            </span>
          </>
        }
        actions={
        <div className="flex flex-wrap items-center gap-2 text-sm" data-tour="wf-header-actions">
          <Button
            variant={testMode ? "secondary" : "default"}
            onClick={() => (testMode ? exitTestMode() : startTestMode())}
          >
            {testMode ? (
              <>
                <Square className="mr-1.5 h-3.5 w-3.5" /> Exit test mode
              </>
            ) : (
              <>
                <Play className="mr-1.5 h-3.5 w-3.5" /> Test workflow
              </>
            )}
          </Button>
          {canEdit && !testMode && (
            <>
              <Select value={wf.transition_policy} onValueChange={(v) => void patchWorkflow({ transition_policy: v })}>
                <SelectTrigger className="w-full sm:w-60" aria-label="Which moves are allowed">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="strict">Only the drawn transitions</SelectItem>
                  <SelectItem value="open">Any status to any status</SelectItem>
                </SelectContent>
              </Select>
              {!wf.is_default && (
                <Button variant="outline" onClick={() => void patchWorkflow({ is_default: true })}>
                  Make default
                </Button>
              )}
            </>
          )}
        </div>
        }
      />

      {error && <ErrorState className="mt-3" title={error} />}

      <div className="mt-4 flex flex-wrap items-end justify-between gap-x-4">
        <div data-tour="wf-tabs">
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              { key: "diagram", label: "Diagram" },
              {
                key: "automation",
                label: "Automation",
                count: (wf.event_rules ?? []).length + (wf.idle_timers ?? []).length,
              },
              { key: "fields", label: "Fields", count: wf.fields.length },
            ]}
          />
        </div>
        {tab === "diagram" && (
          <div className="mb-3 flex flex-wrap gap-2" data-tour="wf-toolbar">
            {(hiddenTriageCount > 0 || showAllTriage) && (
              <Button variant="outline" onClick={() => setShowAllTriage((v) => !v)}>
                {showAllTriage ? "Hide unused triage" : `Show all triage (${hiddenTriageCount} hidden)`}
              </Button>
            )}
            {canEdit && !testMode && (
              <>
                <Button variant="outline" onClick={() => setOpen({ kind: "trigger", trigger: null })}>
                  Add entry rule
                </Button>
                <Button variant="outline" onClick={() => setOpen({ kind: "status", status: null })}>
                  Add status
                </Button>
                <Button variant="outline" onClick={() => setOpen({ kind: "transition", transition: null })}>
                  Add transition
                </Button>
                <Button variant="outline" onClick={() => setOpen({ kind: "reorder" })}>
                  Reorder
                </Button>
              </>
            )}
          </div>
        )}
        {canEdit && !testMode && tab === "fields" && (
          <Button className="mb-3" onClick={() => setOpen({ kind: "field", field: null })}>
            Add field
          </Button>
        )}
      </div>

      {tab === "diagram" ? (
        <div className={`grid min-h-0 flex-1 gap-4 ${testMode ? "lg:grid-cols-[340px_1fr_360px]" : "lg:grid-cols-[1fr_320px]"}`}>
          {testMode && (
            <Card asChild>
              <aside className="min-h-0 overflow-hidden" data-tour="wf-trace">
                {simCurrent ? (
                  <WorkflowTracePanel traceLog={simCurrent.traceLog} />
                ) : (
                  <div className="p-4 text-xs text-muted-foreground">Starting workflow simulator…</div>
                )}
              </aside>
            </Card>
          )}
          <Card className="relative min-h-[420px] overflow-hidden" data-tour="wf-canvas">
            <WorkflowCanvas
              statuses={wf.statuses}
              transitions={wf.transitions}
              triggers={wf.triggers}
              eventRules={wf.event_rules ?? []}
              idleTimers={wf.idle_timers ?? []}
              isDefault={wf.is_default}
              editable={canEdit}
              showAllTriage={showAllTriage}
              selected={selected}
              simulation={simulationOverlay}
              onSelect={setSelected}
              onMove={savePosition}
              onConnect={(c) => {
                if (byId[c.to]?.is_pipeline) {
                  setError(`${byId[c.to].name} is a triage status: only the pipeline moves tickets into it.`);
                  return;
                }
                setOpen({ kind: "transition", transition: null, draft: c });
              }}
              onEditStatus={(s) => canEdit && setOpen({ kind: "status", status: s })}
              onEditTransition={(t) => canEdit && setOpen({ kind: "transition", transition: t })}
              onEditTrigger={onEditTrigger}
            />
            {testMode ? (
              <p className="pointer-events-none absolute left-3 top-3 rounded-md border border-emerald-500/30 bg-card/95 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-300">
                Test mode — click a green status or transition to move the demo ticket, or use the simulator panel.
              </p>
            ) : (
              canEdit && (
                <p className="pointer-events-none absolute left-3 top-3 rounded-md bg-card/90 px-2 py-1 text-xs text-muted-foreground">
                  Drag from a status's edge to another status to connect them. Double-click to edit. Click an entry rule to change it.
                </p>
              )
            )}
          </Card>
          <Card asChild>
            <aside className={testMode ? "min-h-0 overflow-hidden" : "min-h-0 overflow-y-auto"} data-tour="wf-inspector">
              {testMode && simCurrent ? (
                <WorkflowSimulatorPanel
                  wf={wf}
                  conditionCatalog={conditionCatalog}
                  state={simCurrent.state}
                  triggerMatch={simCurrent.triggerMatch}
                  moves={simCurrent.moves}
                  armedTimers={simCurrent.armedTimers}
                  busy={simBusy}
                  canStepBack={simHistory.length > 0}
                  onStepBack={simStepBack}
                  onRestart={(setup) => startTestMode(setup)}
                  onMove={(targetStatusId, simulateBeforeAbort) => {
                    const targetName =
                      simCurrent.moves.find((m) => m.status_id === targetStatusId)?.status_name ?? "status";
                    void runSim(
                      {
                        command: "move",
                        state: simCurrent.state,
                        target_status_id: targetStatusId,
                        simulate_before_abort: simulateBeforeAbort,
                      },
                      `Move to ${targetName}`,
                      false,
                    );
                  }}
                  onSetFields={(updates) => {
                    void runSim(
                      { command: "set_fields", state: simCurrent.state, field_updates: updates },
                      `Update ${Object.keys(updates).join(", ")}`,
                      false,
                    );
                  }}
                  onFireEvent={(eventName, eventData) => {
                    void runSim(
                      {
                        command: "fire_event",
                        state: simCurrent.state,
                        event_name: eventName,
                        event_data: eventData,
                      },
                      `Event: ${eventName}`,
                      false,
                    );
                  }}
                  onFireIdleTimer={(timerId) => {
                    void runSim(
                      { command: "fire_idle_timer", state: simCurrent.state, timer_id: timerId },
                      "Idle timer fired",
                      false,
                    );
                  }}
                  onExit={exitTestMode}
                />
              ) : testMode ? (
                <div className="p-4 text-xs text-muted-foreground">Starting workflow simulator…</div>
              ) : selectedStatus ? (
                <StatusPanel
                  status={selectedStatus}
                  wf={wf}
                  catalog={catalog}
                  canEdit={canEdit}
                  onBack={() => setSelected(null)}
                  onEdit={() => setOpen({ kind: "status", status: selectedStatus })}
                  onDelete={() => setOpen({ kind: "delete", status: selectedStatus })}
                  onPickTransition={(t) => setSelected({ kind: "transition", id: t.id })}
                  onEditRule={(existing, preset) => setOpen({ kind: "eventRule", existing, preset })}
                  onAddTimer={(statusKey) => setOpen({ kind: "idleTimer", statusKey })}
                  onReload={() => void load()}
                />
              ) : selectedTransition ? (
                <TransitionPanel
                  transition={selectedTransition}
                  wf={wf}
                  catalog={catalog}
                  canEdit={canEdit}
                  onBack={() => setSelected(null)}
                  onEdit={() => setOpen({ kind: "transition", transition: selectedTransition })}
                  onDelete={() => setOpen({ kind: "delete", transition: selectedTransition })}
                  onEditRule={(existing, preset) =>
                    setOpen({ kind: "eventRule", existing, preset })
                  }
                />
              ) : (
                <StatusList
                  wf={wf}
                  runs={runs}
                  canEdit={canEdit}
                  showAllTriage={showAllTriage}
                  entryKeys={entryKeys}
                  hiddenTriageCount={hiddenTriageCount}
                  onToggleTriage={() => setShowAllTriage((v) => !v)}
                  onPick={(s) => setSelected({ kind: "status", id: s.id })}
                  onEditRule={(existing, preset) => setOpen({ kind: "eventRule", existing, preset })}
                  onOpenAutomation={() => setTab("automation")}
                />
              )}
            </aside>
          </Card>
        </div>
      ) : tab === "automation" ? (
        <div data-tour="wf-automation">
          <AutomationWorkspace
            statuses={wf.statuses}
            rules={wf.event_rules ?? []}
            timers={wf.idle_timers ?? []}
            runs={runs}
            canEdit={canEdit}
            onAddRule={(preset) => setOpen({ kind: "eventRule", existing: null, preset })}
            onEditRule={(existing) => setOpen({ kind: "eventRule", existing })}
            onAddTimer={(statusKey) => setOpen({ kind: "idleTimer", statusKey })}
            onReload={() => void load()}
          />
        </div>
      ) : (
        <div data-tour="wf-fields">
          <FieldsTable
            wf={wf}
            canEdit={canEdit}
            onEdit={(f) => setOpen({ kind: "field", field: f })}
            onDelete={async (f) => {
              if (!confirm(`Delete field "${f.name}"? Values on tickets are deleted too.`)) return;
              try {
                await api.delete(`/api/lifecycle/fields/${f.id}`);
                await load();
              } catch (err) {
                setError(err instanceof ApiError ? err.message : "That didn't work.");
              }
            }}
          />
        </div>
      )}

      <StatusDialog
        open={open?.kind === "status"}
        onClose={close}
        onSaved={saved}
        workflow={wf}
        status={open?.kind === "status" ? open.status : null}
        catalog={catalog}
        context={context}
      />
      <TransitionDialog
        open={open?.kind === "transition"}
        onClose={close}
        onSaved={saved}
        workflow={wf}
        transition={open?.kind === "transition" ? open.transition : null}
        draft={open?.kind === "transition" ? open.draft : undefined}
        catalog={catalog}
        context={context}
      />
      <TriggerDialog
        open={open?.kind === "trigger"}
        onClose={close}
        onSaved={saved}
        workflow={wf}
        trigger={open?.kind === "trigger" ? open.trigger : null}
      />
      {open?.kind === "eventRule" && conditionCatalog && (
        <EventRuleDialog
          workflowId={wf.id}
          existing={open.existing}
          preset={open.preset}
          conditionCatalog={conditionCatalog}
          lifecycleCatalog={catalog}
          statuses={wf.statuses}
          fields={wf.fields}
          workflows={workflows}
          onClose={close}
          onSaved={saved}
        />
      )}
      {open?.kind === "idleTimer" && (
        <IdleTimerDialog
          workflowId={wf.id}
          statuses={wf.statuses}
          defaultStatusKey={open.statusKey}
          onClose={close}
          onSaved={saved}
        />
      )}
      <ReorderDialog open={open?.kind === "reorder"} onClose={close} onSaved={saved} workflow={wf} />
      <FieldDialog
        open={open?.kind === "field"}
        onClose={close}
        onSaved={saved}
        workflow={wf}
        field={open?.kind === "field" ? open.field : null}
        catalog={catalog}
        context={context}
      />
      <DeleteDialog
        open={open?.kind === "delete"}
        onClose={close}
        onDeleted={() => {
          setSelected(null);
          saved();
        }}
        workflow={wf}
        status={open?.kind === "delete" ? open.status : null}
        transition={open?.kind === "delete" ? open.transition : null}
      />
    </div>
  );
}

function PanelHeader({ title, onBack }: { title: string; onBack: () => void }) {
  return (
    <div className="flex items-center justify-between border-b border-border px-4 py-3">
      <h2 className="eyebrow !text-foreground/80">{title}</h2>
      <Button variant="ghost" size="xs" onClick={onBack} className="text-muted-foreground">
        All statuses
      </Button>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="border-b border-border px-4 py-3 last:border-0">
      <h3 className="mb-2 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{title}</h3>
      {children}
    </section>
  );
}

function ActionList({ actions, catalog, empty }: { actions: Action[]; catalog: Catalog; empty: string }) {
  if (actions.length === 0) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <ol className="flex flex-col gap-1.5 text-sm">
      {actions.map((a, i) => (
        <li key={a.id ?? i} className={a.is_active ? "" : "text-muted-foreground line-through"}>
          <span className="mr-1.5 text-xs text-muted-foreground">{i + 1}.</span>
          {catalog.actions.find((s) => s.code === a.action)?.name ?? humanize(a.action)}
          {a.position !== "after" && <span className="ml-1.5 text-xs text-muted-foreground">({a.position === "both" ? "before & after" : a.position})</span>}
          {Object.values(a.params).some(Boolean) && (
            <span className="block truncate pl-5 font-mono text-xs text-muted-foreground">
              {Object.entries(a.params)
                .filter(([, v]) => v)
                .map(([k, v]) => `${k}=${v}`)
                .join(" · ")}
            </span>
          )}
        </li>
      ))}
    </ol>
  );
}

function StatusList({
  wf,
  runs,
  canEdit,
  showAllTriage,
  entryKeys,
  hiddenTriageCount,
  onToggleTriage,
  onPick,
  onEditRule,
  onOpenAutomation,
}: {
  wf: WorkflowDetail;
  runs: EventRuleRunOut[];
  canEdit: boolean;
  showAllTriage: boolean;
  entryKeys: Set<string>;
  hiddenTriageCount: number;
  onToggleTriage: () => void;
  onPick: (s: Status) => void;
  onEditRule: (existing: EventRuleOut | null, preset?: EventRulePreset) => void;
  onOpenAutomation: () => void;
}) {
  const rules = wf.event_rules ?? [];
  const timers = wf.idle_timers ?? [];
  const statuses = [...wf.statuses]
    .filter((s) => showAllTriage || isStatusVisibleOnCanvas(s, entryKeys, rules, timers, null))
    .sort((a, b) => a.order - b.order);
  const globalRules = rules.filter((r) => !r.status_id);
  const failedRuns = runs.filter((r) => r.outcome === "failed").length;
  return (
    <>
      <div className="border-b border-border px-4 py-3">
        <h2 className="eyebrow !text-foreground/80">Statuses</h2>
        <p className="text-xs text-muted-foreground">Select a status or transition to edit its moves, rules, and timers.</p>
      </div>
      <ul className="border-b border-border">
        {statuses.map((s) => {
          const out = wf.transitions.filter((t) => t.from_status_id === s.id || (t.is_bidirectional && t.to_status_id === s.id)).length;
          const sRules = rules.filter((r) => r.is_active && r.status_id === s.id).length;
          const sTimers = timers.filter((t) => t.is_active && t.status_key === s.key).length;
          return (
            <li key={s.id}>
              <button onClick={() => onPick(s)} className="flex w-full items-center gap-3 px-4 py-2 text-left hover:bg-muted">
                <span className="w-5 text-xs text-muted-foreground">{s.order}</span>
                <span className="min-w-0 flex-1">
                  <StatusChip name={s.name} color={s.color} />
                  <span className="block truncate text-xs text-muted-foreground">
                    {KIND_LABEL[s.kind]}
                    {s.is_pipeline && " · triage"}
                  </span>
                </span>
                <span className="flex shrink-0 items-center gap-1.5 text-xs text-muted-foreground">
                  {sTimers > 0 && <span title={`${sTimers} idle timer(s)`}>⏱{sTimers}</span>}
                  {sRules > 0 && <span title={`${sRules} event rule(s)`}>⚡{sRules}</span>}
                  <span title="Moves out">{out} →</span>
                </span>
              </button>
            </li>
          );
        })}
        {(hiddenTriageCount > 0 || showAllTriage) && (
          <li>
            <button
              type="button"
              onClick={onToggleTriage}
              className="w-full px-4 py-2 text-left text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
            >
              {showAllTriage
                ? "Hide unused triage statuses"
                : `+ Show ${hiddenTriageCount} unused triage ${hiddenTriageCount === 1 ? "status" : "statuses"}`}
            </button>
          </li>
        )}
      </ul>
      <Section title={`Workflow-wide rules (${globalRules.length})`}>
        {globalRules.length ? (
          <ul className="flex flex-col gap-1.5">
            {globalRules.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  disabled={!canEdit}
                  onClick={() => onEditRule(r)}
                  className={`w-full rounded-md border border-border px-2.5 py-1.5 text-left enabled:hover:bg-muted ${r.is_active ? "" : "opacity-50"}`}
                >
                  <span className="block truncate text-xs font-medium">{r.name}</span>
                  <span className="block truncate font-mono text-[11px] text-muted-foreground">⚡ {r.event}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">No workflow-wide rules (any status).</p>
        )}
        {canEdit && (
          <Button variant="outline" size="sm" className="mt-2 w-full" onClick={() => onEditRule(null, { status_id: null })}>
            + Add workflow-wide rule
          </Button>
        )}
      </Section>
      <div className="flex items-center justify-between px-4 py-3 text-xs">
        <span className="text-muted-foreground">
          {runs.length} recent {runs.length === 1 ? "run" : "runs"}
          {failedRuns > 0 && (
            <Badge variant="danger" className="ml-1.5">
              {failedRuns} failed
            </Badge>
          )}
        </span>
        <Button variant="link" size="inline" onClick={onOpenAutomation}>
          Open Automation →
        </Button>
      </div>
    </>
  );
}

function StatusPanel({
  status,
  wf,
  catalog,
  canEdit,
  onBack,
  onEdit,
  onDelete,
  onPickTransition,
  onEditRule,
  onAddTimer,
  onReload,
}: {
  status: Status;
  wf: WorkflowDetail;
  catalog: Catalog;
  canEdit: boolean;
  onBack: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onPickTransition: (t: Transition) => void;
  onEditRule: (existing: EventRuleOut | null, preset?: EventRulePreset) => void;
  onAddTimer: (statusKey: string) => void;
  onReload: () => void;
}) {
  const byId = Object.fromEntries(wf.statuses.map((s) => [s.id, s]));
  const outgoing = wf.transitions.filter((t) => t.from_status_id === status.id);
  const incoming = wf.transitions.filter((t) => t.to_status_id === status.id);
  const statusRules = (wf.event_rules ?? []).filter((r) => r.status_id === status.id);
  const statusTimers = (wf.idle_timers ?? []).filter((t) => t.status_key === status.key);
  const removeTimer = async (t: IdleTimerOut) => {
    const why = window.prompt("Reason to delete this idle timer:");
    if (!why?.trim()) return;
    await api.delete(`/api/lifecycle/idle-timers/${t.id}`, { reason: why.trim() });
    onReload();
  };
  const row = (t: Transition, other: Status | undefined, arrow: string) => (
    <li key={t.id}>
      <button onClick={() => onPickTransition(t)} className="flex w-full items-center gap-2 rounded-md px-1 py-1 text-left text-sm hover:bg-muted">
        <span className="text-muted-foreground">{t.is_bidirectional ? "↔" : arrow}</span>
        <StatusChip name={other?.name ?? "?"} color={other?.color} />
        <span className="ml-auto truncate text-xs text-muted-foreground">{t.name}</span>
      </button>
    </li>
  );
  return (
    <>
      <PanelHeader title="Status" onBack={onBack} />
      <Section title="Status">
        <StatusChip name={status.name} color={status.color} />
        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
          <dt className="text-muted-foreground">Counts as</dt>
          <dd>{KIND_LABEL[status.kind]}</dd>
          <dt className="text-muted-foreground">Key</dt>
          <dd className="font-mono text-xs leading-5">{status.key}</dd>
          <dt className="text-muted-foreground">Order</dt>
          <dd>{status.order}</dd>
        </dl>
        {status.is_pipeline && <p className="mt-2 text-xs text-muted-foreground">Triage status: only the triage pipeline moves tickets into it.</p>}
      </Section>
      {!status.is_pipeline && (
        <Section title="On enter">
          <ActionList actions={status.actions} catalog={catalog} empty="Nothing runs." />
        </Section>
      )}
      {status.key !== "new" && (
        <>
          <Section title={`Event rules (${statusRules.length})`}>
            {statusRules.length ? (
              <ul className="flex flex-col gap-1.5">
                {statusRules.map((r) => (
                  <li key={r.id}>
                    <button
                      type="button"
                      disabled={!canEdit}
                      onClick={() => onEditRule(r)}
                      className={`w-full rounded-md border border-border px-2.5 py-1.5 text-left enabled:hover:bg-muted ${r.is_active ? "" : "opacity-50"}`}
                    >
                      <span className="block truncate text-xs font-medium">{r.name}</span>
                      <span className="block truncate font-mono text-[11px] text-muted-foreground">
                        ⚡ {r.event} · {r.actions.map((a) => a.action).join(", ")}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-muted-foreground">No rules pinned to this status.</p>
            )}
            {canEdit && (
              <Button
                variant="outline"
                size="sm"
                className="mt-2 w-full"
                onClick={() => onEditRule(null, { status_id: status.id })}
              >
                + Add event rule
              </Button>
            )}
          </Section>
          <Section title={`Idle timers (${statusTimers.length})`}>
            {statusTimers.length ? (
              <ul className="flex flex-col gap-1.5 text-xs">
                {statusTimers.map((t) => (
                  <li
                    key={t.id}
                    className={`flex items-center justify-between gap-2 rounded-md border border-border px-2.5 py-1.5 ${t.is_active ? "" : "opacity-50"}`}
                  >
                    <span className="min-w-0 truncate">
                      ⏱ {formatMinutes(t.business_minutes)}
                      <span className="ml-1.5 text-muted-foreground">· {t.repeat ? "repeat" : "once"}</span>
                    </span>
                    {canEdit && (
                      <Button variant="link" size="inline" className="text-danger" onClick={() => void removeTimer(t)}>
                        ×
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-muted-foreground">No idle timers.</p>
            )}
            {canEdit && (
              <Button variant="outline" size="sm" className="mt-2 w-full" onClick={() => onAddTimer(status.key)}>
                + Add idle timer
              </Button>
            )}
          </Section>
        </>
      )}
      <Section title={`Moves out (${outgoing.length})`}>
        {outgoing.length ? <ul>{outgoing.map((t) => row(t, byId[t.to_status_id], "→"))}</ul> : <p className="text-sm text-muted-foreground">None.</p>}
      </Section>
      <Section title={`Moves in (${incoming.length})`}>
        {incoming.length ? <ul>{incoming.map((t) => row(t, byId[t.from_status_id], "←"))}</ul> : <p className="text-sm text-muted-foreground">None.</p>}
      </Section>
      {canEdit && (
        <div className="flex gap-2 px-4 py-3">
          <Button variant="outline" className="flex-1" onClick={onEdit}>
            Edit
          </Button>
          {!status.is_pipeline && (
            <Button variant="outline" className="flex-1 text-danger" onClick={onDelete}>
              Delete
            </Button>
          )}
        </div>
      )}
    </>
  );
}

function TransitionPanel({
  transition,
  wf,
  catalog,
  canEdit,
  onBack,
  onEdit,
  onDelete,
  onEditRule,
}: {
  transition: Transition;
  wf: WorkflowDetail;
  catalog: Catalog;
  canEdit: boolean;
  onBack: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onEditRule: (existing: EventRuleOut | null, preset?: EventRulePreset) => void;
}) {
  const byId = Object.fromEntries(wf.statuses.map((s) => [s.id, s]));
  const fieldName = Object.fromEntries(wf.fields.map((f) => [f.id, f.name]));
  const from = byId[transition.from_status_id];
  const to = byId[transition.to_status_id];
  const matchingRules = (wf.event_rules ?? []).filter((r) => {
    const targets = r.actions
      .filter((a) => a.action === "move_status")
      .map((a) => String(a.params?.status ?? ""));
    const forward = (!r.status_id || r.status_id === transition.from_status_id) && to && targets.includes(to.key);
    const reverse =
      transition.is_bidirectional &&
      (!r.status_id || r.status_id === transition.to_status_id) &&
      from &&
      targets.includes(from.key);
    return Boolean(forward || reverse);
  });
  return (
    <>
      <PanelHeader title="Transition" onBack={onBack} />
      <Section title={transition.name}>
        <span className="inline-flex flex-wrap items-center gap-2">
          <StatusChip name={from?.name ?? "?"} color={from?.color} />
          <span className="text-muted-foreground">{transition.is_bidirectional ? "↔" : "→"}</span>
          <StatusChip name={to?.name ?? "?"} color={to?.color} />
        </span>
        {transition.is_bidirectional && <p className="mt-1.5 text-xs text-muted-foreground">Tickets can move both ways.</p>}
      </Section>
      <Section title={`Event rules (${matchingRules.length})`}>
        {matchingRules.length ? (
          <ul className="flex flex-col gap-1.5 text-sm">
            {matchingRules.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  disabled={!canEdit}
                  onClick={() => onEditRule(r)}
                  className={`w-full rounded-md border border-border px-2.5 py-1.5 text-left enabled:hover:bg-muted ${r.is_active ? "" : "opacity-50"}`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-xs">{r.name}</span>
                    <span className="text-[11px] text-muted-foreground">#{r.order}</span>
                  </div>
                  <span className="font-mono text-xs text-muted-foreground">⚡ {r.event}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">Manual only.</p>
        )}
        {canEdit && from?.key !== "new" && to && (
          <Button
            variant="outline"
            size="sm"
            className="mt-2 w-full"
            onClick={() =>
              onEditRule(null, {
                name: `${from?.name ?? ""} → ${to.name}`,
                status_id: transition.from_status_id,
                actions: [
                  {
                    action: "move_status",
                    params: { status: to.key },
                    position: "after",
                    is_active: true,
                  },
                ],
              })
            }
          >
            + Add event rule
          </Button>
        )}
      </Section>
      <Section title={`Checks (${transition.rules.length})`}>
        {transition.rules.length ? (
          <ul className="flex flex-col gap-1 text-sm">
            {transition.rules.map((r, i) => (
              <li key={r.id ?? i} className={r.is_active ? "" : "text-muted-foreground line-through"}>
                <span className="font-medium">{fieldName[r.field_id] ?? "?"}</span> {catalog.rules.find((s) => s.code === r.rule)?.name.toLowerCase() ?? r.rule}
                {Object.values(r.params).some(Boolean) && <span className="font-mono text-xs text-muted-foreground"> {Object.values(r.params).join(", ")}</span>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No checks.</p>
        )}
      </Section>
      <Section title={`Actions (${transition.actions.length})`}>
        <ActionList actions={transition.actions} catalog={catalog} empty="Nothing runs." />
      </Section>
      {canEdit && (
        <div className="flex gap-2 px-4 py-3">
          <Button variant="outline" className="flex-1" onClick={onEdit}>
            Edit
          </Button>
          <Button variant="outline" className="flex-1 text-danger" onClick={onDelete}>
            Delete
          </Button>
        </div>
      )}
    </>
  );
}

function FieldsTable({
  wf,
  canEdit,
  onEdit,
  onDelete,
}: {
  wf: WorkflowDetail;
  canEdit: boolean;
  onEdit: (f: Field) => void;
  onDelete: (f: Field) => void;
}) {
  if (wf.fields.length === 0) {
    return (
      <Card className="px-6 py-12 text-center text-sm text-muted-foreground">
        No fields yet. Fields hold extra information on tickets in this workflow; transitions can require them.
      </Card>
    );
  }
  return (
    <Card className="overflow-hidden">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Field</TableHead>
            <TableHead>Type</TableHead>
            <TableHead>Checks</TableHead>
            <TableHead>When it changes</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {[...wf.fields]
            .sort((a, b) => a.order - b.order)
            .map((f) => (
              <TableRow key={f.id}>
                <TableCell className="py-3 font-medium">{f.name}</TableCell>
                <TableCell className="py-3 text-muted-foreground">
                  {humanize(f.field_type)}
                  {f.options.length > 0 && <span className="block text-xs">{f.options.join(", ")}</span>}
                </TableCell>
                <TableCell className="py-3 text-muted-foreground">{f.rules.length || "—"}</TableCell>
                <TableCell className="py-3 text-muted-foreground">
                  {f.events.length ? f.events.map((e) => `${humanize(e.event)} (${e.actions.length})`).join(", ") : "—"}
                </TableCell>
                <TableCell className="py-3 text-right">
                  {canEdit && (
                    <span className="flex justify-end gap-3 text-xs">
                      <Button variant="link" size="inline"  onClick={() => onEdit(f)}>
                        Edit
                      </Button>
                      <Button variant="link" size="inline" className="text-danger" onClick={() => onDelete(f)}>
                        Delete
                      </Button>
                    </span>
                  )}
                </TableCell>
              </TableRow>
            ))}
        </TableBody>
      </Table>
    </Card>
  );
}
