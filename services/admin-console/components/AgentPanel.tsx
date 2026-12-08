"use client";

// The console assistant (F15): a side panel on every Workspace page. Reads run as the person;
// a change it proposes waits for Send here, and a judgement waits as a draft on its ticket.

import Link from "next/link";
import { useState } from "react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { Bot, Plus, X } from "lucide-react";
import { AGENT_MESSAGE_MAX, TOOL_LABEL, useAgentConversation, type ActionResult, type AgentRow } from "@/lib/agent";
import { reasonText } from "@/lib/explain";
import { useI18n, type MessageKey } from "@/lib/i18n";
import { CHANGE_LABEL, RESOURCE_LABEL, changeOf, resourceOfPath } from "@/lib/infra";
import type { AgentActionOut, AgentReceiptOut } from "@/lib/types/generated";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import AgentTrace from "@/components/AgentTrace";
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

export default function AgentPanel() {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const agent = useAgentConversation(open);
  const [draft, setDraft] = useState("");

  const submit = () => {
    const text = draft.trim();
    if (!text || agent.busy) return;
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
          className="fixed inset-y-0 right-0 z-50 flex w-[min(420px,100vw)] flex-col border-l border-border bg-card shadow-float duration-200 ease-out data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:slide-out-to-right data-[state=closed]:duration-150 data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:slide-in-from-right"
        >
          <div className="flex h-14 items-center justify-between gap-2 border-b border-border pr-2 pl-4">
            <DialogPrimitive.Title className="text-sm font-semibold">{t("agent.label")}</DialogPrimitive.Title>
            <DialogPrimitive.Description className="sr-only">
              {t("agent.srDesc")}
            </DialogPrimitive.Description>
            <div className="flex items-center gap-1">
              <Button variant="ghost" size="sm" onClick={() => void agent.startNew()} disabled={agent.busy}>
                <Plus aria-hidden /> {t("agent.new")}
              </Button>
              <DialogPrimitive.Close aria-label={t("agent.closeBtn")} className="inline-flex size-9 items-center justify-center rounded-md hover:bg-muted">
                <X className="size-4" />
              </DialogPrimitive.Close>
            </div>
          </div>
          <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4 text-sm">
            {agent.rows.length === 0 ? (
              <p className="text-muted-foreground">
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
          </div>
          <form
            className="flex flex-col gap-2 border-t border-border p-3"
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <Textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  submit();
                }
              }}
              maxLength={AGENT_MESSAGE_MAX}
              rows={2}
              aria-label={t("agent.placeholder")}
              placeholder={t("agent.placeholder")}
            />
            <div className="flex justify-end">
              <Button type="submit" size="sm" disabled={agent.busy || !draft.trim()}>
                {t("agent.send")}
              </Button>
            </div>
          </form>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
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
  return (
    <div className="flex flex-col gap-2">
      <p className="motion-msg-user ml-auto max-w-[90%] whitespace-pre-wrap rounded-md bg-muted px-3 py-2">{asked}</p>
      {row.kind === "sending" || (row.kind === "server" && (row.turn.state === "queued" || row.turn.state === "running")) ? (
        row.kind === "server" && row.turn.trace ? (
          <AgentTrace trace={row.turn.trace} running />
        ) : (
          <p role="status" className="motion-msg-reply text-muted-foreground">
            {t("agent.working")}…
          </p>
        )
      ) : row.kind === "failed" ? (
        <div className="motion-msg-reply flex flex-wrap items-center gap-2">
          <p role="alert" className="text-danger">
            {row.error}
          </p>
          <Button size="sm" variant="ghost" onClick={() => onRetry(row.key)}>
            {t("state.tryAgain")}
          </Button>
        </div>
      ) : (
        <div className="motion-msg-reply flex flex-col gap-2">
          <p className="whitespace-pre-wrap">{row.turn.reply}</p>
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
            <ul className="flex flex-col gap-1.5 border-t border-border pt-2">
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
