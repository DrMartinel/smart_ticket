"use client";

import Link from "next/link";
import { Columns3, XIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useRequireAuth } from "@/lib/auth";
import { api, ApiError } from "@/lib/api";
import { PriorityChip } from "@/components/SlaBadge";
import { useVisibleTeams } from "@/components/TeamPicker";
import { useCategories } from "@/lib/categories";
import { ownerText, statusText, teamText } from "@/lib/next-step";
import { QUEUE_LABEL } from "@/lib/explain";
import { dateTime, humanize, relativeTime } from "@/lib/format";
import { KIND_LABEL, type Status, type Workflow, type WorkflowDetail } from "@/lib/lifecycle";
import type { StaffTicketRow } from "@/lib/types/generated";
import { NativeSelect } from "@/components/ui/native-select";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Card } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { P, can } from "@/lib/permissions";

type Card = StaffTicketRow;

interface MoveOption {
  status: { id: string };
  transition_name: string | null;
  rule_count: number;
}

interface Drag {
  card: Card;
  from: string;
  allowed: Map<string, MoveOption> | null;
}

export default function BoardPage() {
  const user = useRequireAuth();
  const router = useRouter();
  const search = useSearchParams();
  const teams = useVisibleTeams(user);
  const { categories } = useCategories();
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [wf, setWf] = useState<WorkflowDetail | null>(null);
  const [cards, setCards] = useState<Card[] | null>(null);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [hideTriage, setHideTriage] = useState(true);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "danger" | "ok"; text: string; ticket?: string } | null>(null);
  const [unavailable, setUnavailable] = useState<string | null>(null);

  const workflowId = search.get("workflow") ?? workflows.find((w) => w.is_default)?.id ?? null;

  useEffect(() => {
    if (!user) return;
    api
      .get<Workflow[]>("/api/lifecycle/workflows")
      .then((all) => {
        setWorkflows(all);
        if (!all.some((w) => w.is_default)) setUnavailable("There is no default workflow yet. Create one in Settings → Workflows.");
      })
      .catch((err) =>
        setUnavailable(err instanceof ApiError && err.status === 403 ? "The board isn't available to your role." : "Couldn't load workflows."),
      );
  }, [user]);

  const latest = useRef(0);

  const load = useCallback(async () => {
    if (!workflowId) return;
    const request = ++latest.current;
    const params = new URLSearchParams({ workflow: workflowId });
    if (submitted) params.set("q", submitted);
    try {
      const [w, b] = await Promise.all([
        api.get<WorkflowDetail>(`/api/lifecycle/workflows/${workflowId}`),
        api.get<{ items: Card[]; counts: Record<string, number> }>(`/api/tickets/board?${params}`),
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
  }, [workflowId, submitted]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  const columns = useMemo(() => {
    if (!wf) return [];
    return [...wf.statuses].sort((a, b) => a.order - b.order).filter((s) => !hideTriage || !s.is_pipeline || counts[s.key]);
  }, [wf, hideTriage, counts]);

  if (!user) return null;

  const byKey = new Map<string, Card[]>();
  for (const c of cards ?? []) byKey.set(c.status.key, [...(byKey.get(c.status.key) ?? []), c]);

  const startDrag = (card: Card, status: Status) => {
    setNotice(null);
    setDrag({ card, from: status.id, allowed: null });
    api
      .get<MoveOption[]>(`/api/lifecycle/tickets/${card.public_id}/transitions`)
      .then((opts) => setDrag((d) => d && d.card.public_id === card.public_id ? { ...d, allowed: new Map(opts.map((o) => [o.status.id, o])) } : d))
      .catch(() => setDrag((d) => d && { ...d, allowed: new Map() }));
  };

  const drop = async (target: Status) => {
    const d = drag;
    setDrag(null);
    setOver(null);
    if (!d || target.id === d.from || !d.allowed?.has(target.id)) return;
    const previous = cards;
    setCards((cs) => cs && cs.map((c) => (c.public_id === d.card.public_id ? { ...c, status: { ...c.status, key: target.key, name: target.name, color: target.color } } : c)));
    try {
      const res = await api.post<{ waiting_transform: boolean }>(`/api/lifecycle/tickets/${d.card.public_id}/move`, {
        status_id: target.id,
        expected_version: d.card.version,
      });
      setNotice(
        res.waiting_transform
          ? { tone: "ok", text: `${d.card.public_id} is waiting on an action (an approval or a webhook) before it reaches ${target.name}.`, ticket: d.card.public_id }
          : null,
      );
      await load();
    } catch (err) {
      setCards(previous);
      setNotice({ tone: "danger", text: err instanceof ApiError ? err.message : "The move didn't go through.", ticket: d.card.public_id });
    }
  };

  return (
    <div className="flex min-h-[70dvh] flex-col lg:h-[calc(100dvh-3.5rem)]">
      <PageHeader
        className="mb-4"
        eyebrow="Workspace / Board"
        title="Board"
        description="Drag a ticket to another column to move it; columns it can't move to fade while you drag. On a phone, open the ticket and move it there."
        actions={
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
          <NativeSelect wrapperClassName="w-full sm:w-56"
            value={workflowId ?? ""}
            onChange={(e) => router.replace(`/board?workflow=${e.target.value}`)}
            aria-label="Workflow"
          >
            {workflows.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </NativeSelect>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setSubmitted(query.trim());
            }}
          >
            <Input type="search" className="w-full sm:w-56" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Filter by ID or subject" aria-label="Filter tickets" />
          </form>
          <label className="flex min-h-9 items-center gap-1.5 text-sm text-muted-foreground">
            <Checkbox checked={hideTriage} onCheckedChange={(checked) => setHideTriage(checked === true)} />
            Hide empty triage columns
          </label>
          {wf && can(user, P.workflowsManage) && (
            <Button asChild variant="outline">
              <Link href={`/admin/settings/workflows/${wf.id}`}>
                Edit workflow
              </Link>
            </Button>
          )}
        </div>
        }
      />

      {notice && (
        <Alert variant={notice.tone} className="mb-3 flex items-center justify-between gap-3">
          <span>{notice.text}</span>
          <span className="flex shrink-0 gap-3">
            {notice.ticket && (
              <Link href={`/tickets/${notice.ticket}`} className="underline">
                Open ticket
              </Link>
            )}
            <Button variant="ghost" size="icon-xs" onClick={() => setNotice(null)} aria-label="Dismiss">
              <XIcon />
            </Button>
          </span>
        </Alert>
      )}

      {unavailable ? (
        unavailable.startsWith("Couldn't") ? (
          <ErrorState title={unavailable} onRetry={() => window.location.reload()} />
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
                  <span className="eyebrow ml-auto truncate">{status.is_pipeline ? "Triage" : KIND_LABEL[status.kind]}</span>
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
                      className={`cursor-grab rounded-md border border-border bg-card p-2.5 text-sm transition-colors duration-150 hover:border-border-strong active:cursor-grabbing ${
                        drag?.card.public_id === c.public_id ? "opacity-50" : ""
                      }`}
                    >
                      <Link href={`/tickets/${c.public_id}`} className="line-clamp-2 font-medium hover:text-primary" draggable={false}>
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
                      <div className="mt-1.5 flex items-center justify-between gap-2 text-xs">
                        <span className="truncate text-muted-foreground">
                          {ownerText(c, user.username)}
                          {c.assigned_team && ` · ${teamText(c.assigned_team, teams)}`}</span>
                        <Sla due={c.sla_due_at} done={c.status.is_completed} />
                      </div>
                    </li>
                  ))}
                  {total > items.length && (
                    <li className="px-1 py-1 text-xs text-muted-foreground">
                      Showing the newest {items.length} of {total}.{" "}
                      <Link href={`/tickets?view=all`} className="underline">
                        See all tickets
                      </Link>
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

function Sla({ due, done }: { due: string | null; done: boolean }) {
  if (!due || done) return null;
  const overdue = new Date(due).getTime() < Date.now();
  return (
    <span className={`shrink-0 ${overdue ? "font-medium text-danger" : "text-muted-foreground"}`} title={dateTime(due)}>
      {overdue ? `Late by ${relativeTime(due).replace(" ago", "")}` : `Due ${relativeTime(due)}`}
    </span>
  );
}
