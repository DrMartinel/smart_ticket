"use client";

// The console assistant (F15): a side panel on every Workspace page. Reads run as the person;
// a change it proposes waits for Send here, and a judgement waits as a draft on its ticket.

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { Bot, Eye, EyeOff, History, Maximize2, Minimize2, Minus, Plus, SendHorizontal, Trash2 } from "lucide-react";
import { AGENT_MESSAGE_MAX, TOOL_LABEL, useAgentConversation, type ActionResult, type AgentRow } from "@/lib/agent";
import { reasonText } from "@/lib/explain";
import { relativeTime } from "@/lib/format";
import { useI18n, type MessageKey } from "@/lib/i18n";
import { CHANGE_LABEL, RESOURCE_LABEL, changeOf, resourceOfPath } from "@/lib/infra";
import { usePageContext, type AgentPageContext } from "@/lib/page-context";
import type { AgentActionOut, AgentReceiptOut } from "@/lib/types/generated";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/states";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import AgentTrace from "@/components/AgentTrace";
import AnswerText from "@/components/AnswerText";
import QueryReceipts from "@/components/infra/QueryReceipts";

const OUTCOME_KEY: Record<AgentReceiptOut["outcome"], { key: MessageKey; variant: "ok" | "info" | "warn" | "danger" }> = {
  done: { key: "agent.outcome.done", variant: "ok" },
  awaiting_confirmation: { key: "agent.outcome.awaiting_confirmation", variant: "info" },
  draft_waiting: { key: "agent.outcome.draft_waiting", variant: "info" },
  refused: { key: "agent.outcome.refused", variant: "warn" },
  failed: { key: "agent.outcome.failed", variant: "danger" },
  unknown: { key: "agent.outcome.unknown", variant: "warn" },
};

function decoded(segment: string): string {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

/** The page a call's path is about: a ticket, a review item, an incident, a KB draft, or a cloud resource. */
function pageOf(path: string): { href: string; label: string } | null {
  const ticket = /\/api\/(?:lifecycle\/)?tickets\/([^/]+)/.exec(path)?.[1];
  if (ticket) return { href: `/tickets/${encodeURIComponent(decoded(ticket))}`, label: decoded(ticket) };
  const item = /\/api\/review\/items\/([^/]+)/.exec(path)?.[1];
  if (item) return { href: `/review/${encodeURIComponent(decoded(item))}`, label: "the review item" };
  const incident = /\/api\/incidents\/([^/]+)/.exec(path)?.[1];
  if (incident) return { href: `/incidents/${encodeURIComponent(decoded(incident))}`, label: decoded(incident) };
  const draft = /\/api\/kb\/drafts\/([^/]+)/.exec(path)?.[1];
  if (draft) return { href: `/kb/drafts/${encodeURIComponent(decoded(draft))}`, label: "the KB draft" };
  const resource = resourceOfPath(path);
  if (resource) return { href: resource.href, label: `the ${RESOURCE_LABEL[resource.kind]}` };
  return null;
}

function contextDisplayLabel(ctx: AgentPageContext): string {
  const name = ctx.summary?.name;
  if (ctx.entity_id && name) return `${name} (${ctx.entity_id})`;
  if (ctx.entity_id) return ctx.entity_id;
  return ctx.page_label || ctx.path;
}

export default function AgentPanel() {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [includeContext, setIncludeContext] = useState(true);
  const pageContext = usePageContext();
  const activeContext = includeContext ? pageContext : null;
  const agent = useAgentConversation(open, activeContext);
  const [draft, setDraft] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const last = agent.rows.at(-1);
  const lastState = last?.kind === "server" ? last.turn.state : last?.kind;

  useEffect(() => {
    if (!open || showHistory) return;
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [open, showHistory, agent.rows.length, lastState, agent.pending.length]);

  const submit = () => {
    const text = draft.trim();
    if (!text || agent.busy || agent.viewingEnded) return;
    setShowHistory(false);
    agent.send(text);
    setDraft("");
  };

  return (
    <DialogPrimitive.Root open={open} onOpenChange={setOpen} modal={false}>
      <DialogPrimitive.Trigger asChild>
        <Button
          size="sm"
          aria-label={t("agent.openBtn")}
          className={cn(
            "fixed right-4 bottom-4 z-30 shadow-float transition-[transform,opacity,background-color] duration-200 ease-out",
            open && "pointer-events-none scale-95 opacity-0",
          )}
        >
          <Bot aria-hidden />
          <span className="hidden sm:inline">{t("agent.label")}</span>
        </Button>
      </DialogPrimitive.Trigger>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Content
          onInteractOutside={(e) => e.preventDefault()}
          className={cn(
            "fixed right-4 bottom-4 z-50 flex flex-col overflow-hidden rounded-xl border border-border bg-card shadow-float transition-[width,height] duration-200 ease-out data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95 data-[state=closed]:duration-150 data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95",
            expanded
              ? "h-[min(760px,calc(100dvh-2rem))] w-[min(460px,calc(100vw-2rem))]"
              : "h-[min(520px,calc(100dvh-5.5rem))] w-[min(380px,calc(100vw-2rem))]",
          )}
        >
          <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border pr-2 pl-3.5">
            <div className="flex min-w-0 items-center gap-2">
              <Bot className="size-4 shrink-0 text-primary" aria-hidden />
              <DialogPrimitive.Title className="truncate text-sm font-semibold">{t("agent.label")}</DialogPrimitive.Title>
            </div>
            <DialogPrimitive.Description className="sr-only">
              {t("agent.srDesc")}
            </DialogPrimitive.Description>
            <div className="flex items-center gap-0.5">
              <button
                type="button"
                aria-pressed={showHistory}
                aria-label={t("agent.history")}
                title={t("agent.history")}
                onClick={() => {
                  const next = !showHistory;
                  setShowHistory(next);
                  if (next) void agent.refreshHistory();
                }}
                className={cn(
                  "inline-flex size-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground",
                  showHistory && "bg-muted text-foreground",
                )}
              >
                <History className="size-3.5" aria-hidden />
              </button>
              <button
                type="button"
                aria-label={t("agent.new")}
                title={t("agent.new")}
                disabled={agent.busy}
                onClick={() => {
                  agent.startNew();
                  setShowHistory(false);
                }}
                className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40"
              >
                <Plus className="size-3.5" aria-hidden />
              </button>
              <button
                type="button"
                aria-pressed={expanded}
                aria-label={expanded ? t("agent.compact") : t("agent.expand")}
                title={expanded ? t("agent.compact") : t("agent.expand")}
                onClick={() => setExpanded((v) => !v)}
                className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
              >
                {expanded ? <Minimize2 className="size-3.5" aria-hidden /> : <Maximize2 className="size-3.5" aria-hidden />}
              </button>
              <DialogPrimitive.Close
                aria-label={t("agent.minimize")}
                title={t("agent.minimize")}
                className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
              >
                <Minus className="size-3.5" aria-hidden />
              </DialogPrimitive.Close>
            </div>
          </div>
          {showHistory ? (
            <div className="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto bg-background p-3 text-sm">
              {agent.historyError ? (
                <p role="alert" className="text-xs text-muted-foreground">
                  {t("agent.historyError")}
                </p>
              ) : agent.history.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  {agent.historyLoading ? `${t("state.loading")}…` : t("agent.historyEmpty")}
                </p>
              ) : (
                <ul className="flex flex-col gap-1">
                  {agent.history.map((c) => {
                    const active = c.conversation_id === agent.currentId;
                    return (
                      <li key={c.conversation_id} className="group flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => {
                            void agent.openConversation(c.conversation_id);
                            setShowHistory(false);
                          }}
                          className={cn(
                            "flex min-w-0 flex-1 flex-col gap-0.5 rounded-md px-2.5 py-2 text-left transition-colors hover:bg-muted",
                            active && "bg-muted font-medium",
                          )}
                        >
                          <span className="truncate text-xs text-foreground">
                            {c.first_message || t("agent.untitled")}
                          </span>
                          <span className="flex items-center gap-2 text-[11px] text-muted-foreground">
                            <span>{relativeTime(c.last_activity_at)}</span>
                            <span>·</span>
                            <span className="num">{c.turns}</span>
                          </span>
                        </button>
                        <button
                          type="button"
                          aria-label={t("agent.deleteChat")}
                          title={t("agent.deleteChat")}
                          onClick={(e) => {
                            e.stopPropagation();
                            void agent.removeConversation(c.conversation_id);
                          }}
                          className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground opacity-70 transition-colors hover:bg-muted hover:text-danger group-hover:opacity-100"
                        >
                          <Trash2 className="size-3.5" aria-hidden />
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          ) : (
            <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto bg-background p-3 text-sm">
              {agent.rows.length === 0 ? (
                <p className="text-xs leading-5 text-muted-foreground">
                  {t("agent.emptyHint")}
                </p>
              ) : (
                agent.rows.map((row) => (
                  <Turn
                    key={row.key}
                    row={row}
                    pending={agent.pending}
                    busyAction={agent.busyAction}
                    actionError={agent.actionError}
                    results={agent.results}
                    onConfirm={agent.confirm}
                    onDismiss={agent.dismiss}
                    onRetry={agent.retry}
                    busy={agent.busy}
                    onAsk={agent.send}
                  />
                ))
              )}
              <div ref={endRef} className="h-1 shrink-0" aria-hidden="true" />
            </div>
          )}
          <form
            className="flex shrink-0 flex-col gap-1.5 border-t border-border p-2.5"
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            {agent.viewingEnded && (
              <div role="status" className="flex items-center justify-between gap-2 rounded-md bg-muted px-2.5 py-1.5 text-xs text-muted-foreground">
                <span className="truncate">{t("agent.endedNotice")}</span>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="h-6 px-2 text-xs"
                  onClick={() => {
                    agent.startNew();
                    setShowHistory(false);
                  }}
                >
                  <Plus className="size-3" aria-hidden />
                  {t("agent.new")}
                </Button>
              </div>
            )}
            {pageContext && (
              <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                <span className="flex min-w-0 items-center gap-1.5 truncate">
                  {includeContext ? (
                    <Eye className="size-3.5 shrink-0 text-primary" aria-hidden />
                  ) : (
                    <EyeOff className="size-3.5 shrink-0" aria-hidden />
                  )}
                  <span className="truncate">
                    {includeContext
                      ? t("agent.contextViewing", { label: contextDisplayLabel(pageContext) })
                      : t("agent.contextOff")}
                  </span>
                </span>
                <button
                  type="button"
                  aria-pressed={includeContext}
                  aria-label={t("agent.contextToggle")}
                  title={t("agent.contextToggle")}
                  onClick={() => setIncludeContext((v) => !v)}
                  className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                >
                  {includeContext ? t("agent.cancel") : t("agent.open")}
                </button>
              </div>
            )}
            <Textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  submit();
                }
              }}
              disabled={agent.viewingEnded}
              maxLength={AGENT_MESSAGE_MAX}
              rows={2}
              aria-label={t("agent.placeholder")}
              placeholder={t("agent.placeholder")}
            />
            <div className="flex justify-end">
              <Button type="submit" size="sm" disabled={agent.busy || agent.viewingEnded || !draft.trim()}>
                <SendHorizontal aria-hidden className="size-4" />
                {t("agent.send")}
              </Button>
            </div>
          </form>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  const sameDay = date.toDateString() === new Date().toDateString();
  return sameDay
    ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function Byline({ who, at }: { who: string; at?: string }) {
  return (
    <p className="flex items-baseline gap-2 text-xs text-muted-foreground">
      <span className="font-medium text-foreground">{who}</span>
      {at && <time dateTime={at}>{formatTime(at)}</time>}
    </p>
  );
}

function Question({ text, at }: { text: string; at?: string }) {
  const { t } = useI18n();
  return (
    <article className="motion-msg-user flex flex-col items-end gap-1.5">
      <Byline who={t("agent.you")} at={at} />
      <div className="ml-auto max-w-[90%] whitespace-pre-wrap break-words rounded-md bg-muted px-3.5 py-2.5 text-sm leading-6">
        {text}
      </div>
    </article>
  );
}

function Reply({ children }: { children: React.ReactNode }) {
  const { t } = useI18n();
  return (
    <article className="motion-msg-reply flex flex-col gap-1.5">
      <Byline who={t("agent.label")} />
      <Card className="border-l-2 border-l-primary px-3.5 py-3 text-sm leading-6">{children}</Card>
    </article>
  );
}

function Working({ label }: { label: string }) {
  return (
    <div role="status" className="flex flex-col gap-2">
      <p className="flex items-center gap-2 text-muted-foreground">
        <span>{label}</span>
        <span aria-hidden className="inline-flex items-center gap-1">
          <span className="motion-thinking-dot" />
          <span className="motion-thinking-dot" />
          <span className="motion-thinking-dot" />
        </span>
      </p>
      <span className="progress" aria-hidden />
    </div>
  );
}

function Turn({
  row,
  pending,
  busyAction,
  actionError,
  results,
  onConfirm,
  onDismiss,
  onRetry,
  busy,
  onAsk,
}: {
  row: AgentRow;
  pending: AgentActionOut[];
  busyAction: string | null;
  actionError: Record<string, string>;
  results: Record<string, ActionResult>;
  onConfirm: (a: AgentActionOut) => Promise<void> | void;
  onDismiss: (a: AgentActionOut) => Promise<void> | void;
  onRetry: (key: string) => void;
  busy: boolean;
  onAsk: (text: string) => void;
}) {
  const { t } = useI18n();
  if (row.kind === "ended") {
    return (
      <p role="status" className="motion-card-pop border-t border-border pt-3 text-center text-xs text-muted-foreground">
        {t("agent.emptyHint")}
      </p>
    );
  }
  const asked = row.kind === "server" ? row.turn.message_masked : row.text;
  const queuedAt = row.kind === "server" ? row.turn.queued_at : undefined;
  return (
    <div className="flex flex-col gap-3">
      <Question text={asked} at={queuedAt} />
      <Reply>
        {row.kind === "sending" ? (
          <Working label={t("agent.sending")} />
        ) : row.kind === "server" && (row.turn.state === "queued" || row.turn.state === "running") ? (
          row.turn.trace ? (
            <AgentTrace trace={row.turn.trace} running />
          ) : (
            <Working label={t("agent.working")} />
          )
        ) : row.kind === "failed" ? (
          <ErrorState compact title={row.error} onRetry={() => onRetry(row.key)} />
        ) : (
          <div className="motion-card-pop flex flex-col gap-3">
            <AnswerText text={row.turn.reply} />
            {row.turn.trace && <AgentTrace trace={row.turn.trace} />}
            {row.turn.state === "replied" && (row.turn.choices ?? []).length > 0 && (
              <div role="group" className="flex flex-wrap gap-2">
                {(row.turn.choices ?? []).map((c) => (
                  <Button key={`${c.kind}:${c.id ?? ""}`} size="sm" variant="outline" disabled={busy} onClick={() => onAsk(c.label)}>
                    {c.label}
                  </Button>
                ))}
              </div>
            )}
            {row.turn.state === "handed_off" && row.turn.stop_reason && (
              <p className="text-xs text-muted-foreground">{reasonText(row.turn.stop_reason)}</p>
            )}
            {row.turn.receipts.length > 0 && (
              <ul className="flex flex-col gap-1.5 border-t border-border pt-3">
                {row.turn.receipts.map((r, i) => {
                  const page = pageOf(r.path);
                  const result = r.action_id ? results[r.action_id] : undefined;
                  const badge = result
                    ? { label: result.label, variant: result.tone }
                    : { label: t(OUTCOME_KEY[r.outcome].key), variant: OUTCOME_KEY[r.outcome].variant };
                  return (
                    <li key={i} className="flex flex-wrap items-center gap-2">
                      <Badge variant={badge.variant}>{badge.label}</Badge>
                      <span>{TOOL_LABEL[r.tool] ?? r.tool}</span>
                      {page && (
                        <Link href={page.href} className="text-primary hover:underline">
                          {page.label}
                        </Link>
                      )}
                      {result && <span className="w-full text-muted-foreground">{result.text}</span>}
                    </li>
                  );
                })}
              </ul>
            )}
            <QueryReceipts
              queries={row.turn.trace ? [] : (row.turn.queries ?? [])}
              warnings={row.turn.warnings ?? []}
            />
            {(() => {
              const turnPending = row.turn.receipts
                .filter((r) => r.outcome === "awaiting_confirmation" && r.action_id)
                .flatMap((r) => pending.filter((a) => a.action_id === r.action_id))
                .sort((a, b) => (a.group_seq ?? 1) - (b.group_seq ?? 1));
              if (turnPending.length === 0) return null;
              if (turnPending.length === 1) {
                const a = turnPending[0];
                return (
                  <ConfirmCard
                    key={a.action_id}
                    action={a}
                    busy={busyAction === a.action_id}
                    error={actionError[a.action_id]}
                    onConfirm={() => void onConfirm(a)}
                    onDismiss={() => void onDismiss(a)}
                  />
                );
              }
              return (
                <GroupedConfirmCard
                  actions={turnPending}
                  busyAction={busyAction}
                  actionError={actionError}
                  onConfirm={onConfirm}
                  onDismiss={onDismiss}
                />
              );
            })()}
          </div>
        )}
      </Reply>
    </div>
  );
}

function ConfirmCard({
  action,
  busy,
  error,
  onConfirm,
  onDismiss,
}: {
  action: AgentActionOut;
  busy: boolean;
  error: string | undefined;
  onConfirm: () => void;
  onDismiss: () => void;
}) {
  const { t } = useI18n();
  const payload = (action.arguments.payload ?? {}) as Record<string, unknown>;
  const page = pageOf(action.path);
  const change = changeOf(action);
  const resource = resourceOfPath(action.path);
  return (
    <Card className="motion-card-pop flex flex-col gap-2 border-info/40 px-3 py-2.5" aria-label={t("agent.confirmAria")}>
      <p className="font-medium">
        {TOOL_LABEL[action.tool] ?? action.tool}
        {page && <span className="font-normal text-muted-foreground"> · {page.label}</span>}
      </p>
      {change && resource && (
        <p className="text-xs text-muted-foreground">
          {CHANGE_LABEL[change]} of {RESOURCE_LABEL[resource.kind]} <span className="font-mono">{resource.id}</span>
          {typeof payload.server_id === "string" && <> to server <span className="font-mono">{payload.server_id}</span></>}
          {typeof payload.public_id === "string" && <>, for ticket {payload.public_id}</>}.{" "}
          <Link href={resource.href} className="text-primary hover:underline">
            Check its state first
          </Link>
        </p>
      )}
      {typeof payload.body === "string" && (
        <blockquote className="whitespace-pre-wrap rounded-md bg-muted px-3 py-2">{payload.body}</blockquote>
      )}
      {(payload.visibility === "public" || payload.visibility === "internal") && (
        <p className="text-xs text-muted-foreground">
          {payload.visibility === "public" ? "Public: the requester sees it." : "Internal: staff only."}
          {payload.move_to_waiting === true && " Moves the ticket to waiting on the requester."}
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        {t("agent.confirmWarning", {
          time: new Date(action.expires_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
        })}
      </p>
      {error && (
        <p role="alert" className="text-danger">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button size="sm" onClick={onConfirm} disabled={busy}>
          {t("agent.send")}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDismiss} disabled={busy}>
          {t("agent.cancel")}
        </Button>
      </div>
    </Card>
  );
}

function GroupedConfirmCard({
  actions,
  busyAction,
  actionError,
  onConfirm,
  onDismiss,
}: {
  actions: AgentActionOut[];
  busyAction: string | null;
  actionError: Record<string, string>;
  onConfirm: (a: AgentActionOut) => Promise<void> | void;
  onDismiss: (a: AgentActionOut) => Promise<void> | void;
}) {
  const { t } = useI18n();
  const [selected, setSelected] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(actions.map((a) => [a.action_id, true])),
  );
  const [applying, setApplying] = useState(false);

  const toggle = (id: string) => setSelected((prev) => ({ ...prev, [id]: !(prev[id] ?? true) }));

  const applySelected = async () => {
    setApplying(true);
    try {
      for (const a of actions) {
        if (selected[a.action_id] ?? true) {
          await onConfirm(a);
        } else {
          await onDismiss(a);
        }
      }
    } finally {
      setApplying(false);
    }
  };

  const cancelAll = async () => {
    setApplying(true);
    try {
      for (const a of actions) {
        await onDismiss(a);
      }
    } finally {
      setApplying(false);
    }
  };

  const busy = applying || busyAction !== null;

  return (
    <Card className="motion-card-pop flex flex-col gap-2.5 border-info/40 px-3 py-2.5" aria-label={t("agent.confirmAria")}>
      <p className="text-xs font-medium text-muted-foreground">
        {actions.length} proposed changes
      </p>
      <ul className="flex flex-col gap-2">
        {actions.map((a) => {
          const page = pageOf(a.path);
          const checked = selected[a.action_id] ?? true;
          const err = actionError[a.action_id];
          return (
            <li key={a.action_id} className="flex flex-col gap-1 border-b border-border/50 pb-1.5 last:border-b-0 last:pb-0">
              <label className="flex cursor-pointer items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={busy}
                  onChange={() => toggle(a.action_id)}
                  className="size-4 accent-primary"
                />
                <span className="font-medium">{TOOL_LABEL[a.tool] ?? a.tool}</span>
                {page && (
                  <Link href={page.href} className="text-primary hover:underline">
                    {page.label}
                  </Link>
                )}
              </label>
              {err && (
                <p role="alert" className="pl-6 text-xs text-danger">
                  {err}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      <div className="flex gap-2">
        <Button size="sm" onClick={() => void applySelected()} disabled={busy}>
          Apply selected
        </Button>
        <Button size="sm" variant="ghost" onClick={() => void cancelAll()} disabled={busy}>
          Cancel all
        </Button>
      </div>
    </Card>
  );
}
