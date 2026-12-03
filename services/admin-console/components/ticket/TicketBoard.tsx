"use client";

// The tickets of a workflow as columns by status, dragged between columns to move them.

import Link from "next/link";
import { Columns3 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CurrentUser } from "@/lib/auth";
import { api, ApiError } from "@/lib/api";
import Deadline from "@/components/Deadline";
import { PriorityChip } from "@/components/SlaBadge";
import { moveRefusal } from "@/components/ticket/useMoveForm";
import { useCategories } from "@/lib/categories";
import { ownerText, statusText, teamText } from "@/lib/next-step";
import { QUEUE_LABEL } from "@/lib/explain";
import { humanize } from "@/lib/format";
import { KIND_LABEL, type Status, type TicketMove, type Workflow, type WorkflowDetail, needsForm } from "@/lib/lifecycle";
import type { StaffTicketBoard, StaffTicketRow } from "@/lib/types/generated";
import { NativeSelect } from "@/components/ui/native-select";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import { P, can } from "@/lib/permissions";

type Card = StaffTicketRow;

interface Drag {
  card: Card;
  from: string;
  allowed: Map<string, TicketMove> | null;
}

export default function TicketBoard({
  user,
  view,
  filters,
  query,
  teams,
  workflow,
  open,
  attempt,
  onWorkflow,
  onOpen,
  onMoved,
}: {
  user: CurrentUser;
  view: string;
  filters: string;
  query: string;
  teams: { slug: string; name: string }[];
  workflow: string | null;
  // The ticket open in the panel.
  open: string | null;
  // Changes when the board should be read again.
  attempt: number;
  onWorkflow: (id: string) => void;
  /** Opens a ticket, on the form of a move when one is named. */
  onOpen: (id: string, moveTo?: string) => void;
  onMoved: () => void;
}) {
  const toast = useToast();
  const { categories } = useCategories();
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [wf, setWf] = useState<WorkflowDetail | null>(null);
  const [cards, setCards] = useState<Card[] | null>(null);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [hideTriage, setHideTriage] = useState(true);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState<string | null>(null);

  const workflowId = workflow ?? workflows.find((w) => w.is_default)?.id ?? null;

  useEffect(() => {
    api
      .get<Workflow[]>("/api/lifecycle/workflows")
      .then((all) => {
        setWorkflows(all);
        if (!all.some((w) => w.is_default)) setUnavailable("There is no default workflow yet. Create one in Settings → Workflows.");
      })
      .catch((err) =>
        setUnavailable(err instanceof ApiError && err.status === 403 ? "The board isn't available to your role." : "Couldn't load workflows."),
      );
  }, []);

  const latest = useRef(0);

  const load = useCallback(async () => {
    if (!workflowId) return;
    const request = ++latest.current;
    const params = new URLSearchParams(filters);
    params.set("workflow", workflowId);
    params.set("view", view === "open" ? "all" : view);
    if (query) params.set("q", query);
    try {
      const [w, b] = await Promise.all([
        api.get<WorkflowDetail>(`/api/lifecycle/workflows/${workflowId}`),
        api.get<StaffTicketBoard>(`/api/tickets/board?${params}`),
      ]);
      if (request !== latest.current) return;
      setWf(w);
      setCards(b.items);
      setCounts(b.counts);
      setUnavailable(null);
    } catch (err) {
      if (request !== latest.current) return;
      setUnavailable(err instanceof ApiError && err.status === 403 ? "The board isn't available to your role." : "Couldn't load the board.");
    }
  }, [workflowId, view, filters, query]);

  useEffect(() => {
    void load();
  }, [load, attempt]);

  const columns = useMemo(() => {
    if (!wf) return [];
    return [...wf.statuses].sort((a, b) => a.order - b.order).filter((s) => !hideTriage || !s.is_pipeline || counts[s.key]);
  }, [wf, hideTriage, counts]);

  const byKey = new Map<string, Card[]>();
  for (const c of cards ?? []) byKey.set(c.status.key, [...(byKey.get(c.status.key) ?? []), c]);

  const startDrag = (card: Card, status: Status) => {
    setDrag({ card, from: status.id, allowed: null });
    api
      .get<TicketMove[]>(`/api/lifecycle/tickets/${card.public_id}/transitions`)
      .then((opts) => setDrag((d) => d && d.card.public_id === card.public_id ? { ...d, allowed: new Map(opts.map((o) => [o.status.id, o])) } : d))
      .catch(() => setDrag((d) => d && { ...d, allowed: new Map() }));
  };

  const drop = async (target: Status) => {
    const d = drag;
    setDrag(null);
    setOver(null);
    const move = d?.allowed?.get(target.id);
    if (!d || target.id === d.from || !move) return;
    const id = d.card.public_id;
    if (d.card.stage === "work" && !d.card.assignee) {
      toast.info("Take this ticket first, then move it.");
      return onOpen(id);
    }
    if (needsForm(move, can(user, P.ticketsComment))) return onOpen(id, target.id);
    const previous = cards;
    setCards((cs) => cs && cs.map((c) => (c.public_id === id ? { ...c, status: { ...c.status, key: target.key, name: target.name, color: target.color } } : c)));
    try {
      const res = await api.post<{ waiting_transform: boolean }>(`/api/lifecycle/tickets/${id}/move`, {
        status_id: target.id,
        expected_version: d.card.version,
      });
      toast.success(
        res.waiting_transform
          ? `${id} moves to ${statusText(target.name)} when its checks are done.`
          : `${id} moved to ${statusText(target.name)}.`,
      );
    } catch (err) {
      setCards(previous);
      toast.error(moveRefusal(err));
    }
    onMoved();
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <NativeSelect size="sm" wrapperClassName="w-auto" value={workflowId ?? ""} onChange={(e) => onWorkflow(e.target.value)} aria-label="Workflow">
          {workflows.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </NativeSelect>
        <label className="flex min-h-8 items-center gap-1.5 text-sm text-muted-foreground">
          <Checkbox checked={hideTriage} onCheckedChange={(checked) => setHideTriage(checked === true)} />
          Hide empty sorting columns
        </label>
        {wf && can(user, P.workflowsManage) && (
          <Button asChild variant="outline" size="sm" className="ml-auto">
            <Link href={`/admin/settings/workflows/${wf.id}`}>Edit workflow</Link>
          </Button>
        )}
      </div>

      {unavailable ? (
        unavailable.startsWith("Couldn't") ? (
          <ErrorState title={unavailable} onRetry={() => (workflows.length > 0 ? void load() : window.location.reload())} />
        ) : (
          <Card>
            <EmptyState icon={Columns3} title={unavailable} />
          </Card>
        )
      ) : !cards || !wf ? (
        <div className="flex gap-3 overflow-hidden" role="status" aria-label="Loading the board">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex w-[272px] shrink-0 flex-col gap-2 rounded-md border border-border bg-muted/60 p-3">
              <Skeleton className="h-4 w-24" />
              <Skeleton className="h-16" />
              <Skeleton className="h-16" />
            </div>
          ))}
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 gap-3 overflow-x-auto pb-2">
          {columns.map((status) => {
            const items = byKey.get(status.key) ?? [];
            const total = counts[status.key] ?? 0;
            const isSource = drag?.from === status.id;
            const option = drag?.allowed?.get(status.id);
            const allowed = !!option;
            const pending = drag && drag.allowed === null;
            const faded = drag && !isSource && !allowed && !pending;
            return (
              <section
                key={status.id}
                onDragOver={(e) => {
                  if (allowed) {
                    e.preventDefault();
                    setOver(status.id);
                  }
                }}
                onDragLeave={() => setOver((o) => (o === status.id ? null : o))}
                onDrop={(e) => {
                  e.preventDefault();
                  void drop(status);
                }}
                className={`flex w-[272px] shrink-0 flex-col rounded-md border transition-opacity duration-150 ${
                  over === status.id ? "border-foreground bg-muted" : "border-border bg-muted/60"
                } ${faded ? "opacity-40" : ""}`}
              >
                <div className="flex items-center gap-2 px-3 pb-2 pt-3">
                  <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: status.color || "var(--border-strong)" }} />
                  <h2 className="truncate text-sm font-semibold">{statusText(status.name)}</h2>
                  <span className="num text-xs text-muted-foreground">{total}</span>
                  <span className="eyebrow ml-auto truncate">{status.is_pipeline ? "Sorting" : KIND_LABEL[status.kind]}</span>
                </div>
                {drag && allowed && option && (
                  <p className="mx-3 mb-2 truncate text-[11px] text-muted-foreground">
                    {option.transition_name ?? "Allowed"}
                    {option.rule_count > 0 && ` · ${option.rule_count} check${option.rule_count === 1 ? "" : "s"}`}
                  </p>
                )}
                <ul className="flex min-h-16 flex-1 flex-col gap-2 overflow-y-auto px-2 pb-2">
                  {items.map((c) => (
                    <li
                      key={c.public_id}
                      draggable
                      onDragStart={(e) => {
                        e.dataTransfer.effectAllowed = "move";
                        e.dataTransfer.setData("text/plain", c.public_id);
                        startDrag(c, status);
                      }}
                      onDragEnd={() => {
                        setDrag(null);
                        setOver(null);
                      }}
                      className={`cursor-grab rounded-md border ${c.public_id === open ? "border-primary" : "border-border"} bg-card p-2.5 text-sm transition-colors duration-150 hover:border-border-strong active:cursor-grabbing ${
                        drag?.card.public_id === c.public_id ? "opacity-50" : ""
                      }`}
                    >
                      <Link
                        href={`/tickets/${c.public_id}`}
                        data-ticket={c.public_id}
                        aria-current={c.public_id === open ? "true" : undefined}
                        className="line-clamp-2 font-medium hover:text-primary"
                        draggable={false}
                        onClick={(e) => {
                          if (e.metaKey || e.ctrlKey || e.shiftKey) return;
                          e.preventDefault();
                          onOpen(c.public_id);
                        }}
                      >
                        {c.subject_masked}
                      </Link>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                        <span className="num">{c.public_id}</span>
                        {c.review && (
                          <Badge variant="info" title={QUEUE_LABEL[c.review.queue] ?? humanize(c.review.queue)}>
                            In review
                          </Badge>
                        )}
                        {c.priority && <PriorityChip priority={c.priority} />}
                        {c.category && <span>{categories.find((k) => k.slug === c.category)?.name ?? humanize(c.category)}</span>}
                      </div>
                      <div className="mt-1.5 flex flex-col gap-1 text-xs">
                        <span className="truncate text-muted-foreground">
                          {ownerText(c, user.username)}
                          {c.assigned_team && ` · ${teamText(c.assigned_team, teams)}`}</span>
                        <Deadline badge={c.sla} />
                      </div>
                    </li>
                  ))}
                  {total > items.length && (
                    <li className="px-1 py-1 text-xs text-muted-foreground">
                      Showing the newest {items.length} of {total}. Search or filter to find the rest.
                    </li>
                  )}
                </ul>
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
