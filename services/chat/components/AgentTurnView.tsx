"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type {
  AgentActionOut,
  AgentChoiceOut,
  AgentNeedsStaffOut,
  AgentReceiptOut,
  AgentTicketDraftOut,
  AgentTicketIn,
  ChatTurnOut,
} from "@/lib/types/generated";
import type { ActionResult, AgentRow } from "@/lib/agent";
import { agentApi } from "@/lib/api";
import { useI18n, type MessageKey } from "@/lib/i18n";
import { CLOUD_TOOL_LABEL } from "@/lib/infra";
import AnswerText from "./AnswerText";
import AgentTrace from "./AgentTrace";
import { QueryReceipts, ServerChange, SupportMayStart } from "./CloudCards";
import { PLACEHOLDER, Question, Reply, Working } from "./TurnView";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/states";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

// What each chat tool is called in a receipt or a confirmation card.
const TOOL_LABEL: Record<string, string> = {
  request_ticket: "Asked for a ticket",
  reply_to_my_ticket: "Reply to your ticket",
  reopen_my_ticket: "Reopen your ticket",
  list_my_notifications: "Checked your notifications",
  mark_notification_read: "Marked a notification read",
  mark_all_notifications_read: "Marked all notifications read",
  list_department_tickets: "Checked department tickets",
  ...CLOUD_TOOL_LABEL,
};

const OUTCOME_KEY: Record<AgentReceiptOut["outcome"], { key: MessageKey; variant: "ok" | "info" | "warn" | "danger" }> = {
  done: { key: "outcome.done", variant: "ok" },
  awaiting_confirmation: { key: "outcome.awaiting_confirmation", variant: "info" },
  draft_waiting: { key: "outcome.draft_waiting", variant: "info" },
  refused: { key: "outcome.refused", variant: "warn" },
  failed: { key: "outcome.failed", variant: "danger" },
  unknown: { key: "outcome.unknown", variant: "warn" },
};

const TOOL_KEY: Record<string, MessageKey> = {
  request_ticket: "tool.request_ticket",
  reply_to_my_ticket: "tool.reply_to_my_ticket",
  reopen_my_ticket: "tool.reopen_my_ticket",
  list_my_notifications: "tool.list_my_notifications",
  mark_notification_read: "tool.mark_notification_read",
  mark_all_notifications_read: "tool.mark_all_notifications_read",
  list_department_tickets: "tool.list_department_tickets",
};

const TICKET_IN_PATH = /\/tickets\/([^/]+)/;

function ticketIn(path: string): string | undefined {
  const segment = TICKET_IN_PATH.exec(path)?.[1];
  if (!segment) return undefined;
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

export default function AgentTurnView({
  row,
  pending,
  handoff,
  busyAction,
  actionError,
  results,
  creating,
  createError,
  onConfirm,
  onDismiss,
  onOpenTicket,
  onRetry,
  onChoose,
  busy,
  viewingEnded,
}: {
  row: AgentRow;
  pending: AgentActionOut[];
  handoff: ChatTurnOut | undefined;
  busyAction: string | null;
  actionError: Record<string, string>;
  results: Record<string, ActionResult>;
  creating: string | null;
  createError: Record<string, string>;
  onConfirm: (action: AgentActionOut) => Promise<void> | void;
  onDismiss: (action: AgentActionOut) => Promise<void> | void;
  onOpenTicket: (turnId: string, sent?: AgentTicketIn) => void;
  onRetry: (key: string) => void;
  onChoose: (choice: AgentChoiceOut) => void;
  busy: boolean;
  viewingEnded: boolean;
}) {
  const { t: tr } = useI18n();
  if (row.kind === "ended") {
    return (
      <p role="status" className="motion-surface-in border-t border-border pt-3 text-center text-xs text-muted-foreground">
        {tr("turn.endedRow")}
      </p>
    );
  }
  if (row.kind === "sending") {
    return (
      <>
        <Question text={row.text} />
        <Reply>
          <Working label={tr("turn.sending")} />
        </Reply>
      </>
    );
  }
  if (row.kind === "failed") {
    return (
      <>
        <Question text={row.text} />
        <Reply>
          <ErrorState compact title={row.error} onRetry={() => onRetry(row.key)} />
        </Reply>
      </>
    );
  }

  const t = row.turn;
  const asked = t.receipts.filter((r) => r.outcome === "awaiting_confirmation" && r.action_id);
  const cards = asked
    .flatMap((r) => pending.filter((a) => a.action_id === r.action_id))
    .sort((a, b) => (a.group_seq ?? 1) - (b.group_seq ?? 1));
  const acts = t.receipts;
  const answered = asked.flatMap((r) => (r.action_id && results[r.action_id] ? [results[r.action_id]] : []));
  return (
    <>
      <Question text={t.message_masked} masked={PLACEHOLDER.test(t.message_masked)} at={t.queued_at} />
      <Reply>
        {t.state === "queued" || t.state === "running" ? (
          t.trace ? (
            <AgentTrace trace={t.trace} running />
          ) : (
            <Working label={tr("turn.working")} />
          )
        ) : (
          <div className="motion-card-pop flex flex-col gap-3">
            <AnswerText text={t.reply} />
            {t.trace && <AgentTrace trace={t.trace} />}
            {t.state === "replied" && (t.choices ?? []).length > 0 && (
              <ChoiceCard
                choices={t.choices ?? []}
                disabled={busy || viewingEnded}
                onPick={onChoose}
              />
            )}
            <QueryReceipts
              queries={t.trace ? [] : (t.queries ?? [])}
              warnings={t.warnings ?? []}
              language={t.language}
            />
            {acts.length > 0 && (
              <ul aria-label={tr("turn.whatDid")} className="flex flex-col gap-1.5 border-t border-border pt-3">
                {acts.map((r, i) => (
                  <Receipt key={i} receipt={r} result={r.action_id ? results[r.action_id] : undefined} />
                ))}
              </ul>
            )}
            {cards.length === 1 && (
              <ConfirmCard
                action={cards[0]}
                busy={busyAction === cards[0].action_id}
                error={actionError[cards[0].action_id]}
                onConfirm={() => onConfirm(cards[0])}
                onDismiss={() => onDismiss(cards[0])}
              />
            )}
            {cards.length > 1 && (
              <GroupedConfirmCard
                actions={cards}
                busyAction={busyAction}
                actionError={actionError}
                onConfirm={onConfirm}
                onDismiss={onDismiss}
              />
            )}
            {answered.map((result, i) => (
              <p key={i} role="status" className="motion-surface-in text-sm">
                {result.text}{" "}
                {result.ticket && (
                  <Link href={`/tickets/${encodeURIComponent(result.ticket)}`} className="num text-primary hover:underline">
                    {result.ticket}
                  </Link>
                )}
              </p>
            ))}
            {t.state === "handed_off" && t.needs_staff && (
              <NeedsStaff
                turnId={t.turn_id}
                parts={t.needs_staff}
                offered={t.ticket_offered ?? false}
                ticket={t.handoff_ticket}
                draft={t.ticket_draft}
                busy={creating === t.turn_id}
                error={createError[t.turn_id]}
                onOpen={(sent) => onOpenTicket(t.turn_id, sent)}
              />
            )}
            {t.state !== "handed_off" && t.ticket_offered && !t.handoff_ticket && (
              <TicketOffer
                turnId={t.turn_id}
                draft={t.ticket_draft}
                busy={creating === t.turn_id}
                error={createError[t.turn_id]}
                onOpen={(sent) => onOpenTicket(t.turn_id, sent)}
              />
            )}
            {t.state === "handed_off" && !t.needs_staff && t.ticket_offered && !t.handoff_ticket && (
              <TicketOffer
                turnId={t.turn_id}
                draft={t.ticket_draft}
                busy={creating === t.turn_id}
                error={createError[t.turn_id]}
                onOpen={(sent) => onOpenTicket(t.turn_id, sent)}
              />
            )}
            {(t.state === "handed_off" ? !t.needs_staff : true) && t.handoff_ticket && (
              <Handoff publicId={t.handoff_ticket} ticket={handoff} />
            )}
          </div>
        )}
      </Reply>
    </>
  );
}

function Receipt({ receipt, result }: { receipt: AgentReceiptOut; result: ActionResult | undefined }) {
  const { t } = useI18n();
  const outcome = result
    ? { label: result.label, variant: result.tone }
    : { label: t(OUTCOME_KEY[receipt.outcome].key), variant: OUTCOME_KEY[receipt.outcome].variant };
  const toolLabel = TOOL_KEY[receipt.tool] ? t(TOOL_KEY[receipt.tool]) : (TOOL_LABEL[receipt.tool] ?? receipt.tool);
  const ticket = ticketIn(receipt.path);
  return (
    <li className="flex flex-wrap items-center gap-2 text-sm">
      <Badge variant={outcome.variant}>{outcome.label}</Badge>
      <span>{toolLabel}</span>
      {ticket && (
        <Link href={`/tickets/${encodeURIComponent(ticket)}`} className="num text-primary hover:underline">
          {ticket}
        </Link>
      )}
    </li>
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
  const text = typeof payload.body === "string" ? payload.body : typeof payload.reason === "string" ? payload.reason : null;
  const ticket = ticketIn(action.path);
  const toolLabel = TOOL_KEY[action.tool] ? t(TOOL_KEY[action.tool]) : (TOOL_LABEL[action.tool] ?? action.tool);
  return (
    <Card className="motion-card-pop flex flex-col gap-3 border-info/40 px-4 py-3" aria-label={t("turn.confirmAria")}>
      <p className="text-sm font-medium">
        {toolLabel}
        {ticket && <span className="num"> · {ticket}</span>}
      </p>
      {action.target_kind === "server" && <ServerChange action={action} />}
      {text && <blockquote className="whitespace-pre-wrap rounded-md bg-muted px-3 py-2 text-sm">{text}</blockquote>}
      <p className="text-xs text-muted-foreground">
        {t("turn.confirmWarning", { time: new Date(action.expires_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) })}
      </p>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button size="sm" onClick={onConfirm} disabled={busy}>
          {t("composer.send")}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDismiss} disabled={busy}>
          {t("turn.cancel")}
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
  onConfirm: (action: AgentActionOut) => Promise<void> | void;
  onDismiss: (action: AgentActionOut) => Promise<void> | void;
}) {
  const { t } = useI18n();
  const [selected, setSelected] = useState<Record<string, boolean>>({});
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
    <Card className="motion-card-pop flex flex-col gap-3 border-info/40 px-4 py-3" aria-label={t("turn.confirmAria")}>
      <p className="text-xs font-medium text-muted-foreground">
        {t("turn.proposedCount", { count: actions.length })}
      </p>
      <ul className="flex flex-col gap-2">
        {actions.map((a) => {
          const checked = selected[a.action_id] ?? true;
          const err = actionError[a.action_id];
          const ticket = ticketIn(a.path);
          const toolLabel = TOOL_KEY[a.tool] ? t(TOOL_KEY[a.tool]) : (TOOL_LABEL[a.tool] ?? a.tool);
          const payload = (a.arguments.payload ?? {}) as Record<string, unknown>;
          const text =
            typeof payload.body === "string"
              ? payload.body
              : typeof payload.reason === "string"
                ? payload.reason
                : null;
          return (
            <li key={a.action_id} className="flex flex-col gap-1 border-b border-border/50 pb-2 last:border-b-0 last:pb-0">
              <label className="flex cursor-pointer items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={busy}
                  onChange={() => toggle(a.action_id)}
                  className="size-4 accent-primary"
                />
                <span className="font-medium">
                  {toolLabel}
                  {ticket && <span className="num"> · {ticket}</span>}
                </span>
              </label>
              {a.target_kind === "server" && <div className="pl-6"><ServerChange action={a} /></div>}
              {text && (
                <blockquote className="ml-6 whitespace-pre-wrap rounded-md bg-muted px-3 py-1.5 text-xs">
                  {text}
                </blockquote>
              )}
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
          {t("turn.applySelected")}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => void cancelAll()} disabled={busy}>
          {t("turn.cancelAll")}
        </Button>
      </div>
    </Card>
  );
}

function Handoff({ publicId, ticket }: { publicId: string; ticket: ChatTurnOut | undefined }) {
  const { t } = useI18n();
  const link = (
    <Link href={`/tickets/${encodeURIComponent(publicId)}`} className="num text-primary hover:underline">
      {publicId}
    </Link>
  );
  if (!ticket || ticket.state === "thinking") return <Working label={t("turn.passingHandoff")} />;
  return <p className="motion-surface-in border-t border-border pt-3 text-sm">{t("turn.handoffDone")} {link}.</p>;
}

/** The reply's choices as buttons; a press hands the choice to `onPick`. */
function ChoiceCard({
  choices,
  disabled,
  onPick,
}: {
  choices: AgentChoiceOut[];
  disabled: boolean;
  onPick: (choice: AgentChoiceOut) => void;
}) {
  const { t } = useI18n();
  return (
    <div role="group" aria-label={t("turn.chooseOne")} className="motion-surface-in flex flex-wrap gap-2">
      {choices.map((c) => (
        <Button
          key={`${c.kind}:${c.id ?? ""}`}
          size="sm"
          variant="outline"
          disabled={disabled}
          onClick={() => onPick(c)}
        >
          {c.label}
        </Button>
      ))}
    </div>
  );
}

/** What follows the assistant's own words when it passes a request to support: the line about
 * what it checked, the button that opens the ticket, then the ticket once it is open. */
function NeedsStaff({
  turnId,
  parts,
  offered,
  ticket,
  draft,
  busy,
  error,
  onOpen,
}: {
  turnId: string;
  parts: AgentNeedsStaffOut;
  offered: boolean;
  ticket: string | null;
  draft: AgentTicketDraftOut | null | undefined;
  busy: boolean;
  error: string | undefined;
  onOpen: (sent?: AgentTicketIn) => void;
}) {
  const [before, after] = ticket && parts.opened ? parts.opened.split(ticket, 2) : [parts.opened, undefined];
  return (
    <div className="motion-surface-in flex flex-col gap-2 border-t border-border pt-3 text-sm">
      {parts.checked && <p>{parts.checked}</p>}
      {ticket ? (
        <p role="status">
          {before}
          {after !== undefined && (
            <>
              <Link href={`/tickets/${encodeURIComponent(ticket)}`} className="num text-primary hover:underline">
                {ticket}
              </Link>
              {after}
            </>
          )}
        </p>
      ) : (
        offered && (
          <>
            {error && (
              <p role="alert" className="text-danger">
                {error}
              </p>
            )}
            <TicketDraft turnId={turnId} draft={draft} busy={busy} label={parts.button} onOpen={onOpen} />
          </>
        )
      )}
    </div>
  );
}

// A placeholder that stands for a hidden personal detail, such as [PHONE_VN_1].
const HIDDEN_DETAIL = /\[[A-Z]+(?:_[A-Z]+)*_\d+\]/;

/** The ticket on offer, for the person to check, change and send (ADR-0059); one the turn did
 * not draft is drafted when the card shows (ADR-0073). */
function TicketDraft({
  turnId,
  draft,
  busy,
  label,
  onOpen,
}: {
  turnId: string;
  draft: AgentTicketDraftOut | null | undefined;
  busy: boolean;
  label: string;
  onOpen: (sent?: AgentTicketIn) => void;
}) {
  const { t } = useI18n();
  const [subject, setSubject] = useState(draft?.subject ?? "");
  const [body, setBody] = useState(draft?.body ?? "");
  const [drafted, setDrafted] = useState(draft?.drafted ?? false);
  const [drafting, setDrafting] = useState(draft?.draftable ?? false);
  const [mayStart, setMayStart] = useState<string[]>([]);
  const asked = useRef(false);
  const edited = useRef(false);
  useEffect(() => {
    if (!draft?.draftable || asked.current) return;
    asked.current = true;
    agentApi
      .draftTicket(turnId)
      .then((turn) => {
        const written = turn.ticket_draft;
        if (!written?.drafted || edited.current) return;
        setSubject(written.subject);
        setBody(written.body);
        setDrafted(true);
      })
      .catch(() => undefined)
      .finally(() => setDrafting(false));
  }, [turnId, draft?.draftable]);
  if (!draft) {
    return (
      <div>
        <Button size="sm" onClick={() => onOpen()} disabled={busy}>
          {label}
        </Button>
      </div>
    );
  }
  const sendable = subject.trim().length >= 3 && body.trim().length >= 10;
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (sendable) onOpen({ subject: subject.trim(), body: body.trim(), support_may_start: mayStart });
      }}
    >
      <p className="text-xs text-muted-foreground" role={drafting ? "status" : undefined}>
        {drafting
          ? t("turn.drafting")
          : drafted
            ? t("turn.drafted")
            : t("turn.draftManual")}
      </p>
      <label className="flex flex-col gap-1">
        <span className="text-xs font-medium">{t("turn.subject")}</span>
        <Input
          value={subject}
          maxLength={200}
          disabled={drafting}
          onChange={(e) => {
            edited.current = true;
            setSubject(e.target.value);
          }}
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs font-medium">{t("turn.details")}</span>
        <Textarea
          rows={5}
          value={body}
          maxLength={10000}
          disabled={drafting}
          onChange={(e) => {
            edited.current = true;
            setBody(e.target.value);
          }}
        />
      </label>
      {HIDDEN_DETAIL.test(`${subject} ${body}`) && (
        <p className="text-xs text-muted-foreground">
          {t("turn.hiddenDetail")}
        </p>
      )}
      {(draft.startable ?? []).map((id) => (
        <SupportMayStart
          key={id}
          serverId={id}
          checked={mayStart.includes(id)}
          onChange={(on) => setMayStart((ids) => (on ? [...ids, id] : ids.filter((i) => i !== id)))}
        />
      ))}
      <div>
        <Button size="sm" type="submit" disabled={busy || drafting || !sendable}>
          {label}
        </Button>
      </div>
    </form>
  );
}

/** Offers to open a ticket, as drafted or as the person changes it. */
function TicketOffer({
  turnId,
  draft,
  busy,
  error,
  onOpen,
}: {
  turnId: string;
  draft: AgentTicketDraftOut | null | undefined;
  busy: boolean;
  error: string | undefined;
  onOpen: (sent?: AgentTicketIn) => void;
}) {
  const { t } = useI18n();
  return (
    <div className="motion-surface-in flex flex-col gap-2 border-t border-border pt-3 text-sm">
      <p>{t("turn.offerPrompt")}</p>
      {error && (
        <p role="alert" className="text-danger">
          {error}
        </p>
      )}
      <TicketDraft turnId={turnId} draft={draft} busy={busy} label={t("turn.openTicket")} onOpen={onOpen} />
    </div>
  );
}
