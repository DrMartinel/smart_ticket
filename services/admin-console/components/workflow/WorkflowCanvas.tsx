"use client";

// The workflow diagram: its triggers as the node tickets enter by, statuses as draggable nodes, and
// transitions as edges between their connection points.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  ConnectionMode,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { DEFAULT_TAKES, TriggerKeys } from "@/components/workflow/Triggers";
import { KIND_LABEL, POINTS, POINT_PLACEMENT, parseCoordinates, type Point, type SimSlaState, type Status, type Transition, type WorkflowCanvasSimulation } from "@/lib/lifecycle";
import { useTheme } from "@/lib/theme";
import type { EventRuleOut, IdleTimerOut, WorkflowTriggerOut } from "@/lib/types/generated";

type StatusSimInfo = {
  isCurrent: boolean;
  slaState?: SimSlaState;
  isVisited: boolean;
  reachability: "allowed" | "blocked" | null;
};

type StatusNodeData = {
  status: Status;
  used: Set<Point>;
  editable: boolean;
  selected: boolean;
  ruleCount: number;
  timerCount: number;
  sim?: StatusSimInfo;
};
type StatusNode = Node<StatusNodeData, "status">;
type TriggerNodeData = {
  triggers: WorkflowTriggerOut[];
  isDefault: boolean;
  editable: boolean;
  onEdit: (trigger: WorkflowTriggerOut | null) => void;
  sim?: { matchedTriggerId: string | null; matchedThisWorkflow: boolean };
};
type TriggerNode = Node<TriggerNodeData, "trigger">;
type CanvasNode = StatusNode | TriggerNode;

const SLA_BADGE: Record<SimSlaState, { label: string; cls: string }> = {
  running: { label: "SLA running", cls: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" },
  paused: { label: "SLA paused", cls: "bg-amber-500/15 text-amber-700 dark:text-amber-300" },
  stopped: { label: "SLA stopped", cls: "bg-muted text-muted-foreground" },
  not_started: { label: "SLA idle", cls: "bg-muted text-muted-foreground" },
};

const TRIGGER_NODE = "triggers";
const DEFAULT_HANDOFF_KEYS = ["auto_routed", "pending_review", "escalated"] as const;
const ALL_HANDOFF_KEYS = ["auto_routed", "pending_review", "escalated", "blocked"] as const;
const BRANCH_TO_STATUS: Record<string, string> = {
  auto_route: "auto_routed",
  hitl: "pending_review",
  escalate: "escalated",
  block: "blocked",
};
const TRIGGER_COLOR = "#8a6d3b";

/** The handoff status keys that tickets can actually enter this workflow at via its entry rules. */
export function handoffEntryKeys(triggers: WorkflowTriggerOut[], isDefault: boolean): Set<string> {
  const keys = new Set<string>();
  const addFrom = (list: WorkflowTriggerOut[]) => {
    for (const t of list) {
      if (!t.branch) {
        for (const k of ALL_HANDOFF_KEYS) keys.add(k);
      } else if (BRANCH_TO_STATUS[t.branch]) {
        keys.add(BRANCH_TO_STATUS[t.branch]);
      }
    }
  };
  addFrom(triggers.filter((t) => t.is_active));
  if (isDefault) {
    for (const k of DEFAULT_HANDOFF_KEYS) keys.add(k);
  }
  if (keys.size === 0) addFrom(triggers);
  if (keys.size === 0) {
    for (const k of DEFAULT_HANDOFF_KEYS) keys.add(k);
  }
  return keys;
}

/** Whether a status should appear on the diagram when unused triage statuses are hidden. */
export function isStatusVisibleOnCanvas(
  status: Status,
  entryKeys: Set<string>,
  eventRules: EventRuleOut[],
  idleTimers: IdleTimerOut[],
  selected: { kind: "status" | "transition"; id: string } | null,
): boolean {
  if (!status.is_pipeline) return true;
  if (entryKeys.has(status.key) || status.key === "reopened") return true;
  if (selected?.kind === "status" && selected.id === status.id) return true;
  if (eventRules.some((r) => r.status_id === status.id)) return true;
  if (idleTimers.some((t) => t.status_key === status.key)) return true;
  return false;
}

const SIDE: Record<string, Position> = { top: Position.Top, right: Position.Right, bottom: Position.Bottom, left: Position.Left };
const GRID = 16;
const COLUMN = 240;
const ROW = 144;
const DOUBLE_CLICK_MS = 400;

function StatusNodeView({ data }: NodeProps<StatusNode>) {
  const { status, used, editable, selected, ruleCount, timerCount, sim } = data;
  const color = status.color || "#6b665c";
  const sla = sim?.isCurrent && sim.slaState ? SLA_BADGE[sim.slaState] : null;
  const borderColor = sim?.isCurrent
    ? "#10b981"
    : sim?.reachability === "allowed"
      ? "#10b98199"
      : sim?.reachability === "blocked"
        ? "#d97706aa"
        : selected
          ? "var(--foreground)"
          : `${color}66`;
  const boxShadow = sim?.isCurrent
    ? "0 0 0 3px rgba(16, 185, 129, 0.28)"
    : sim?.reachability === "allowed"
      ? "0 0 0 1px rgba(16, 185, 129, 0.45)"
      : selected
        ? "0 0 0 1px var(--foreground)"
        : undefined;
  const dimmed = Boolean(sim && !sim.isCurrent && !sim.isVisited && !sim.reachability);

  return (
    <div
      className={`group relative w-[184px] rounded-lg border bg-card text-left shadow-sm transition-opacity ${
        sim?.reachability === "allowed" ? "cursor-pointer hover:ring-2 hover:ring-emerald-500/50" : ""
      } ${sim?.reachability === "blocked" ? "border-dashed" : ""} ${dimmed ? "opacity-55" : ""}`}
      style={{ borderColor, boxShadow }}
    >
      {POINTS.map((p) => {
        const { side, at } = POINT_PLACEMENT[p];
        const horizontal = side === "top" || side === "bottom";
        const visible = used.has(p);
        return (
          <Handle
            key={p}
            id={p}
            type="source"
            position={SIDE[side]}
            isConnectable={editable}
            style={{
              [horizontal ? "left" : "top"]: `${at}%`,
              background: visible ? color : "var(--card)",
              borderColor: color,
            }}
            className={`!h-2.5 !w-2.5 !border ${visible ? "" : "opacity-0 group-hover:opacity-100"}`}
          />
        );
      })}
      <div className="h-1 rounded-t-[5px]" style={{ background: color }} />
      <div className="px-3 pb-2.5 pt-2">
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[13px] font-semibold">{status.name}</span>
          <div className="flex shrink-0 items-center gap-1">
            {sim?.isCurrent && (
              <span className="rounded bg-emerald-600 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide text-white">
                Here
              </span>
            )}
            {!sim?.isCurrent && sim?.isVisited && (
              <span title="Visited in this simulation" className="text-[11px] font-semibold text-blue-600 dark:text-blue-400">
                ✓
              </span>
            )}
            {sim?.reachability === "blocked" && (
              <span title="Blocked by transition rules" className="text-[11px]">
                🔒
              </span>
            )}
            {!sim && status.is_pipeline && (
              <span title="Triage status: only the pipeline moves tickets in" className="text-[10px] uppercase tracking-wide text-muted-foreground">
                Triage
              </span>
            )}
          </div>
        </div>
        <div className="mt-0.5 flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
          <span className="truncate">{KIND_LABEL[status.kind]}</span>
          <span className="flex shrink-0 items-center gap-1.5">
            {timerCount > 0 && <span title={`${timerCount} active idle timer(s)`}>⏱ {timerCount}</span>}
            {status.actions.length + ruleCount > 0 && (
              <span title={`${status.actions.length} enter action(s), ${ruleCount} event rule(s)`}>
                ⚡ {status.actions.length + ruleCount}
              </span>
            )}
          </span>
        </div>
        {sla && (
          <div className="mt-1.5 flex items-center">
            <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${sla.cls}`}>{sla.label}</span>
          </div>
        )}
      </div>
    </div>
  );
}

function TriggerNodeView({ data }: NodeProps<TriggerNode>) {
  const { triggers, isDefault, editable, onEdit, sim } = data;
  return (
    <div className="w-[240px] rounded-lg border-2 border-dashed bg-card text-left shadow-sm" style={{ borderColor: `${TRIGGER_COLOR}99` }}>
      <Handle id="out" type="source" position={Position.Right} isConnectable={false} style={{ background: TRIGGER_COLOR, borderColor: TRIGGER_COLOR }} />
      <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2">
        <span className="text-[13px] font-semibold">Tickets enter here</span>
        {editable && (
          <button
            type="button"
            className="nodrag rounded px-1.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
            onClick={(e) => {
              e.stopPropagation();
              onEdit(null);
            }}
            aria-label="Add entry rule"
          >
            + Add
          </button>
        )}
      </div>
      {sim && !sim.matchedThisWorkflow && (
        <div className="border-b border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-700 dark:text-amber-300">
          Another workflow wins this demo ticket
        </div>
      )}
      <ul className="flex flex-col gap-1 p-2">
        {triggers.map((t) => {
          const isMatched = sim?.matchedTriggerId === t.id;
          return (
            <li key={t.id}>
              <button
                type="button"
                disabled={!editable}
                className={`nodrag w-full rounded-md border px-2 py-1.5 text-left text-xs enabled:hover:bg-muted ${
                  isMatched
                    ? "border-emerald-500 bg-emerald-500/10 ring-1 ring-emerald-500/40"
                    : "border-border"
                } ${t.is_active ? "" : "opacity-50"}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onEdit(t);
                }}
                title={t.is_active ? (editable ? "Edit entry rule" : undefined) : "Off: matches no ticket"}
              >
                <div className="flex items-center justify-between gap-1">
                  <TriggerKeys trigger={t} />
                  {isMatched && (
                    <span className="shrink-0 rounded bg-emerald-600 px-1 py-0.5 text-[9px] font-semibold uppercase text-white">
                      Matched
                    </span>
                  )}
                </div>
              </button>
            </li>
          );
        })}
        {triggers.length === 0 && (
          <li className="px-1 py-1 text-xs text-muted-foreground">
            {isDefault ? `${DEFAULT_TAKES}.` : "No entry rules: no ticket enters at handoff."}
          </li>
        )}
        {triggers.length > 0 && isDefault && (
          <li className="px-1 pt-1 text-xs text-muted-foreground">And {DEFAULT_TAKES.toLowerCase()}.</li>
        )}
      </ul>
    </div>
  );
}

const nodeTypes = { status: StatusNodeView, trigger: TriggerNodeView };

export default function WorkflowCanvas({
  statuses,
  transitions,
  triggers,
  eventRules = [],
  idleTimers = [],
  isDefault,
  editable,
  showAllTriage = false,
  selected,
  simulation = null,
  onSelect,
  onMove,
  onConnect,
  onEditStatus,
  onEditTransition,
  onEditTrigger,
}: {
  statuses: Status[];
  transitions: Transition[];
  triggers: WorkflowTriggerOut[];
  eventRules?: EventRuleOut[];
  idleTimers?: IdleTimerOut[];
  isDefault: boolean;
  editable: boolean;
  showAllTriage?: boolean;
  selected: { kind: "status" | "transition"; id: string } | null;
  simulation?: WorkflowCanvasSimulation | null;
  onSelect: (sel: { kind: "status" | "transition"; id: string } | null) => void;
  onMove: (status: Status, at: { x: number; y: number }) => void;
  onConnect: (c: { from: string; to: string; pointStart: Point; pointEnd: Point }) => void;
  onEditStatus: (status: Status) => void;
  onEditTransition: (transition: Transition) => void;
  onEditTrigger: (trigger: WorkflowTriggerOut | null) => void;
}) {
  const { theme } = useTheme();
  const dark = theme === "dark";
  const effectiveEditable = editable && !simulation;

  const entryKeys = useMemo(() => handoffEntryKeys(triggers, isDefault), [triggers, isDefault]);

  const visibleStatuses = useMemo(() => {
    if (showAllTriage) return statuses;
    const selectedTransition =
      selected?.kind === "transition" ? transitions.find((t) => t.id === selected.id) : undefined;
    const visitedSet = new Set(simulation?.visitedStatusIds ?? []);
    return statuses.filter(
      (s) =>
        isStatusVisibleOnCanvas(s, entryKeys, eventRules, idleTimers, selected) ||
        selectedTransition?.from_status_id === s.id ||
        selectedTransition?.to_status_id === s.id ||
        simulation?.currentStatusId === s.id ||
        visitedSet.has(s.id),
    );
  }, [statuses, transitions, showAllTriage, entryKeys, eventRules, idleTimers, selected, simulation]);

  const visibleIds = useMemo(() => new Set(visibleStatuses.map((s) => s.id)), [visibleStatuses]);

  const visibleTransitions = useMemo(
    () => transitions.filter((t) => visibleIds.has(t.from_status_id) && visibleIds.has(t.to_status_id)),
    [transitions, visibleIds],
  );

  const moveByStatusId = useMemo(
    () => new Map((simulation?.availableMoves ?? []).map((m) => [m.status_id, m])),
    [simulation],
  );
  const moveByTransitionId = useMemo(() => {
    const map = new Map<string, (typeof simulation extends null | undefined ? never : NonNullable<typeof simulation>["availableMoves"][number])>();
    for (const m of simulation?.availableMoves ?? []) {
      if (m.transition_id) map.set(m.transition_id, m);
    }
    return map;
  }, [simulation]);

  const builtNodes = useMemo<CanvasNode[]>(() => {
    const ordered = [...visibleStatuses].sort((a, b) => a.order - b.order);
    const placed = ordered.map((s) => parseCoordinates(s.coordinates)).filter((p) => p !== null);
    const top = placed.length ? Math.max(...placed.map((p) => p.y)) + ROW : 0;
    const left = placed.length ? Math.min(...placed.map((p) => p.x)) : 0;
    let unplaced = 0;
    const positions = new Map(ordered.map((s) => [s.id, parseCoordinates(s.coordinates) ?? autoPlace(unplaced++, left, top)]));
    const handoffY = ordered.filter((s) => entryKeys.has(s.key)).map((s) => positions.get(s.id)!.y);
    const visitedSet = new Set(simulation?.visitedStatusIds ?? []);
    const trigger: TriggerNode = {
      id: TRIGGER_NODE,
      type: "trigger",
      position: { x: left - COLUMN - 96, y: handoffY.length ? Math.min(...handoffY) : 0 },
      draggable: false,
      selectable: false,
      data: {
        triggers,
        isDefault,
        editable: effectiveEditable,
        onEdit: onEditTrigger,
        sim: simulation
          ? {
              matchedTriggerId: simulation.matchedTriggerId,
              matchedThisWorkflow: simulation.matchedThisWorkflow,
            }
          : undefined,
      },
    };
    return [trigger, ...ordered.map((status): StatusNode => {
      const used = new Set<Point>();
      for (const t of visibleTransitions) {
        if (t.from_status_id === status.id) used.add(t.point_start);
        if (t.to_status_id === status.id) used.add(t.point_end);
      }
      const ruleCount = eventRules.filter((r) => r.is_active && r.status_id === status.id).length;
      const timerCount = idleTimers.filter((t) => t.is_active && t.status_key === status.key).length;
      const move = moveByStatusId.get(status.id);
      const sim: StatusSimInfo | undefined = simulation
        ? {
            isCurrent: simulation.currentStatusId === status.id,
            slaState: simulation.currentStatusId === status.id ? simulation.slaState : undefined,
            isVisited: visitedSet.has(status.id),
            reachability: move ? (move.allowed ? "allowed" : "blocked") : null,
          }
        : undefined;
      return {
        id: status.id,
        type: "status",
        position: positions.get(status.id)!,
        draggable: effectiveEditable,
        data: {
          status,
          used,
          editable: effectiveEditable,
          selected: !simulation && selected?.kind === "status" && selected.id === status.id,
          ruleCount,
          timerCount,
          sim,
        },
      };
    })];
  }, [
    visibleStatuses,
    visibleTransitions,
    triggers,
    entryKeys,
    eventRules,
    idleTimers,
    isDefault,
    effectiveEditable,
    selected,
    simulation,
    moveByStatusId,
    onEditTrigger,
  ]);

  const builtEdges = useMemo<Edge[]>(() => {
    const byId = Object.fromEntries(visibleStatuses.map((s) => [s.id, s]));
    const colorOf = Object.fromEntries(visibleStatuses.map((s) => [s.id, s.color || "#6b665c"]));
    const activeRules = eventRules.filter((r) => r.is_active);
    const entryStatusId = simulation?.visitedStatusIds[0];
    const traversedSet = new Set(simulation?.traversedTransitionIds ?? []);
    const entries: Edge[] = visibleStatuses
      .filter((s) => entryKeys.has(s.key))
      .map((s) => {
        const isSimEntry = Boolean(simulation && entryStatusId === s.id);
        const dimEntry = Boolean(simulation && !isSimEntry);
        return {
          id: `${TRIGGER_NODE}-${s.id}`,
          source: TRIGGER_NODE,
          sourceHandle: "out",
          target: s.id,
          targetHandle: "8",
          type: "smoothstep",
          selectable: false,
          focusable: false,
          animated: isSimEntry && simulation?.currentStatusId === s.id,
          style: {
            stroke: isSimEntry ? "#10b981" : TRIGGER_COLOR,
            strokeWidth: isSimEntry ? 2.5 : 1.5,
            strokeDasharray: isSimEntry ? undefined : "6 4",
            opacity: dimEntry ? 0.25 : 1,
          },
          markerEnd: {
            type: MarkerType.ArrowClosed,
            width: 14,
            height: 14,
            color: isSimEntry ? "#10b981" : TRIGGER_COLOR,
          },
        };
      });
    return [...entries, ...visibleTransitions.map((t): Edge => {
      const isSelected = !simulation && selected?.kind === "transition" && selected.id === t.id;
      const simMove = simulation ? moveByTransitionId.get(t.id) : undefined;
      const isTraversed = Boolean(simulation && traversedSet.has(t.id));
      let stroke = isSelected ? "var(--foreground)" : colorOf[t.from_status_id];
      let markerColor = isSelected ? (dark ? "#ece9e2" : "#1f1d1a") : colorOf[t.from_status_id];
      let strokeWidth = isSelected ? 2.5 : 1.75;
      let strokeDasharray: string | undefined;
      let animated = false;
      let opacity = 1;
      if (simulation) {
        if (simMove?.allowed) {
          stroke = "#10b981";
          markerColor = "#10b981";
          strokeWidth = 2.75;
          animated = true;
        } else if (simMove && !simMove.allowed) {
          stroke = "#d97706";
          markerColor = "#d97706";
          strokeWidth = 2;
          strokeDasharray = "5 5";
        } else if (isTraversed) {
          stroke = "#3b82f6";
          markerColor = "#3b82f6";
          strokeWidth = 2.5;
        } else {
          opacity = 0.28;
        }
      }
      const marker = { type: MarkerType.ArrowClosed, width: 14, height: 14, color: markerColor };
      const extras = t.rules.length + t.actions.length;
      const fromKey = byId[t.from_status_id]?.key;
      const toKey = byId[t.to_status_id]?.key;
      const matchingEvents = activeRules
        .filter((r) => {
          const targets = r.actions
            .filter((a) => a.is_active && a.action === "move_status")
            .map((a) => String(a.params?.status ?? ""));
          const forward = (!r.status_id || r.status_id === t.from_status_id) && toKey && targets.includes(toKey);
          const reverse =
            t.is_bidirectional &&
            (!r.status_id || r.status_id === t.to_status_id) &&
            fromKey &&
            targets.includes(fromKey);
          return Boolean(forward || reverse);
        })
        .map((r) => r.event);
      const uniqueEvents = Array.from(new Set(matchingEvents));
      const baseLabel = extras ? `${t.name} · ${extras}` : t.name;
      const autoSuffix = uniqueEvents.length ? ` ⚡ ${uniqueEvents.join(", ")}` : "";
      const simPrefix = simMove ? (simMove.allowed ? "▶ " : "🔒 ") : "";
      return {
        id: t.id,
        source: t.from_status_id,
        target: t.to_status_id,
        sourceHandle: t.point_start,
        targetHandle: t.point_end,
        type: "smoothstep",
        animated,
        label: `${simPrefix}${baseLabel}${autoSuffix}`,
        labelStyle: { fontSize: 11, fill: "var(--foreground)", fontWeight: isSelected || simMove ? 600 : 400, opacity },
        labelBgStyle: { fill: "var(--card)", opacity },
        labelBgPadding: [4, 2] as [number, number],
        labelBgBorderRadius: 3,
        style: { stroke, strokeWidth, strokeDasharray, opacity },
        markerEnd: marker,
        markerStart: t.is_bidirectional ? marker : undefined,
      };
    })];
  }, [visibleStatuses, visibleTransitions, entryKeys, eventRules, selected, simulation, moveByTransitionId, dark]);

  const [nodes, setNodes, onNodesChange] = useNodesState<CanvasNode>(builtNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(builtEdges);
  useEffect(
    () =>
      setNodes((current) => {
        const previous = new Map(current.map((n) => [n.id, n]));
        return builtNodes.map((n) => {
          const before = previous.get(n.id);
          return before ? ({ ...before, position: n.position, draggable: n.draggable, data: n.data } as CanvasNode) : n;
        });
      }),
    [builtNodes, setNodes],
  );
  useEffect(() => setEdges(builtEdges), [builtEdges, setEdges]);

  const byId = useMemo(() => Object.fromEntries(statuses.map((s) => [s.id, s])), [statuses]);
  const transitionById = useMemo(() => Object.fromEntries(transitions.map((t) => [t.id, t])), [transitions]);

  const lastClick = useRef<{ id: string; at: number } | null>(null);
  const isSecondClick = (id: string) => {
    const now = Date.now();
    const second = lastClick.current?.id === id && now - lastClick.current.at < DOUBLE_CLICK_MS;
    lastClick.current = second ? null : { id, at: now };
    return second;
  };

  const handleConnect = useCallback(
    (c: Connection) => {
      if (!c.source || !c.target || c.source === c.target) return;
      onConnect({ from: c.source, to: c.target, pointStart: (c.sourceHandle ?? "3") as Point, pointEnd: (c.targetHandle ?? "7") as Point });
    },
    [onConnect],
  );

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      onNodesChange={onNodesChange}
      onEdgesChange={onEdgesChange}
      onNodeDragStop={(_, node) => byId[node.id] && onMove(byId[node.id], node.position)}
      onNodeClick={(_, node) => {
        if (node.type === "trigger") return;
        if (simulation) {
          const move = moveByStatusId.get(node.id);
          if (move?.allowed) simulation.onMoveToStatus(node.id);
          return;
        }
        onSelect({ kind: "status", id: node.id });
        if (isSecondClick(node.id) && byId[node.id]) onEditStatus(byId[node.id]);
      }}
      onEdgeClick={(_, edge) => {
        if (edge.source === TRIGGER_NODE) return;
        if (simulation) {
          const move = moveByTransitionId.get(edge.id);
          if (move?.allowed) simulation.onMoveToStatus(move.status_id);
          return;
        }
        onSelect({ kind: "transition", id: edge.id });
        if (isSecondClick(edge.id) && transitionById[edge.id]) onEditTransition(transitionById[edge.id]);
      }}
      onPaneClick={() => onSelect(null)}
      onConnect={handleConnect}
      connectionMode={ConnectionMode.Loose}
      nodesConnectable={effectiveEditable}
      edgesFocusable
      deleteKeyCode={null}
      zoomOnDoubleClick={false}
      snapToGrid
      snapGrid={[GRID, GRID]}
      fitView
      fitViewOptions={{ padding: 0.2, maxZoom: 1.1 }}
      minZoom={0.3}
      colorMode={dark ? "dark" : "light"}
      proOptions={{ hideAttribution: true }}
      className="!bg-background"
    >
      <Background gap={GRID} size={1} color="var(--border)" />
      <Controls showInteractive={false} />
      <MiniMap pannable zoomable nodeColor={(n) => (n.type === "trigger" ? TRIGGER_COLOR : (n.data as StatusNodeData).status.color || "#6b665c")} className="!bg-card" />
    </ReactFlow>
  );
}

function autoPlace(i: number, left: number, top: number) {
  const perRow = 4;
  return { x: left + (i % perRow) * COLUMN, y: top + Math.floor(i / perRow) * ROW };
}
