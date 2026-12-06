"use client";

/**
 * Thin fetch wrapper for core-api, the only backend the chat talks to
 * (sign-in is `session.ts`). It
 * never reaches ai-engine: what a requester sees is what core-api decided
 * to show them (`apps/chat`), never a model's raw output.
 */

import type {
  AgentActionOut,
  AgentConversationOut,
  AgentConversationSummaryOut,
  AgentSurface,
  AgentTicketIn,
  AgentTurnOut,
  ChatTurnOut,
  DepartmentTicketOut,
  HelpBoxIn,
  HelpBoxOut,
  InboxOut,
  InfraChangeOut,
  NetworkOut,
  RatingOut,
  ReopenOut,
  RequesterTicketList,
  RequesterTicketOut,
  ResourcePickIn,
  ResourcePickOut,
  ServerDetailOut,
  ServerOut,
  ThreadCommentOut,
  UserOut,
  VolumeOut,
} from "@/lib/types/generated";

/** A change a person may make to one of their servers, by its route's last segment. */
export type ServerAction = "reboot" | "start" | "stop";
import { accessTokenForRequest, refreshSession, type SessionUser } from "./session";
import { matchTourMock } from "./tour-mock";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  // core-api's refusal code ({code, message, details}), when it sent one.
  code: string | null;
  // The refusal's details, when it sent any.
  details: Record<string, unknown> | null;
  constructor(status: number, message: string, code: string | null = null, details: Record<string, unknown> | null = null) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function request<T>(path: string, options: RequestInit = {}, retried = false): Promise<T> {
  const mocked = matchTourMock((options.method ?? "GET").toUpperCase(), path, options.body);
  if (mocked.handled) return mocked.data as T;
  const token = await accessTokenForRequest();
  const headers = new Headers(options.headers);
  headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const resp = await fetch(`${API_BASE}${path}`, { ...options, headers });
  // An access token can expire or be revoked between the check and the call: refresh once.
  if (resp.status === 401 && !retried && (await refreshSession())) {
    return request<T>(path, options, true);
  }
  if (!resp.ok) {
    let detail = resp.statusText;
    let code: string | null = null;
    let details: Record<string, unknown> | null = null;
    try {
      const body = await resp.json();
      if (typeof body.message === "string") detail = body.message;
      else if (typeof body.detail === "string") detail = body.detail;
      if (typeof body.code === "string") code = body.code;
      if (body.details && typeof body.details === "object") details = body.details;
    } catch {
      // not JSON: keep statusText
    }
    throw new ApiError(resp.status, detail, code, details);
  }
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

export type CurrentUser = SessionUser;

export const chatApi = {
  turn: (publicId: string) => request<ChatTurnOut>(`/api/chat/tickets/${encodeURIComponent(publicId)}`),
};

/** The assistant (F15): a message, its turn, and the actions it left for the user to confirm. */
export const agentApi = {
  send: (message: string, conversationId: string | null, surface: AgentSurface = "chat") =>
    request<AgentTurnOut>("/api/agent/turns", {
      method: "POST",
      body: JSON.stringify({ message, surface, ...(conversationId ? { conversation_id: conversationId } : {}) }),
    }),
  turn: (id: string) => request<AgentTurnOut>(`/api/agent/turns/${encodeURIComponent(id)}`),
  /** Opens the ticket a turn offers, with the subject and body the person sent, or as offered;
   * asking again returns the same ticket. */
  openTicket: (id: string, sent?: AgentTicketIn) =>
    request<AgentTurnOut>(`/api/agent/turns/${encodeURIComponent(id)}/ticket`, {
      method: "POST",
      body: JSON.stringify(sent ?? {}),
    }),
  /** Drafts the ticket a turn offers when the turn wrote none; a failed draft leaves its message
   * on offer (ADR-0073). */
  draftTicket: (id: string) =>
    request<AgentTurnOut>(`/api/agent/turns/${encodeURIComponent(id)}/ticket-draft`, { method: "POST" }),
  conversations: () => request<AgentConversationSummaryOut[]>("/api/agent/conversations"),
  conversation: (id: string) => request<AgentConversationOut>(`/api/agent/conversations/${encodeURIComponent(id)}`),
  endConversation: (id: string) =>
    request<void>(`/api/agent/conversations/${encodeURIComponent(id)}/end`, { method: "POST" }),
  deleteConversation: (id: string) =>
    request<void>(`/api/agent/conversations/${encodeURIComponent(id)}`, { method: "DELETE" }),
  deleteConversations: (ids: string[]) =>
    request<{ deleted: number }>("/api/agent/conversations/delete", {
      method: "POST",
      body: JSON.stringify({ conversation_ids: ids }),
    }),
  pending: () => request<AgentActionOut[]>("/api/agent/actions?state=pending&kind=confirm"),
  dismiss: (id: string) => request<void>(`/api/agent/actions/${encodeURIComponent(id)}/dismiss`, { method: "POST" }),
  /** Sends the call the assistant proposed, unchanged, with the user's own session. */
  confirm: (action: AgentActionOut) =>
    request<unknown>(action.path, {
      method: action.method,
      headers: { "X-Agent-Action": action.action_id },
      ...("payload" in action.arguments ? { body: JSON.stringify(action.arguments.payload) } : {}),
    }),
};

/** The customer's own cloud resources (F17): one server, and the resource a pressed choice names. */
export const infraApi = {
  server: (id: string) => request<ServerDetailOut>(`/api/requester/infra/servers/${encodeURIComponent(id)}`),
  servers: () => request<ServerOut[]>("/api/requester/infra/servers"),
  volumes: () => request<VolumeOut[]>("/api/requester/infra/volumes"),
  networks: () => request<NetworkOut[]>("/api/requester/infra/networks"),
  /** Restarts, starts or stops one of the person's servers. */
  changeServer: (id: string, action: ServerAction) =>
    request<InfraChangeOut>(`/api/requester/infra/servers/${encodeURIComponent(id)}/${action}`, {
      method: "POST",
      body: action === "reboot" ? JSON.stringify({ type: "soft" }) : undefined,
    }),
  /** Files a ticket about one resource from the Help Box; resending one `request_id` files once. */
  help: (filing: HelpBoxIn) =>
    request<HelpBoxOut>("/api/requester/infra/help", { method: "POST", body: JSON.stringify(filing) }),
  /** Records a server, volume or network the person pressed on a choice card in `conversation_id`. */
  pick: (pick: ResourcePickIn) =>
    request<ResourcePickOut>("/api/requester/infra/picks", { method: "POST", body: JSON.stringify(pick) }),
};

export const notificationsApi = {
  unread: () => request<InboxOut>("/api/notifications?unread=true&limit=1"),
  recent: (limit = 10) => request<InboxOut>(`/api/notifications?limit=${limit}`),
  read: (id: string) => request<void>(`/api/notifications/${encodeURIComponent(id)}/read`, { method: "POST" }),
  readAll: () => request<void>("/api/notifications/read-all", { method: "POST" }),
};

const ticketPath = (publicId: string) => `/api/requester/tickets/${encodeURIComponent(publicId)}`;

/** The requester's own tickets, form and chat (F3). */
export const profileApi = {
  me: () => request<UserOut>("/api/accounts/me"),
};

export const requesterApi = {
  departmentTickets: (openOnly: boolean) =>
    request<DepartmentTicketOut[]>(`/api/requester/department-tickets?open_only=${openOnly}`),
  list: (before?: string) =>
    request<RequesterTicketList>(`/api/requester/tickets${before ? `?before=${encodeURIComponent(before)}` : ""}`),
  ticket: (publicId: string) => request<RequesterTicketOut>(ticketPath(publicId)),
  reply: (publicId: string, body: string) =>
    request<ThreadCommentOut>(`${ticketPath(publicId)}/replies`, { method: "POST", body: JSON.stringify({ body }) }),
  reopen: (publicId: string, reason: string) =>
    request<ReopenOut>(`${ticketPath(publicId)}/reopen`, { method: "POST", body: JSON.stringify({ reason }) }),
  rate: (publicId: string, score: number, comment: string) =>
    request<RatingOut>(`${ticketPath(publicId)}/rating`, {
      method: "PUT",
      body: JSON.stringify({ score, comment: comment.trim() || null }),
    }),
};
