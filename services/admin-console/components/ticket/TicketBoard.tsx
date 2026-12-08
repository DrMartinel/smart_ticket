"use client";

// The tickets as five columns over every workflow, dragged between columns to move them.

import Link from "next/link";
import { UserRoundX } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { CurrentUser } from "@/lib/auth";
import { api, ApiError } from "@/lib/api";
import Deadline from "@/components/Deadline";
import { PriorityChip } from "@/components/SlaBadge";
import { type OpenTicket, useQuickMove } from "@/components/ticket/useQuickMove";
import { useCategories } from "@/lib/categories";
import { ownerText, statusText, teamText } from "@/lib/next-step";
import { useRegisterPageContext } from "@/lib/page-context";
import { QUEUE_LABEL } from "@/lib/explain";
import { humanize } from "@/lib/format";
import { useI18n, type MessageKey } from "@/lib/i18n";
import type { TicketMove } from "@/lib/lifecycle";
import type { BoardCard, BoardColumn, StaffTicketBoard } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import { P, can } from "@/lib/permissions";

const COLUMNS: { key: BoardColumn; labelKey: MessageKey; color: string; emptyKey: MessageKey }[] = [
  { key: "review", labelKey: "board.col.review", color: "var(--warn)", emptyKey: "board.empty.review" },
  { key: "to_claim", labelKey: "board.col.to_claim", color: "var(--primary)", emptyKey: "board.empty.to_claim" },
  { key: "in_progress", labelKey: "board.col.in_progress", color: "var(--info)", emptyKey: "board.empty.in_progress" },
  { key: "resolved", labelKey: "board.col.resolved", color: "var(--ok)", emptyKey: "board.empty.resolved" },
  { key: "closed", labelKey: "board.col.closed", color: "var(--border-strong)", emptyKey: "board.empty.closed" },
];

interface Drag {
  card: BoardCard;
  // The moves its workflow allows, once they are read.
  moves: TicketMove[] | null;
}

/** Whether a ticket waiting to be claimed has nobody on it. */
const isUnowned = (card: BoardCard) => card.column === "to_claim" && !card.assignee;

/** Whether a card can be dragged to another column. */
const isDraggable = (card: BoardCard) => card.column !== "review" && card.column !== "to_claim";

/** The column a move takes a ticket to. */
function columnOf({ status }: TicketMove): BoardColumn {
  if (status.kind !== "completed") return "in_progress";
  return status.key === "closed" ? "closed" : "resolved";
}

export default function TicketBoard({
  user,
  scope,
  filters,
  query,
  teams,
  open,
  attempt,
  onOpen,
  onMoved,
}: {
  user: CurrentUser;
  scope: string;
  filters: string;
  query: string;
  teams: { slug: string; name: string }[];
  // The ticket open in the panel.
  open: string | null;
  // Changes when the board should be read again.
  attempt: number;
  onOpen: OpenTicket;
  onMoved: () => void;
}) {
  const { t } = useI18n();
  const quickMove = useQuickMove(user, onOpen);
  const { categories } = useCategories();
  const [cards, setCards] = useState<BoardCard[] | null>(null);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [drag, setDrag] = useState<Drag | null>(null);
  const [over, setOver] = useState<BoardColumn | null>(null);
  const [choice, setChoice] = useState<{ card: BoardCard; to: BoardColumn; moves: TicketMove[] } | null>(null);
  const [unavailable, setUnavailable] = useState<string | null>(null);
  const [canRetry, setCanRetry] = useState(false);

  const latest = useRef(0);

  useRegisterPageContext(
    cards
      ? {
          summary: {
            scope,
            layout: "board",
            total: String(Object.values(counts).reduce((sum, n) => sum + n, 0) || cards.length),
            ...(query ? { search: query } : {}),
          },
          visible_ids: cards.slice(0, 15).map((c) => c.public_id),
        }
      : { summary: { scope, layout: "board" } },
    !open,
  );

  const load = useCallback(async () => {
    const request = ++latest.current;
    const params = new URLSearchParams(filters);
    params.set("scope", scope);
    if (query) params.set("q", query);
    try {
      const board = await api.get<StaffTicketBoard>(`/api/tickets/board?${params}`);
      if (request !== latest.current) return;
      setCards(board.items);
      setCounts(board.counts);
      setUnavailable(null);
      setCanRetry(false);
    } catch (err) {
      if (request !== latest.current) return;
      const forbidden = err instanceof ApiError && err.status === 403;
      setUnavailable(forbidden ? t("board.forbidden") : t("board.loadError"));
      setCanRetry(!forbidden);
    }
  }, [scope, filters, query, t]);

  useEffect(() => {
    void load();
  }, [load, attempt]);

  const columns = COLUMNS;
  const toast = useToast();
  const [claiming, setClaiming] = useState<string | null>(null);

  // Claims a ticket routed to the person, or takes one nobody has.
  const claim = async (card: BoardCard) => {
    setClaiming(card.public_id);
    try {
      await api.post(`/api/tickets/${card.public_id}/${card.assignee ? "accept" : "take"}`, { expected_version: card.version });
      toast.success(t("board.claimed", { id: card.public_id }));
    } catch (err) {
      toast.error(
        err instanceof ApiError && err.code === "already_assigned"
          ? t("board.alreadyClaimed", { id: card.public_id })
          : t("board.claimError", { id: card.public_id }),
      );
    } finally {
      setClaiming(null);
      onMoved();
    }
  };
  const claimable = (card: BoardCard) =>
    card.column === "to_claim" && can(user, P.ticketsTake) && (card.assignee ? card.assignee === user.username : card.stage === "work");

  const startDrag = (card: BoardCard) => {
    setDrag({ card, moves: null });
    const read = (moves: TicketMove[]) => setDrag((d) => (d?.card.public_id === card.public_id ? { ...d, moves } : d));
    api
      .get<TicketMove[]>(`/api/lifecycle/tickets/${card.public_id}/transitions`)
      .then(read)
      .catch(() => read([]));
  };

  const movesTo = (column: BoardColumn) =>
    drag?.moves && drag.card.column !== column ? drag.moves.filter((m) => columnOf(m) === column) : [];

  const make = async (card: BoardCard, to: BoardColumn, move: TicketMove) => {
    setChoice(null);
    const previous = cards;
    setCards((all) => all && all.map((c) => (c.public_id === card.public_id ? { ...c, column: to } : c)));
    const outcome = await quickMove(card, move);
    if (outcome !== "moved") setCards(previous);
    if (outcome !== "opened") onMoved();
  };

  const drop = (to: BoardColumn) => {
    const card = drag?.card;
    const moves = movesTo(to);
    setDrag(null);
    setOver(null);
    if (!card || moves.length === 0) return;
    if (moves.length === 1) void make(card, to, moves[0]);
    else setChoice({ card, to, moves: [...moves].sort((a, b) => Number(b.is_usual) - Number(a.is_usual)) });
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {unavailable ? (
        <ErrorState title={unavailable} onRetry={canRetry ? () => void load() : undefined} />
      ) : !cards ? (
        <div className="flex gap-3 overflow-hidden" role="status" aria-label={t("board.loading")}>
          {columns.map((c) => (
            <div key={c.key} className="flex min-w-64 flex-1 flex-col gap-2 rounded-md border border-border bg-muted/60 p-3">
              <Skeleton className="h-4 w-24" />
              <Skeleton className="h-16" />
              <Skeleton className="h-16" />
            </div>
          ))}
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 gap-3 overflow-x-auto pb-2" data-tour="board">
          {columns.map((column) => {
            const colLabel = t(column.labelKey);
            const items = cards
              .filter((c) => c.column === column.key)
              .sort((a, b) => Number(isUnowned(b)) - Number(isUnowned(a)));
            const total = counts[column.key] ?? 0;
            const isSource = drag?.card.column === column.key;
            const allowed = movesTo(column.key).length > 0;
            const faded = drag?.moves && !isSource && !allowed;
            return (
              <section
                key={column.key}
                aria-label={colLabel}
                onDragOver={(e) => {
                  if (allowed) {
                    e.preventDefault();
                    setOver(column.key);
                  }
                }}
                onDragLeave={() => setOver((o) => (o === column.key ? null : o))}
                onDrop={(e) => {
                  e.preventDefault();
                  drop(column.key);
                }}
                className={`flex min-w-64 flex-1 flex-col rounded-md border transition-opacity duration-150 ${
                  over === column.key ? "border-foreground bg-muted" : "border-border bg-muted/60"
                } ${faded ? "opacity-40" : ""}`}
              >
                <div className="flex items-center gap-2 px-3 pb-2 pt-3">
                  <span aria-hidden className="h-2 w-2 shrink-0 rounded-full" style={{ background: column.color }} />
                  <h2 className="truncate text-sm font-semibold">{colLabel}</h2>
                  <span className="num text-xs text-muted-foreground">{total}</span>
                </div>
                <ul className="flex min-h-16 flex-1 flex-col gap-2 overflow-y-auto px-2 pb-2">
                  {items.length === 0 && <li className="px-1 py-1 text-xs text-muted-foreground">{t(column.emptyKey)}</li>}
                  {items.map((c) => (
                    <li
                      key={c.public_id}
                      draggable={isDraggable(c)}
                      onDragStart={(e) => {
                        e.dataTransfer.effectAllowed = "move";
                        e.dataTransfer.setData("text/plain", c.public_id);
                        startDrag(c);
                      }}
                      onDragEnd={() => {
                        setDrag(null);
                        setOver(null);
                      }}
                      className={`${isDraggable(c) ? "cursor-grab active:cursor-grabbing" : ""} rounded-md border ${c.public_id === open ? "border-primary" : "border-border"} bg-card p-2.5 text-sm transition-colors duration-150 hover:border-border-strong ${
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
                        {isUnowned(c) && (
                          <Badge variant="warn">
                            <UserRoundX aria-hidden />
                            {t("board.nobodyHas")}
                          </Badge>
                        )}
                        {statusText(c.status.name).toLowerCase() !== colLabel.toLowerCase() && (
                          <Badge variant="neutral" title={c.review ? (QUEUE_LABEL[c.review.queue] ?? humanize(c.review.queue)) : undefined}>
                            {statusText(c.status.name)}
                          </Badge>
                        )}
                        {c.priority && <PriorityChip priority={c.priority} />}
                        {(c.tags && c.tags.length > 0 ? c.tags : c.category ? [c.category] : []).map((slug, idx) => (
                          <span key={slug} className={idx === 0 ? "font-medium" : "text-muted-foreground"}>
                            {idx === 0 ? "" : "· "}
                            {categories.find((k) => k.slug === slug)?.name ?? humanize(slug)}
                          </span>
                        ))}
                      </div>
                      <div className="mt-1.5 flex flex-col gap-1 text-xs">
                        <span className="truncate text-muted-foreground">
                          {ownerText(c, user.username)}
                          {c.assigned_team && ` · ${teamText(c.assigned_team, teams)}`}</span>
                        <Deadline badge={c.sla} />
                      </div>
                      {claimable(c) && (
                        <Button size="xs" variant="outline" className="mt-2" disabled={claiming !== null} onClick={() => void claim(c)}>
                          {c.assignee ? t("board.claim") : t("board.take")}
                        </Button>
                      )}
                    </li>
                  ))}
                  {total > items.length && (
                    <li className="px-1 py-1 text-xs text-muted-foreground">
                      {t("board.showingNewest", { shown: items.length, total })}
                    </li>
                  )}
                </ul>
              </section>
            );
          })}
        </div>
      )}
      <Dialog open={choice !== null} onOpenChange={(shown) => !shown && setChoice(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("board.moveTitle", { id: choice?.card.public_id ?? "" })}</DialogTitle>
            <DialogDescription>
              {t("board.moveDesc", { col: choice ? t(COLUMNS.find((c) => c.key === choice.to)?.labelKey ?? "board.col.in_progress") : "" })}
            </DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-2">
            {choice?.moves.map((m) => (
              <Button
                key={m.status.id}
                variant={m.is_usual ? "default" : "outline"}
                onClick={() => void make(choice.card, choice.to, m)}
              >
                {statusText(m.status.name)}
              </Button>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
