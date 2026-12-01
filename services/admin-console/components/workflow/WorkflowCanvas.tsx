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
import { KIND_LABEL, POINTS, POINT_PLACEMENT, parseCoordinates, type Point, type Status, type Transition } from "@/lib/lifecycle";
import type { EventRuleOut, IdleTimerOut, WorkflowTriggerOut } from "@/lib/types/generated";

type StatusNodeData = {
  status: Status;
  used: Set<Point>;
  editable: boolean;
  selected: boolean;
  ruleCount: number;
  timerCount: number;
};
type StatusNode = Node<StatusNodeData, "status">;
type TriggerNodeData = {
  triggers: WorkflowTriggerOut[];
  isDefault: boolean;
  editable: boolean;
  onEdit: (trigger: WorkflowTriggerOut | null) => void;
};
type TriggerNode = Node<TriggerNodeData, "trigger">;
type CanvasNode = StatusNode | TriggerNode;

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
  const { status, used, editable, selected, ruleCount, timerCount } = data;
  const color = status.color || "#6b665c";
  return (
    <div
      className="group relative w-[184px] rounded-lg border bg-card text-left shadow-sm"
      style={{ borderColor: selected ? "var(--foreground)" : `${color}66`, boxShadow: selected ? `0 0 0 1px var(--foreground)` : undefined }}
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
          {status.is_pipeline && (
            <span title="Triage status: only the pipeline moves tickets in" className="text-[10px] uppercase tracking-wide text-muted-foreground">
              Triage
            </span>
          )}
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
      </div>
    </div>
  );
}

function TriggerNodeView({ data }: NodeProps<TriggerNode>) {
  const { triggers, isDefault, editable, onEdit } = data;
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
      <ul className="flex flex-col gap-1 p-2">
        {triggers.map((t) => (
          <li key={t.id}>
            <button
              type="button"
              disabled={!editable}
              className={`nodrag w-full rounded-md border border-border px-2 py-1.5 text-left text-xs enabled:hover:bg-muted ${t.is_active ? "" : "opacity-50"}`}
              onClick={(e) => {
                e.stopPropagation();
                onEdit(t);
              }}
              title={t.is_active ? (editable ? "Edit entry rule" : undefined) : "Off: matches no ticket"}
            >
              <TriggerKeys trigger={t} />
            </button>
          </li>
        ))}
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
  onSelect: (sel: { kind: "status" | "transition"; id: string } | null) => void;
  onMove: (status: Status, at: { x: number; y: number }) => void;
  onConnect: (c: { from: string; to: string; pointStart: Point; pointEnd: Point }) => void;
  onEditStatus: (status: Status) => void;
  onEditTransition: (transition: Transition) => void;
  onEditTrigger: (trigger: WorkflowTriggerOut | null) => void;
}) {
  const [dark, setDark] = useState(false);
  useEffect(() => {
    const q = window.matchMedia("(prefers-color-scheme: dark)");
    setDark(q.matches);
    const on = (e: MediaQueryListEvent) => setDark(e.matches);
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);

  const entryKeys = useMemo(() => handoffEntryKeys(triggers, isDefault), [triggers, isDefault]);

  const visibleStatuses = useMemo(() => {
    if (showAllTriage) return statuses;
    const selectedTransition =
      selected?.kind === "transition" ? transitions.find((t) => t.id === selected.id) : undefined;
    return statuses.filter(
      (s) =>
        isStatusVisibleOnCanvas(s, entryKeys, eventRules, idleTimers, selected) ||
        selectedTransition?.from_status_id === s.id ||
        selectedTransition?.to_status_id === s.id,
    );
  }, [statuses, transitions, showAllTriage, entryKeys, eventRules, idleTimers, selected]);

  const visibleIds = useMemo(() => new Set(visibleStatuses.map((s) => s.id)), [visibleStatuses]);

  const visibleTransitions = useMemo(
    () => transitions.filter((t) => visibleIds.has(t.from_status_id) && visibleIds.has(t.to_status_id)),
    [transitions, visibleIds],
  );

  const builtNodes = useMemo<CanvasNode[]>(() => {
    const ordered = [...visibleStatuses].sort((a, b) => a.order - b.order);
    const placed = ordered.map((s) => parseCoordinates(s.coordinates)).filter((p) => p !== null);
    const top = placed.length ? Math.max(...placed.map((p) => p.y)) + ROW : 0;
    const left = placed.length ? Math.min(...placed.map((p) => p.x)) : 0;
    let unplaced = 0;
    const positions = new Map(ordered.map((s) => [s.id, parseCoordinates(s.coordinates) ?? autoPlace(unplaced++, left, top)]));
    const handoffY = ordered.filter((s) => entryKeys.has(s.key)).map((s) => positions.get(s.id)!.y);
    const trigger: TriggerNode = {
      id: TRIGGER_NODE,
      type: "trigger",
      position: { x: left - COLUMN - 96, y: handoffY.length ? Math.min(...handoffY) : 0 },
      draggable: false,
      selectable: false,
      data: { triggers, isDefault, editable, onEdit: onEditTrigger },
    };
    return [trigger, ...ordered.map((status): StatusNode => {
      const used = new Set<Point>();
      for (const t of visibleTransitions) {
        if (t.from_status_id === status.id) used.add(t.point_start);
        if (t.to_status_id === status.id) used.add(t.point_end);
      }
      const ruleCount = eventRules.filter((r) => r.is_active && r.status_id === status.id).length;
      const timerCount = idleTimers.filter((t) => t.is_active && t.status_key === status.key).length;
      return {
        id: status.id,
        type: "status",
        position: positions.get(status.id)!,
        draggable: editable,
        data: {
          status,
          used,
          editable,
          selected: selected?.kind === "status" && selected.id === status.id,
          ruleCount,
          timerCount,
        },
      };
    })];
  }, [visibleStatuses, visibleTransitions, triggers, entryKeys, eventRules, idleTimers, isDefault, editable, selected, onEditTrigger]);

  const builtEdges = useMemo<Edge[]>(() => {
    const byId = Object.fromEntries(visibleStatuses.map((s) => [s.id, s]));
    const colorOf = Object.fromEntries(visibleStatuses.map((s) => [s.id, s.color || "#6b665c"]));
    const activeRules = eventRules.filter((r) => r.is_active);
    const entries: Edge[] = visibleStatuses
      .filter((s) => entryKeys.has(s.key))
      .map((s) => ({
        id: `${TRIGGER_NODE}-${s.id}`,
        source: TRIGGER_NODE,
        sourceHandle: "out",
        target: s.id,
        targetHandle: "8",
        type: "smoothstep",
        selectable: false,
        focusable: false,
        style: { stroke: TRIGGER_COLOR, strokeWidth: 1.5, strokeDasharray: "6 4" },
        markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: TRIGGER_COLOR },
      }));
    return [...entries, ...visibleTransitions.map((t): Edge => {
      const isSelected = selected?.kind === "transition" && selected.id === t.id;
      const stroke = isSelected ? "var(--foreground)" : colorOf[t.from_status_id];
      const marker = { type: MarkerType.ArrowClosed, width: 14, height: 14, color: isSelected ? (dark ? "#ece9e2" : "#1f1d1a") : colorOf[t.from_status_id] };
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
      return {
        id: t.id,
        source: t.from_status_id,
        target: t.to_status_id,
        sourceHandle: t.point_start,
        targetHandle: t.point_end,
        type: "smoothstep",
        label: `${baseLabel}${autoSuffix}`,
        labelStyle: { fontSize: 11, fill: "var(--foreground)", fontWeight: isSelected ? 600 : 400 },
        labelBgStyle: { fill: "var(--card)" },
        labelBgPadding: [4, 2] as [number, number],
        labelBgBorderRadius: 3,
        style: { stroke, strokeWidth: isSelected ? 2.5 : 1.75 },
        markerEnd: marker,
        markerStart: t.is_bidirectional ? marker : undefined,
      };
    })];
  }, [visibleStatuses, visibleTransitions, entryKeys, eventRules, selected, dark]);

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
        onSelect({ kind: "status", id: node.id });
        if (isSecondClick(node.id) && byId[node.id]) onEditStatus(byId[node.id]);
      }}
      onEdgeClick={(_, edge) => {
        if (edge.source === TRIGGER_NODE) return;
        onSelect({ kind: "transition", id: edge.id });
        if (isSecondClick(edge.id) && transitionById[edge.id]) onEditTransition(transitionById[edge.id]);
      }}
      onPaneClick={() => onSelect(null)}
      onConnect={handleConnect}
      connectionMode={ConnectionMode.Loose}
      nodesConnectable={editable}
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
