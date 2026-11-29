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
  InboxOut,
  RatingOut,
  ReopenOut,
  RequesterTicketList,
  RequesterTicketOut,
  ResourcePickIn,
  ResourcePickOut,
  ServerDetailOut,
  ThreadCommentOut,
  UserOut,
} from "@/lib/types/generated";
import { accessTokenForRequest, refreshSession, type SessionUser } from "./session";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  // core-api's refusal code ({code, message, details}), when it sent one.
  code: string | null;
  constructor(status: number, message: string, code: string | null = null) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, options: RequestInit = {}, retried = false): Promise<T> {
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
    try {
      const body = await resp.json();
      if (typeof body.message === "string") detail = body.message;
      else if (typeof body.detail === "string") detail = body.detail;
      if (typeof body.code === "string") code = body.code;
    } catch {
      // not JSON: keep statusText
    }
    throw new ApiError(resp.status, detail, code);
  }
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

export type CurrentUser = SessionUser;

export const chatApi = {
  history: () => request<ChatTurnOut[]>("/api/chat/tickets"),
  endConversation: (id: string) =>
    request<void>(`/api/chat/conversations/${encodeURIComponent(id)}/end`, { method: "POST" }),
  turn: (publicId: string) => request<ChatTurnOut>(`/api/chat/tickets/${encodeURIComponent(publicId)}`),
  ask: (message: string, conversationId: string | null) =>
    request<ChatTurnOut>("/api/chat/ask", {
      method: "POST",
      body: JSON.stringify(conversationId ? { message, conversation_id: conversationId } : { message }),
    }),
  createTicket: (publicId: string) =>
    request<ChatTurnOut>(`/api/chat/tickets/${encodeURIComponent(publicId)}/create-ticket`, { method: "POST" }),
  clarify: (publicId: string, answer: string) =>
    request<ChatTurnOut>(`/api/chat/tickets/${encodeURIComponent(publicId)}/clarify`, {
      method: "POST",
      body: JSON.stringify({ answer }),
    }),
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
