"use client";

/**
 * Sandboxed mock data engine for IT Help (requester app) interactive Guides.
 *
 * Ensures every onboarding guide step works even for a brand-new employee with
 * zero tickets or notifications, and keeps all actions simulated in memory.
 */

import type { SessionUser } from "./session";
import type {
  AgentConversationSummaryOut,
  DepartmentTicketOut,
  InboxOut,
  RatingOut,
  ReopenOut,
  RequesterTicketList,
  RequesterTicketOut,
  RequesterTicketRow,
  ThreadCommentOut,
} from "./types/generated";

export const DEMO_IDS = {
  openTicket: "TKT-DEMO-301",
  resolvedTicket: "TKT-DEMO-302",
} as const;

export function isTourDemoPath(pathname: string): boolean {
  return /^\/tickets\/TKT-DEMO-/.test(pathname);
}

function isoOffset(minutesFromNow: number): string {
  return new Date(Date.now() + minutesFromNow * 60_000).toISOString();
}

interface ChatMockSession {
  userId: string;
  username: string;
  tourId: string;
  phase: string;
  tickets: Map<string, RequesterTicketOut>;
  inbox: InboxOut;
  conversations: AgentConversationSummaryOut[];
  departmentTickets: DepartmentTicketOut[];
}

let activeSession: ChatMockSession | null = null;

function buildOpenTicket(username: string): RequesterTicketOut {
  return {
    public_id: DEMO_IDS.openTicket,
    subject_masked: "Unable to connect to corporate VPN after password rotation",
    body_masked:
      "After updating my domain password this morning for [EMAIL_1], AWS Client VPN shows 'TLS handshake failed'. Could IT help check my profile?",
    source: "chat",
    status_label: "Waiting on requester",
    team: "network-ops",
    resolution_due_at: isoOffset(240),
    sla_paused: true,
    unread_comments: 1,
    created_at: isoOffset(-95),
    resolved_at: null,
    can_reopen_until: null,
    rating: null,
    rating_detail: null,
    pii_level: "routine",
    can_reply: true,
    can_rate: false,
    reopened_count: 0,
    reopened_from: null,
    incident: null,
    thread: [
      {
        id: "chat-cmt-1",
        author_kind: "requester",
        author: username,
        mine: true,
        state: "shown",
        body_masked: "I restarted the VPN client twice and the same TLS error appears right after MFA.",
        credential_masked: false,
        created_at: isoOffset(-80),
      },
      {
        id: "chat-cmt-2",
        author_kind: "staff",
        author: "nam.tech",
        mine: false,
        state: "shown",
        body_masked:
          "Hi! We refreshed your VPN certificate. Could you re-download the `.ovpn` profile from the portal and let us know if it connects?",
        credential_masked: false,
        created_at: isoOffset(-25),
      },
    ],
  };
}

function buildResolvedTicket(username: string, publicId: string = DEMO_IDS.resolvedTicket): RequesterTicketOut {
  return {
    public_id: publicId,
    subject_masked:
      publicId === DEMO_IDS.openTicket
        ? "Unable to connect to corporate VPN after password rotation"
        : "Set up virtual MFA authenticator for IAM login",
    body_masked:
      publicId === DEMO_IDS.openTicket
        ? "After updating my domain password this morning for [EMAIL_1], AWS Client VPN shows 'TLS handshake failed'. Could IT help check my profile?"
        : "I got a new phone and need to bind my authenticator app to my company IAM login.",
    source: "chat",
    status_label: "Resolved",
    team: "it-ops",
    resolution_due_at: null,
    sla_paused: false,
    unread_comments: 0,
    created_at: isoOffset(-1500),
    resolved_at: isoOffset(-60),
    can_reopen_until: isoOffset(6 * 24 * 60),
    rating: null,
    rating_detail: null,
    pii_level: "routine",
    can_reply: false,
    can_rate: true,
    reopened_count: 0,
    reopened_from: null,
    incident: null,
    thread: [
      {
        id: "chat-res-1",
        author_kind: "requester",
        author: username,
        mine: true,
        state: "shown",
        body_masked: "Re-imported the updated profile and tested the connection.",
        credential_masked: false,
        created_at: isoOffset(-90),
      },
      {
        id: "chat-res-2",
        author_kind: "staff",
        author: "nam.tech",
        mine: false,
        state: "shown",
        body_masked: "Glad it's working! Marking this request resolved — feel free to rate the help or reopen if anything comes back.",
        credential_masked: false,
        created_at: isoOffset(-60),
      },
    ],
  };
}

function buildSession(user: SessionUser, tourId: string, phase: string): ChatMockSession {
  const tickets = new Map<string, RequesterTicketOut>();
  tickets.set(
    DEMO_IDS.openTicket,
    phase === "resolved" ? buildResolvedTicket(user.username, DEMO_IDS.openTicket) : buildOpenTicket(user.username),
  );
  tickets.set(DEMO_IDS.resolvedTicket, buildResolvedTicket(user.username, DEMO_IDS.resolvedTicket));

  return {
    userId: user.id,
    username: user.username,
    tourId,
    phase,
    tickets,
    inbox: {
      unread: 1,
      poll_sec: 60,
      items: [
        {
          id: "chat-notif-1",
          event: "ticket.staff_replied",
          subject: `IT replied on ${DEMO_IDS.openTicket}`,
          body: "We refreshed your VPN certificate. Please try re-importing the profile.",
          link: `/tickets/${DEMO_IDS.openTicket}`,
          ticket: DEMO_IDS.openTicket,
          created_at: isoOffset(-25),
          read_at: null,
        },
      ],
    },
    conversations: [
      {
        conversation_id: "conv-demo-1",
        state: "active",
        end_reason: "",
        first_message: "How do I re-export my AWS Client VPN profile after changing my password?",
        turns: 2,
        last_activity_at: isoOffset(-20),
      },
      {
        conversation_id: "conv-demo-2",
        state: "ended",
        end_reason: "handed_off",
        first_message: "Check why server api-prod-01 is throwing 502 errors",
        turns: 3,
        last_activity_at: isoOffset(-300),
      },
    ],
    departmentTickets: [
      {
        public_id: "TKT-DEPT-401",
        subject_masked: "Unable to connect to corporate VPN after password rotation",
        requester: "minh.nguyen",
        requester_name: "Minh Nguyen",
        department: "Engineering",
        status_label: "In progress",
        team: "network-ops",
        created_at: isoOffset(-120),
        resolved_at: null,
      },
      {
        public_id: "TKT-DEPT-402",
        subject_masked: "Request staging database read-only role for analytics",
        requester: "hoa.pham",
        requester_name: "Hoa Pham",
        department: "Engineering / Data",
        status_label: "Waiting on requester",
        team: "it-ops",
        created_at: isoOffset(-420),
        resolved_at: null,
      },
      {
        public_id: "TKT-DEPT-403",
        subject_masked: "Configure virtual MFA device for new laptop",
        requester: "an.vo",
        requester_name: "An Vo",
        department: "Engineering",
        status_label: "Resolved",
        team: "it-ops",
        created_at: isoOffset(-2800),
        resolved_at: isoOffset(-1900),
      },
    ],
  };
}

export function syncTourMock(user: SessionUser | null, tourId: string | null, phase: string | null): void {
  if (!user || !tourId) {
    activeSession = null;
    return;
  }
  const nextPhase = phase ?? "default";
  if (activeSession && activeSession.userId === user.id && activeSession.tourId === tourId) {
    if (activeSession.phase !== nextPhase) {
      activeSession.phase = nextPhase;
      if (nextPhase === "open") {
        activeSession.tickets.set(DEMO_IDS.openTicket, buildOpenTicket(user.username));
      } else if (nextPhase === "resolved") {
        activeSession.tickets.set(DEMO_IDS.openTicket, buildResolvedTicket(user.username, DEMO_IDS.openTicket));
      }
    }
    return;
  }
  activeSession = buildSession(user, tourId, nextPhase);
}

function toRow(t: RequesterTicketOut): RequesterTicketRow {
  return {
    public_id: t.public_id,
    subject_masked: t.subject_masked,
    source: t.source,
    status_label: t.status_label,
    team: t.team,
    resolution_due_at: t.resolution_due_at,
    sla_paused: t.sla_paused,
    unread_comments: t.unread_comments,
    created_at: t.created_at,
    resolved_at: t.resolved_at,
    can_reopen_until: t.can_reopen_until,
    rating: t.rating,
    pii_level: t.pii_level,
  };
}

function parseBody(raw?: BodyInit | null): Record<string, unknown> {
  if (typeof raw !== "string" || !raw) return {};
  try {
    return JSON.parse(raw) as Record<string, unknown>;
  } catch {
    return {};
  }
}

function ok(data: unknown): { handled: true; data: unknown } {
  return { handled: true, data };
}

function clone<T>(value: T): T {
  return structuredClone(value);
}

export function matchTourMock(
  method: string,
  rawPath: string,
  rawBody?: BodyInit | null,
): { handled: true; data: unknown } | { handled: false } {
  const s = activeSession;
  if (!s) return { handled: false };

  const url = new URL(rawPath, "http://tour.local");
  const path = url.pathname;

  if (path.startsWith("/api/accounts/")) return { handled: false };

  const body = parseBody(rawBody);

  if (method === "GET") {
    if (path === "/api/requester/tickets") {
      const all = [...s.tickets.values()];
      const list: RequesterTicketList = {
        open: all.filter((t) => t.resolved_at === null).map(toRow),
        recent: all.filter((t) => t.resolved_at !== null).map(toRow),
        more_before: null,
      };
      return ok(clone(list));
    }

    const ticketMatch = path.match(/^\/api\/requester\/tickets\/([^/]+)$/);
    if (ticketMatch) {
      const id = decodeURIComponent(ticketMatch[1]);
      if (s.phase === "open") {
        return ok(clone(s.tickets.get(DEMO_IDS.openTicket)!));
      }
      if (s.phase === "resolved") {
        return ok(clone(s.tickets.get(DEMO_IDS.openTicket)!));
      }
      const ticket = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.openTicket)!;
      return ok(clone(ticket));
    }

    if (path === "/api/requester/department-tickets") {
      const openOnly = url.searchParams.get("open_only") !== "false";
      const rows = openOnly
        ? s.departmentTickets.filter((t) => t.resolved_at === null)
        : s.departmentTickets;
      return ok(clone(rows));
    }

    if (path === "/api/notifications") {
      return ok(clone(s.inbox));
    }

    if (path === "/api/agent/conversations") {
      return ok(clone(s.conversations));
    }

    if (path === "/api/agent/actions") {
      return ok([]);
    }

    return { handled: false };
  }

  // Simulated writes during guides — never reach core-api.
  const replyMatch = path.match(/^\/api\/requester\/tickets\/([^/]+)\/replies$/);
  if (method === "POST" && replyMatch) {
    const id = decodeURIComponent(replyMatch[1]);
    const ticket = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.openTicket)!;
    const comment: ThreadCommentOut = {
      id: `chat-cmt-${Date.now()}`,
      author_kind: "requester",
      author: s.username,
      mine: true,
      state: "shown",
      body_masked: String(body.body ?? ""),
      credential_masked: false,
      created_at: new Date().toISOString(),
    };
    ticket.thread.push(comment);
    ticket.sla_paused = false;
    ticket.status_label = "In progress";
    return ok(clone(comment));
  }

  const rateMatch = path.match(/^\/api\/requester\/tickets\/([^/]+)\/rating$/);
  if (method === "PUT" && rateMatch) {
    const id = decodeURIComponent(rateMatch[1]);
    const ticket = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.resolvedTicket)!;
    const now = new Date().toISOString();
    const rating: RatingOut = {
      score: Number(body.score ?? 5),
      comment_masked: body.comment ? String(body.comment) : null,
      resolution_seq: 1,
      rated_at: now,
      updated_at: now,
    };
    ticket.rating = rating.score;
    ticket.rating_detail = rating;
    return ok(clone(rating));
  }

  const reopenMatch = path.match(/^\/api\/requester\/tickets\/([^/]+)\/reopen$/);
  if (method === "POST" && reopenMatch) {
    const id = decodeURIComponent(reopenMatch[1]);
    const ticket = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.resolvedTicket)!;
    ticket.resolved_at = null;
    ticket.can_reply = true;
    ticket.status_label = "Open";
    ticket.reopened_count += 1;
    const res: ReopenOut = { reopened: true, new_ticket: null };
    return ok(res);
  }

  if (method === "POST" && path === "/api/notifications/read-all") {
    const now = new Date().toISOString();
    s.inbox.unread = 0;
    s.inbox.items = s.inbox.items.map((n) => ({ ...n, read_at: n.read_at ?? now }));
    return ok(undefined);
  }

  return ok({});
}
