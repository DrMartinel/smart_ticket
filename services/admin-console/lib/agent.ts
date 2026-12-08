"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import { OUTCOME_UNKNOWN_TEXT } from "./infra";
import type { AgentPageContext } from "./page-context";
import type {
  AgentActionOut,
  AgentConversationOut,
  AgentConversationSummaryOut,
  AgentTraceOut,
  AgentTurnOut,
} from "./types/generated";

const STORAGE_KEY = "st_console_agent_conv";

function readSavedId(): string | null {
  try {
    return window.sessionStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeSavedId(id: string | null): void {
  try {
    if (id) window.sessionStorage.setItem(STORAGE_KEY, id);
    else window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore storage access errors
  }
}

// How often an unfinished turn is checked.
const POLL_MS = 1500;
const UNFINISHED = new Set(["queued", "running"]);

function traceSignature(trace: AgentTraceOut | null | undefined): string {
  if (!trace) return "";
  return `${trace.summary}|${trace.steps
    .map((s) => `${s.seq}:${s.outcome}:${s.resource ?? ""}:${s.finding ?? ""}:${s.status_code ?? ""}`)
    .join(";")}`;
}

/** The header that applies an assistant's action with the person's own session (ADR-0046 §7–8). */
export const AGENT_ACTION_HEADER = "X-Agent-Action";

/** What each console tool is called on a receipt, a card or a draft banner. */
export const TOOL_LABEL: Record<string, string> = {
  take_ticket: "Take the ticket",
  add_comment: "Add a comment",
  claim_review_item: "Claim the review",
  draft_review_decision: "Review decision",
  draft_comment_decision: "Comment decision",
  draft_reassign: "Reassign",
  draft_priority: "Change priority",
  reboot_server: "Soft reboot",
  draft_hard_reboot: "Hard reboot",
  start_server: "Start the server",
  stop_server: "Stop the server",
  attach_volume: "Attach a volume",
  draft_detach_volume: "Detach a volume",
  draft_security_rule: "Change a security rule",
  move_ticket: "Move the ticket",
  set_ticket_fields: "Update ticket fields",
  recheck_ticket_cues: "Re-check diagnostic cues",
  draft_incident_link: "Link tickets to incident",
  draft_broadcast: "Draft incident broadcast",
  draft_kb_article: "Start KB draft",
  submit_kb_draft: "Submit KB draft for review",
  report_sla: "Read SLA report",
  report_team: "Read team report",
  report_csat: "Read CSAT report",
};

export const agentApi = {
  send: (message: string, conversationId: string | null, pageContext: AgentPageContext | null = null) =>
    api.post<AgentTurnOut>("/api/agent/turns", {
      message,
      surface: "console",
      ...(conversationId ? { conversation_id: conversationId } : {}),
      ...(pageContext ? { page_context: pageContext } : {}),
    }),
  turn: (id: string) => api.get<AgentTurnOut>(`/api/agent/turns/${encodeURIComponent(id)}`),
  conversations: () => api.get<AgentConversationSummaryOut[]>("/api/agent/conversations?surface=console"),
  conversation: (id: string) => api.get<AgentConversationOut>(`/api/agent/conversations/${encodeURIComponent(id)}`),
  deleteConversation: (id: string) => api.delete<void>(`/api/agent/conversations/${encodeURIComponent(id)}`),
  endConversation: (id: string) => api.post<void>(`/api/agent/conversations/${encodeURIComponent(id)}/end`),
  actions: (query: string) => api.get<AgentActionOut[]>(`/api/agent/actions?${query}`),
  dismiss: (id: string) => api.post<void>(`/api/agent/actions/${encodeURIComponent(id)}/dismiss`),
  /** Sends `body` (the stored payload unless edited) to the action's route with the person's session. */
  apply: <T>(action: AgentActionOut, body: unknown = action.arguments.payload) =>
    api.call<T>(action.method, action.path, body, { [AGENT_ACTION_HEADER]: action.action_id }),
};

export type AgentRow =
  | { kind: "ended"; key: string }
  | { kind: "sending"; key: string; text: string }
  | { kind: "failed"; key: string; text: string; error: string }
  | { kind: "server"; key: string; turn: AgentTurnOut };

/** What became of a confirmation the person answered, shown in place of its card. */
export type ActionResult = { label: string; tone: "ok" | "info" | "warn"; text: string };

// Mirror AgentTurnIn.message in core-api (apps/agent/request_schema.py).
export const AGENT_MESSAGE_MAX = 4_000;

// Refusals after which the action is no longer pending: its card gives way to the message.
const FINAL_REFUSALS: Record<string, string> = {
  agent_action_expired: "This has expired. Ask the assistant again if you still want it.",
  agent_action_not_pending: "This can no longer be applied. Ask the assistant again if you still want it.",
  not_pending: "This can no longer be applied. Ask the assistant again if you still want it.",
  infra_outcome_unknown: OUTCOME_UNKNOWN_TEXT,
};

function sendError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === "agent_off") return "The assistant is switched off.";
    if (err.code === "turn_running") return "The assistant is still working on your last message.";
    if (err.code === "permission_missing") return "The assistant needs ticket access you don't have.";
    if (err.status === 422) return `Messages are up to ${AGENT_MESSAGE_MAX.toLocaleString()} characters.`;
  }
  return "Couldn't send that. Try again.";
}

/** The console assistant's conversation: its turns, history, and the confirmations waiting on them. */
export function useAgentConversation(enabled: boolean, pageContext: AgentPageContext | null = null) {
  const [rows, setRows] = useState<AgentRow[]>([]);
  const [pending, setPending] = useState<AgentActionOut[]>([]);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [actionError, setActionError] = useState<Record<string, string>>({});
  const [results, setResults] = useState<Record<string, ActionResult>>({});
  const [history, setHistory] = useState<AgentConversationSummaryOut[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState(false);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [viewingEnded, setViewingEnded] = useState(false);
  // Counts finished polls.
  const [tick, setTick] = useState(0);
  const polling = useRef(false);
  const initialized = useRef(false);
  const conversationRef = useRef<string | null>(null);
  const pageContextRef = useRef<AgentPageContext | null>(pageContext);
  pageContextRef.current = pageContext;

  const replace = useCallback((key: string, next: AgentRow) => {
    setRows((prev) => prev.map((r) => (r.key === key ? next : r)));
  }, []);

  const loadPending = useCallback(() => {
    agentApi
      .actions("state=pending&kind=confirm")
      .then(setPending)
      .catch(() => undefined);
  }, []);

  const refreshHistory = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError(false);
    try {
      const list = await agentApi.conversations();
      setHistory(list);
      return list;
    } catch {
      setHistoryError(true);
      return null;
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  const openConversation = useCallback(
    async (id: string) => {
      try {
        const conv = await agentApi.conversation(id);
        conversationRef.current = conv.conversation_id;
        setCurrentId(conv.conversation_id);
        writeSavedId(conv.conversation_id);
        setViewingEnded(conv.state !== "active");
        setRows(conv.turns.map((turn) => ({ kind: "server", key: turn.turn_id, turn })));
        setResults({});
        setActionError({});
        if (conv.turns.some((t) => t.state === "awaiting_confirmation" || (t.pending_actions ?? 0) > 0)) {
          loadPending();
        }
        return true;
      } catch {
        return false;
      }
    },
    [loadPending],
  );

  useEffect(() => {
    if (!enabled || initialized.current) return;
    initialized.current = true;
    void (async () => {
      const list = await refreshHistory();
      if (!list || conversationRef.current !== null) return;
      const saved = readSavedId();
      const target =
        (saved && list.find((c) => c.conversation_id === saved)) ||
        list.find((c) => c.state === "active");
      if (target) {
        await openConversation(target.conversation_id);
      }
    })();
  }, [enabled, refreshHistory, openConversation]);

  useEffect(() => {
    if (!enabled) return;
    const waiting = rows.filter((r) => r.kind === "server" && UNFINISHED.has(r.turn.state));
    if (waiting.length === 0) return;
    const timer = window.setTimeout(async () => {
      if (polling.current) return;
      polling.current = true;
      for (const r of waiting) {
        if (r.kind !== "server") continue;
        try {
          const fresh = await agentApi.turn(r.turn.turn_id);
          if (fresh.state !== r.turn.state || traceSignature(fresh.trace) !== traceSignature(r.turn.trace)) {
            replace(r.key, { ...r, turn: fresh });
            if (fresh.state === "awaiting_confirmation") loadPending();
            if (!UNFINISHED.has(fresh.state)) void refreshHistory();
          }
        } catch {
          // the next tick tries again
        }
      }
      polling.current = false;
      setTick((n) => n + 1);
    }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [enabled, rows, replace, loadPending, refreshHistory, tick]);

  const send = useCallback(
    (text: string) => {
      const key = `local-${Date.now()}`;
      setRows((prev) => [...prev, { kind: "sending", key, text }]);
      const post = () => agentApi.send(text, conversationRef.current, pageContextRef.current);
      void post()
        .catch((err) => {
          if (!(err instanceof ApiError && err.code === "conversation_ended")) throw err;
          conversationRef.current = null;
          setCurrentId(null);
          writeSavedId(null);
          setViewingEnded(false);
          setRows((prev) => {
            const earlier = prev.filter((r) => r.key !== key);
            const mine = prev.filter((r) => r.key === key);
            return earlier.length > 0 ? [...earlier, { kind: "ended", key: `ended-${key}` }, ...mine] : mine;
          });
          return post();
        })
        .then((turn) => {
          conversationRef.current = turn.conversation_id;
          setCurrentId(turn.conversation_id);
          writeSavedId(turn.conversation_id);
          setViewingEnded(false);
          replace(key, { kind: "server", key, turn });
          void refreshHistory();
        })
        .catch((err) => replace(key, { kind: "failed", key, text, error: sendError(err) }));
    },
    [replace, refreshHistory],
  );

  const retry = useCallback(
    (key: string) => {
      const row = rows.find((r) => r.key === key);
      if (!row || row.kind !== "failed") return;
      setRows((prev) => prev.filter((r) => r.key !== key));
      send(row.text);
    },
    [rows, send],
  );

  /** Applies or cancels a confirmation; once it is no longer pending, its result replaces the card. */
  const resolve = useCallback(
    async (action: AgentActionOut, run: boolean) => {
      const id = action.action_id;
      setBusyAction(id);
      setActionError((prev) => ({ ...prev, [id]: "" }));
      try {
        await (run ? agentApi.apply(action) : agentApi.dismiss(id));
        setResults((prev) => ({
          ...prev,
          [id]: run
            ? { label: "Done", tone: "ok", text: "Applied." }
            : { label: "Cancelled", tone: "info", text: "Nothing was applied." },
        }));
        setPending((prev) => prev.filter((a) => a.action_id !== id));
      } catch (err) {
        let final = err instanceof ApiError && err.code ? FINAL_REFUSALS[err.code] : undefined;
        let label = err instanceof ApiError && err.code === "infra_outcome_unknown" ? "Not sure" : "Not applied";
        if (!(err instanceof ApiError)) {
          // No answer came back: the server's own list says whether the draft is still waiting.
          try {
            const list = await agentApi.actions("state=pending&kind=confirm");
            setPending(list);
            if (!list.some((a) => a.action_id === id)) {
              label = "Not sure";
              final = run
                ? "Couldn't tell whether that was applied. Check the ticket before trying again."
                : "Couldn't tell whether that was cancelled. It is no longer waiting for you.";
            }
          } catch {
            // the list is unreachable too: the card stays, with a retry
          }
          if (!final) {
            setActionError((prev) => ({ ...prev, [id]: "Couldn't reach the server. Try again." }));
            return;
          }
        }
        if (final) {
          setResults((prev) => ({ ...prev, [id]: { label, tone: "warn", text: final } }));
          setPending((prev) => prev.filter((a) => a.action_id !== id));
        } else {
          setActionError((prev) => ({
            ...prev,
            [id]: err instanceof ApiError ? err.message : "That didn't go through. Try again.",
          }));
          loadPending();
        }
      } finally {
        setBusyAction(null);
      }
    },
    [loadPending],
  );

  const startNew = useCallback(() => {
    conversationRef.current = null;
    setCurrentId(null);
    writeSavedId(null);
    setViewingEnded(false);
    setRows([]);
    setResults({});
    setActionError({});
  }, []);

  const removeConversation = useCallback(
    async (id: string): Promise<boolean> => {
      try {
        await agentApi.deleteConversation(id);
        setHistory((prev) => prev.filter((c) => c.conversation_id !== id));
        if (conversationRef.current === id) {
          startNew();
        }
        return true;
      } catch {
        return false;
      }
    },
    [startNew],
  );

  return {
    rows,
    pending,
    busyAction,
    actionError,
    results,
    history,
    historyLoading,
    historyError,
    currentId,
    viewingEnded,
    refreshHistory,
    openConversation,
    removeConversation,
    send,
    retry,
    confirm: (a: AgentActionOut) => resolve(a, true),
    dismiss: (a: AgentActionOut) => resolve(a, false),
    startNew,
    busy: rows.some((r) => r.kind === "sending" || (r.kind === "server" && UNFINISHED.has(r.turn.state))),
  };
}
