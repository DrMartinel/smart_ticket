"use client";

// The department tree as a diagram: the top department over a column per section, each a node with its
// open work by deadline and who is available; a click opens its workload.

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { Background, Controls, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { DEADLINES } from "@/components/ticket/TicketSummary";
import type { TeamLoadOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const COLUMN = 250;
const ROW = 84;
const GAP = 48;
const INDENT = 14;

type Tier = "top" | "section" | "unit";
type DepartmentNodeData = { team: TeamLoadOut; most: number; tier: Tier };
type DepartmentNode = Node<DepartmentNodeData, "department">;

const each = (n: number) => n.toFixed(1).replace(/\.0$/, "");

function DepartmentCard({ data: { team: t, most, tier } }: NodeProps<DepartmentNode>) {
  const stranded = t.open > 0 && t.available === 0;
  const idle = t.members === 0 && t.open === 0;
  const later = t.open - t.late - t.due_soon;
  return (
    <div
      className={cn(
        "w-[226px] cursor-pointer rounded-lg border bg-card px-3 py-2 text-left shadow-sm transition-colors hover:border-foreground/40",
        tier !== "unit" && "border-foreground/30 bg-muted",
        stranded && "border-danger ring-1 ring-danger/40",
        idle && "border-dashed opacity-70",
      )}
    >
      <Handle type="target" position={Position.Top} className="!size-1.5 !border-0 !bg-border !opacity-0" isConnectable={false} />
      <div className={cn("truncate font-semibold", tier === "unit" ? "text-[13px]" : "text-sm")}>{t.name}</div>
      <div aria-hidden className="mt-1.5 flex h-2.5 w-full rounded-sm bg-muted/60">
        {t.open > 0 && (
          <div className="flex h-full gap-px" style={{ width: t.per_person == null ? "100%" : `${Math.max(6, (100 * t.per_person) / most)}%` }}>
            {[t.late, t.due_soon, later].map((v, i) =>
              v > 0 ? <span key={DEADLINES[i].label} className="h-full first:rounded-l-sm last:rounded-r-sm" style={{ flex: `${v} 1 0`, background: DEADLINES[i].color }} /> : null,
            )}
          </div>
        )}
      </div>
      <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
        <span className="truncate">{t.open === 0 ? "No open tickets" : `${t.open} open${t.late ? `, ${t.late} late` : ""}`}</span>
        <span className={cn("shrink-0", stranded && "font-medium text-danger")}>
          {t.members === 0 ? "No support staff" : `${t.available}/${t.members} in`}
        </span>
      </div>
      {t.open > 0 && t.per_person != null && <div className="text-[11px] text-muted-foreground">{each(t.per_person)} each</div>}
      <Handle type="source" position={Position.Bottom} className="!size-1.5 !border-0 !bg-border !opacity-0" isConnectable={false} />
    </div>
  );
}

const nodeTypes = { department: DepartmentCard };

/** Puts the top department above one column per department under it, each column's own departments
 * listed beneath it in tree order. */
function layout(teams: TeamLoadOut[]): { nodes: DepartmentNode[]; edges: Edge[] } {
  const bySlug = new Map(teams.map((t) => [t.slug, t]));
  const children = new Map<string | null, TeamLoadOut[]>();
  for (const t of teams) {
    const above = t.parent && bySlug.has(t.parent) ? t.parent : null;
    children.set(above, [...(children.get(above) ?? []), t]);
  }
  for (const list of children.values()) list.sort((a, b) => a.name.localeCompare(b.name));
  const most = Math.max(1, ...teams.map((t) => t.per_person ?? 0));
  const roots = children.get(null) ?? [];
  const top = roots.length === 1 && (children.get(roots[0].slug) ?? []).length > 0 ? roots[0] : null;
  const columns = top ? (children.get(top.slug) ?? []) : roots;
  const first = top ? ROW + GAP : 0;
  const nodes: DepartmentNode[] = [];
  const edges: Edge[] = [];
  const node = (t: TeamLoadOut, x: number, y: number, tier: Tier) =>
    nodes.push({ id: t.slug, type: "department", position: { x, y }, data: { team: t, most, tier } });
  columns.forEach((head, i) => {
    const x = i * COLUMN;
    node(head, x, first, "section");
    let y = first + ROW + GAP / 2;
    const walk = (t: TeamLoadOut, depth: number) => {
      for (const c of children.get(t.slug) ?? []) {
        node(c, x + depth * INDENT, y, "unit");
        y += ROW;
        walk(c, depth + 1);
      }
    };
    walk(head, 0);
    if (top) edges.push({ id: `${top.slug}-${head.slug}`, source: top.slug, target: head.slug, type: "smoothstep", style: { stroke: "var(--border)", strokeWidth: 1.5 } });
  });
  if (top) node(top, ((columns.length - 1) * COLUMN) / 2, 0, "top");
  return { nodes, edges };
}

export function DepartmentMap({ teams }: { teams: TeamLoadOut[] }) {
  const router = useRouter();
  const [dark, setDark] = useState(false);
  useEffect(() => {
    const q = window.matchMedia("(prefers-color-scheme: dark)");
    setDark(q.matches);
    const on = (e: MediaQueryListEvent) => setDark(e.matches);
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);
  const { nodes, edges } = useMemo(() => layout(teams), [teams]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      onNodeClick={(_, node) => router.push(`/teams/${node.id}/workload`)}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      zoomOnDoubleClick={false}
      fitView
      fitViewOptions={{ padding: 0.15, maxZoom: 1 }}
      minZoom={0.2}
      colorMode={dark ? "dark" : "light"}
      proOptions={{ hideAttribution: true }}
      className="!bg-background"
    >
      <Background gap={24} size={1} color="var(--border)" />
      <Controls showInteractive={false} />
    </ReactFlow>
  );
}
