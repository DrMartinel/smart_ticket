"use client";

/**
 * Sandboxed mock data engine for the interactive Guides feature.
 *
 * When a user runs any guide, this module intercepts core-api reads with realistic,
 * role-appropriate sample data so every step — including detail pages like "Work an
 * assigned ticket" when "Assigned to me" is empty — works reliably from day one.
 * Writes are simulated in memory and never reach core-api. Auth endpoints are never
 * intercepted.
 */

import type { CurrentUser } from "./auth";
import { forgetCategories } from "./categories";
import type { Catalog, Status, Transition, Workflow, WorkflowDetail } from "./lifecycle";
import type {
  AccessLogRowOut,
  AccountOut,
  AlertDetailOut,
  AlertOut,
  AlertRowOut,
  ArticleOut,
  AssignmentOut,
  AuthorityLogOut,
  AuthorityQueueItemOut,
  BreachOut,
  CalendarOut,
  CampaignDetailOut,
  CampaignOut,
  CategoryOut,
  CommentOut,
  ConditionCatalogOut,
  CsatReportOut,
  CurrentThresholdsOut,
  CustomerListingOut,
  DeliveryOut,
  DepartmentOut,
  DraftDiffOut,
  DraftOut,
  EventRuleRunOut,
  GapReportOut,
  HolidayOut,
  InboxOut,
  IncidentDetailOut,
  IncidentReportOut,
  IncidentRowOut,
  KbReportOut,
  LeaveOut,
  MatrixCellOut,
  MetricAnswerOut,
  MyAvailabilityOut,
  NetworkOut,
  NotificationReportOut,
  PermissionOut,
  PersonAccessOut,
  PolicyOut,
  PreferenceOut,
  ProjectOut,
  ReviewerReportOut,
  RoleOut,
  RolloutOut,
  RolloutReportOut,
  RunbookOut,
  RunbookReportOut,
  FixCountsOut,
  RunbookPanelOut,
  SecurityReportOut,
  ServerDetailOut,
  ServerOut,
  SlaBadgeOut,
  SlaReportOut,
  SlaTicketPageOut,
  StaffTicketBoard,
  StaffTicketDetail,
  StaffTicketPage,
  StaffTicketRow,
  SummaryOut,
  TeamDetailOut,
  TeamReportOut,
  TicketCuesOut,
  VolumeOut,
  WebhookOut,
  WorkflowTriggerPreviewOut,
  FlowDayOut,
  TeamLoadOut,
  TeamOut,
  TeamWorkloadOut,
  WorkloadRowOut,
  PlanCatalogOut,
  PlanLoopRunOut,
  PlanOut,
  PlanReadinessOut,
  PlanPreviewOut,
} from "./types/generated";

export const DEMO_IDS = {
  reviewTicket: "TKT-DEMO-101",
  reviewItem: "demo-review-101",
  workTicket: "TKT-DEMO-201",
  workTicket2: "TKT-DEMO-202",
  workRunbookItem: "demo-rb-item-201",
  teamUnassignedTicket: "TKT-DEMO-203",
  resolvedTicket: "TKT-DEMO-204",
  incident: "INC-DEMO-01",
  incident2: "INC-DEMO-02",
  draft: "demo-draft-01",
  draft2: "demo-draft-02",
  alert: "demo-alert-01",
  alert2: "demo-alert-02",
  workflow: "demo-wf-01",
  teamFallback: "demo-ops",
  calendar: "demo-cal-vn",
  project: "proj-demo-1",
  server: "demo-srv-01",
} as const;

const DEMO_PATH_PATTERNS = [
  /^\/tickets\/TKT-DEMO-/,
  /^\/incidents\/INC-DEMO-/,
  /^\/kb\/drafts\/demo-draft-/,
  /^\/security\/alerts\/demo-alert-/,
  /^\/admin\/settings\/workflows\/demo-wf-/,
  /^\/teams\/demo-ops(\/|$)/,
  /^\/infra\/servers\/demo-srv-/,
];

/** Whether `pathname` points at a synthetic guide record that won't exist in core-api after exit. */
export function isTourDemoPath(pathname: string): boolean {
  return DEMO_PATH_PATTERNS.some((re) => re.test(pathname));
}

function isoOffset(minutesFromNow: number): string {
  return new Date(Date.now() + minutesFromNow * 60_000).toISOString();
}

function dateOffset(daysFromNow: number): string {
  return new Date(Date.now() + daysFromNow * 86_400_000).toISOString().slice(0, 10);
}

function makeBadge(level: "ok" | "warned" | "breached", remainingMinutes: number, policy: string): SlaBadgeOut {
  const dueAt = isoOffset(remainingMinutes);
  const state = level === "breached" ? "breached" : level === "warned" ? "warned" : "running";
  return {
    kind: "resolution",
    level,
    remaining_minutes: remainingMinutes,
    due_at: dueAt,
    policy,
    calendar: "Vietnam Business Hours",
    clocks: [
      { kind: "response", state: "met", due_at: isoOffset(-30), met_at: isoOffset(-45), elapsed_minutes: 15, target_minutes: 60 },
      { kind: "resolution", state, due_at: dueAt, met_at: null, elapsed_minutes: 120, target_minutes: 240 },
    ],
  };
}

interface MockTicketEntry {
  detail: StaffTicketDetail;
  comments: CommentOut[];
  transfers: {
    id: string;
    trigger: string;
    state: string;
    failure_reason: string;
    before_status_name: string | null;
    after_status_name: string | null;
    actor_username: string | null;
    created_at: string;
  }[];
  cues: TicketCuesOut;
  reviewItem: {
    claimed_by: string | null;
    trust_signals: {
      retrieval: { rerank_top1: number; rerank_margin: number; docs_above_floor: number };
      policy: { pii_level: string; injection_detected: boolean; mass_incident: boolean };
      classification: { category_choice: string | null; category_confidence: number };
    };
    routing_decisions: {
      branch: string;
      reason_code: string;
      reason_detail: string;
      gate_failed: string | null;
      held_back: boolean;
    }[];
  } | null;
  runbookPanel: RunbookPanelOut | null;
}

interface MockSession {
  userId: string;
  username: string;
  teamSlug: string;
  tourId: string;
  phase: string;
  categories: CategoryOut[];
  workflow: WorkflowDetail;
  tickets: Map<string, MockTicketEntry>;
  breaches: BreachOut[];
  policies: PolicyOut[];
  calendars: CalendarOut[];
  holidays: HolidayOut[];
  incidents: Map<string, IncidentDetailOut>;
  articles: ArticleOut[];
  drafts: Map<string, { draft: DraftOut; diff: DraftDiffOut }>;
  gaps: GapReportOut;
  authorityQueue: AuthorityQueueItemOut[];
  authorityLog: AuthorityLogOut[];
  alerts: Map<string, AlertDetailOut>;
  accessLog: AccessLogRowOut[];
  teams: TeamDetailOut[];
  runbooks: RunbookOut[];
  planPhase: PlanPhase;
  /** When the sample plan's test was started; null before. */
  planRunAt: number | null;
  availability: MyAvailabilityOut;
  inbox: InboxOut;
  preferences: PreferenceOut[];
  matrix: MatrixCellOut[];
  deliveries: DeliveryOut[];
  webhooks: WebhookOut[];
  rollout: RolloutOut;
  thresholds: CurrentThresholdsOut;
  securitySummary: SummaryOut;
  projects: ProjectOut[];
  servers: ServerDetailOut[];
  volumes: VolumeOut[];
  networks: NetworkOut[];
  infraAlerts: AlertOut[];
  customers: CustomerListingOut;
  people: AccountOut[];
  departments: DepartmentOut[];
  deptGrants: AssignmentOut[];
  roles: RoleOut[];
  permissionsCatalog: PermissionOut[];
  campaigns: CampaignDetailOut[];
  myAccess: PersonAccessOut;
}

let activeSession: MockSession | null = null;

function primaryTeam(user: CurrentUser): string {
  return user.teams?.[0]?.team ?? DEMO_IDS.teamFallback;
}

function buildWorkflow(): WorkflowDetail {
  const wfId = DEMO_IDS.workflow;
  const statuses: Status[] = [
    {
      id: "st-new",
      workflow_id: wfId,
      key: "new",
      name: "New",
      color: "#6b665c",
      order: 0,
      coordinates: "60|120",
      kind: "backlog",
      is_pipeline: true,
      actions: [],
    },
    {
      id: "st-open",
      workflow_id: wfId,
      key: "open",
      name: "Open",
      color: "#2d4f78",
      order: 1,
      coordinates: "260|120",
      kind: "backlog",
      is_pipeline: false,
      actions: [],
    },
    {
      id: "st-in-progress",
      workflow_id: wfId,
      key: "in_progress",
      name: "In progress",
      color: "#0f6f7a",
      order: 2,
      coordinates: "500|120",
      kind: "active",
      is_pipeline: false,
      actions: [],
    },
    {
      id: "st-waiting",
      workflow_id: wfId,
      key: "waiting_on_requester",
      name: "Waiting on requester",
      color: "#85520b",
      order: 3,
      coordinates: "500|290",
      kind: "active",
      is_pipeline: false,
      actions: [
        {
          id: "act-on-waiting",
          action: "add_comment",
          params: {
            visibility: "public",
            body: "We need a bit more detail on {{ticket.id}} to continue. Reply anytime to resume work.",
          },
          position: "after",
          is_active: true,
        },
      ],
    },
    {
      id: "st-resolved",
      workflow_id: wfId,
      key: "resolved",
      name: "Resolved",
      color: "#2f6b45",
      order: 4,
      coordinates: "760|120",
      kind: "completed",
      is_pipeline: false,
      actions: [
        {
          id: "act-on-resolved",
          action: "send_email",
          params: {
            to: "{{ticket.reporterEmail}}",
            subject: "{{ticket.id}} resolved",
            body: "Resolved with summary: {{field.Resolution summary}}",
          },
          position: "after",
          is_active: true,
        },
      ],
    },
  ];
  const transitions: Transition[] = [
    {
      id: "tr-1",
      workflow_id: wfId,
      from_status_id: "st-open",
      to_status_id: "st-in-progress",
      name: "Start work",
      point_start: "3",
      point_end: "8",
      is_bidirectional: false,
      rules: [],
      actions: [],
    },
    {
      id: "tr-2",
      workflow_id: wfId,
      from_status_id: "st-in-progress",
      to_status_id: "st-waiting",
      name: "Ask requester",
      point_start: "5",
      point_end: "1",
      is_bidirectional: true,
      rules: [],
      actions: [],
    },
    {
      id: "tr-3",
      workflow_id: wfId,
      from_status_id: "st-in-progress",
      to_status_id: "st-resolved",
      name: "Resolve ticket",
      point_start: "3",
      point_end: "8",
      is_bidirectional: false,
      rules: [
        { id: "rule-1", field_id: "fld-1", rule: "required", params: {}, is_active: true },
        { id: "rule-2", field_id: "fld-2", rule: "required", params: {}, is_active: true },
      ],
      actions: [
        {
          id: "act-before-1",
          action: "trigger_n8n",
          params: {
            flow: "verify-closure-gate",
            payload: '{"ticket":"{{ticket.id}}","root_cause":"{{field.Root cause}}"}',
          },
          position: "before",
          is_active: true,
        },
        {
          id: "act-after-1",
          action: "send_email",
          params: {
            to: "{{ticket.reporterEmail}}",
            subject: "[{{ticket.id}}] Your request has been resolved",
            body: "Summary: {{field.Resolution summary}}",
          },
          position: "after",
          is_active: true,
        },
      ],
    },
    {
      id: "tr-4",
      workflow_id: wfId,
      from_status_id: "st-waiting",
      to_status_id: "st-resolved",
      name: "Resolve after reply",
      point_start: "3",
      point_end: "6",
      is_bidirectional: false,
      rules: [],
      actions: [],
    },
  ];
  return {
    id: wfId,
    name: "Standard IT Support (Sample)",
    description: "End-to-end IT support workflow with checks, blocking gate, multi-stage idle reminders, and field automation.",
    transition_policy: "strict",
    is_default: true,
    updated_at: isoOffset(-180),
    triggers: [
      {
        id: "trig-demo-1",
        workflow_id: wfId,
        category: "access",
        branch: "auto_route",
        priority: null,
        is_active: true,
        changed_by: "admin1",
        change_reason: "Route standard access tickets into the IT Support workflow",
        updated_at: isoOffset(-2400),
      },
    ],
    statuses,
    transitions,
    fields: [
      {
        id: "fld-1",
        workflow_id: wfId,
        name: "Resolution summary",
        field_type: "textarea",
        options: [],
        order: 1,
        rules: [{ rule: "min_length", params: { min: "10" }, is_active: true }],
        events: [],
      },
      {
        id: "fld-2",
        workflow_id: wfId,
        name: "Root cause",
        field_type: "select",
        options: ["Access / IAM", "VPN / Network", "Configuration", "User education"],
        order: 2,
        rules: [],
        events: [],
      },
      {
        id: "fld-3",
        workflow_id: wfId,
        name: "Needs vendor escalation",
        field_type: "checkbox",
        options: [],
        order: 3,
        rules: [],
        events: [
          {
            id: "fev-1",
            event: "on_equals",
            params: { value: "true" },
            is_active: true,
            actions: [
              { id: "feva-1", action: "set_priority", params: { priority: "P2" }, position: "after", is_active: true },
              {
                id: "feva-2",
                action: "add_comment",
                params: { visibility: "internal", body: "Flagged for vendor escalation on {{ticket.id}}." },
                position: "after",
                is_active: true,
              },
            ],
          },
        ],
      },
    ],
    event_rules: [
      {
        id: "er-demo-1",
        workflow_id: wfId,
        status_id: "st-waiting",
        status_key: "waiting_on_requester",
        status_name: "Waiting on requester",
        name: "Resume when requester replies",
        event: "ticket.requester_replied",
        conditions: [],
        actions: [
          {
            id: "era-1",
            action: "move_status",
            params: { status_key: "in_progress" },
            position: "after",
            is_active: true,
            sort_order: 1,
          },
        ],
        order: 1,
        is_active: true,
        changed_by: "admin1",
        change_reason: "Move tickets back to In progress as soon as the requester replies",
        created_at: isoOffset(-3600),
        updated_at: isoOffset(-3600),
      },
      {
        id: "er-demo-2",
        workflow_id: wfId,
        status_id: "st-waiting",
        status_key: "waiting_on_requester",
        status_name: "Waiting on requester",
        name: "1st idle reminder (day 1)",
        event: "ticket.idle",
        conditions: [{ path: "data.occurrence", op: "eq", value: 1 }],
        actions: [
          {
            id: "era-2",
            action: "add_comment",
            params: { visibility: "public", body: "Friendly reminder on {{ticket.id}} — let us know if you still need help." },
            position: "after",
            is_active: true,
            sort_order: 1,
          },
        ],
        order: 2,
        is_active: true,
        changed_by: "admin1",
        change_reason: "Send a polite follow-up after 1 business day idle",
        created_at: isoOffset(-3600),
        updated_at: isoOffset(-3600),
      },
      {
        id: "er-demo-3",
        workflow_id: wfId,
        status_id: "st-waiting",
        status_key: "waiting_on_requester",
        status_name: "Waiting on requester",
        name: "Auto-resolve after 3 idle days",
        event: "ticket.idle",
        conditions: [{ path: "data.occurrence", op: "gte", value: 3 }],
        actions: [
          {
            id: "era-3a",
            action: "set_field",
            params: { field: "Resolution summary", value: "Auto-closed after 3 business days without requester reply." },
            position: "after",
            is_active: true,
            sort_order: 1,
          },
          {
            id: "era-3b",
            action: "move_status",
            params: { status_key: "resolved" },
            position: "after",
            is_active: true,
            sort_order: 2,
          },
        ],
        order: 3,
        is_active: true,
        changed_by: "admin1",
        change_reason: "Close stale waiting tickets automatically after 3 reminders",
        created_at: isoOffset(-3600),
        updated_at: isoOffset(-3600),
      },
      {
        id: "er-demo-4",
        workflow_id: wfId,
        status_id: null,
        status_key: null,
        status_name: null,
        name: "Escalate breached P1",
        event: "sla.breached",
        conditions: [
          { path: "ticket.priority", op: "eq", value: "P1" },
          { path: "ticket.customer_tier", op: "in", value: ["business", "enterprise"] },
        ],
        actions: [
          {
            id: "era-4",
            action: "change_workflow",
            params: { workflow: "High Priority Escalation (Sample)" },
            position: "after",
            is_active: true,
            sort_order: 1,
          },
        ],
        order: 4,
        is_active: true,
        changed_by: "admin1",
        change_reason: "Hand off breached P1 enterprise/business tickets to High Priority Escalation",
        created_at: isoOffset(-3600),
        updated_at: isoOffset(-3600),
      },
    ],
    idle_timers: [
      {
        id: "it-demo-1",
        workflow_id: wfId,
        status_key: "waiting_on_requester",
        business_minutes: 480,
        repeat: true,
        is_active: true,
        changed_by: "admin1",
        change_reason: "Emit ticket.idle every business day while waiting on requester",
        updated_at: isoOffset(-3600),
      },
    ],
  };
}

/** The runbook report for a window of `days`. */
function buildRunbookReport(days: number): RunbookReportOut {
  const counts = (by_hand: number, by_staff: number, by_itself: number, failed: number): FixCountsOut => ({
    runs: by_staff + by_itself,
    by_staff,
    by_itself,
    worked: by_staff + by_itself - failed,
    failed,
    by_hand,
  });
  return {
    days,
    total: counts(9, 14, 6, 2),
    previous: counts(15, 11, 0, 2),
    by_day: Array.from({ length: days }, (_, n) => {
      const ago = days - 1 - n;
      const day = isoOffset(-ago * 1440).slice(0, 10);
      return { day, by_hand: ago < 27 && ago % 3 === 0 ? 1 : 0, by_staff: ago < 28 && ago % 2 === 0 ? 1 : 0, by_itself: ago < 6 ? 1 : 0 };
    }),
    rows: [
      { code: "RB-UNLOCK-ACCOUNT", counts: counts(0, 14, 0, 1), hand_tracked: false, last_run_at: isoOffset(-180) },
      { code: "RB-RESET-VPN-MFA", counts: counts(0, 0, 0, 0), hand_tracked: false, last_run_at: null },
      { code: "RB-START-SERVER", counts: counts(9, 0, 6, 1), hand_tracked: true, last_run_at: isoOffset(-45) },
    ],
    waiting: [],
  };
}

function buildRunbooks(): RunbookOut[] {
  return [
    {
      code: "RB-UNLOCK-ACCOUNT",
      title: "Unlock locked Keycloak account",
      executor: "keycloak",
      config: { action: "unlock_account" },
      required_fields: ["target_username"],
      run_fields: ["target_username"],
      target_rule: "reporter",
      risk: "low",
      is_active: true,
      runnable: true,
      approved_by: "manager1",
      approved_at: isoOffset(-1440),
      pending_change: null,
      drafted_by: null,
      drafted_at: null,
    },
    {
      code: "RB-RESET-VPN-MFA",
      title: "Reset Client VPN MFA enrollment",
      executor: "n8n",
      config: { webhook: "vpn-mfa-reset" },
      required_fields: ["target_username", "reason"],
      run_fields: ["target_username", "reason"],
      target_rule: "reporter",
      risk: "high",
      is_active: false,
      runnable: false,
      approved_by: null,
      approved_at: null,
      pending_change: null,
      drafted_by: "admin1",
      drafted_at: isoOffset(-720),
    },
    {
      code: "RB-START-SERVER",
      title: "Start a stopped server",
      executor: "mock",
      config: {},
      required_fields: ["server_id"],
      run_fields: ["server_id"],
      target_rule: "reporter",
      risk: "low",
      is_active: true,
      runnable: true,
      approved_by: "manager1",
      approved_at: isoOffset(-1440),
      pending_change: null,
      drafted_by: null,
      drafted_at: null,
    },
  ];
}

function buildTickets(user: CurrentUser, teamSlug: string, runbooks: RunbookOut[], phase: string): Map<string, MockTicketEntry> {
  const map = new Map<string, MockTicketEntry>();
  const reviewClaimed = phase === "claimed";

  // 1. Review queue sample ticket (used in `start` and `review` guides)
  const reviewDetail: StaffTicketDetail = {
    public_id: DEMO_IDS.reviewTicket,
    subject_masked: "Unable to connect to corporate VPN after password rotation ([EMAIL_1])",
    body_masked:
      "Hi IT team,\n\nAfter updating my domain password this morning for [EMAIL_1], AWS Client VPN keeps rejecting my certificate with 'TLS handshake failed'.\n\nI already restarted the VPN client twice. Could you check whether my VPN profile needs to be re-issued?",
    status: { key: "open", name: "Open", color: "#2d4f78", kind: "backlog", is_completed: false },
    category: "network",
    assigned_team: teamSlug,
    assignee: null,
    reporter: "minh.nguyen",
    source: "chat",
    pii_level: "sensitive",
    pii_placeholders: [{ placeholder: "[EMAIL_1]", level: "sensitive" }],
    created_at: isoOffset(-38),
    sla_due_at: isoOffset(180),
    priority: "P2",
    sla: makeBadge("ok", 180, "Network P2"),
    review: {
      id: DEMO_IDS.reviewItem,
      queue: "low_confidence",
      priority: 2,
      may_decide: true,
      state: reviewClaimed ? "claimed" : "pending",
    },
    reviews: [
      {
        id: DEMO_IDS.reviewItem,
        queue: "low_confidence",
        priority: 2,
        may_decide: true,
        state: reviewClaimed ? "claimed" : "pending",
      },
    ],
    stage: "review",
    may_take: true,
    version: 2,
    proposed_handoff_summary:
      "Requester cannot connect to AWS Client VPN after rotating password; error is TLS handshake failed. Likely requires re-exporting client config or checking mutual auth certificate.",
    reporter_person: { username: "minh.nguyen", email: "minh.nguyen@company.example" },
    resolved_at: null,
    reopened_count: 0,
    routing: [
      {
        branch: "auto_route",
        reason_code: "insufficient_context",
        reason_detail: "The AI said the ticket did not give it enough to suggest an action.",
        held_back: false,
        decided_at: isoOffset(-37),
      },
    ],
    ai: {
      proposed_intent: "insufficient_context",
      category: "network",
      category_confidence: 0.89,
      degraded_reason: null,
      injection_detected: false,
    },
    customer: { name: "Acme Cloud Corp", tier: "business" },
    customer_lookup: "found",
    agent_handoff_reason: "agent_needs_staff",
  };

  map.set(DEMO_IDS.reviewTicket, {
    detail: reviewDetail,
    comments: [
      {
        id: "cmt-101-1",
        author: "minh.nguyen",
        author_kind: "requester",
        visibility: "public",
        body_masked: "Attached screenshot shows 'TLS handshake failed' right after MFA prompt for [EMAIL_1].",
        pii_level: "sensitive",
        hidden_for_review: false,
        discarded: false,
        created_at: isoOffset(-35),
        review_item: null,
      },
    ],
    transfers: [
      {
        id: "xf-101-1",
        trigger: "system",
        state: "completed",
        failure_reason: "",
        before_status_name: "New",
        after_status_name: "Open",
        actor_username: null,
        created_at: isoOffset(-37),
      },
    ],
    cues: { runs: [] },
    reviewItem: {
      claimed_by: reviewClaimed ? user.id : null,
      trust_signals: {
        retrieval: { rerank_top1: 0.68, rerank_margin: 0.09, docs_above_floor: 2 },
        policy: { pii_level: "sensitive", injection_detected: false, mass_incident: false },
        classification: { category_choice: "network", category_confidence: 0.89 },
      },
      routing_decisions: [
        {
          branch: "auto_route",
          reason_code: "insufficient_context",
          reason_detail: "The AI said the ticket did not give it enough to suggest an action.",
          gate_failed: null,
          held_back: false,
        },
      ],
    },
    runbookPanel: null,
  });

  // 2. Assigned-to-me primary sample ticket (used in `work` — "Xử lý phiếu được giao"!)
  const workDetail: StaffTicketDetail = {
    public_id: DEMO_IDS.workTicket,
    subject_masked: "Account locked after 5 failed SSO attempts — need unlock",
    body_masked:
      "Hello IT,\n\nMy SSO account ([EMAIL_1]) was locked after I typed an old password on my laptop. I have an urgent release call in 30 minutes.\n\nPlease unlock my account so I can sign in again.",
    status: { key: "in_progress", name: "In progress", color: "#0f6f7a", kind: "active", is_completed: false },
    category: "access",
    assigned_team: teamSlug,
    assignee: user.username,
    reporter: "linh.tran",
    source: "chat",
    pii_level: "routine",
    pii_placeholders: [{ placeholder: "[EMAIL_1]", level: "routine" }],
    created_at: isoOffset(-55),
    sla_due_at: isoOffset(95),
    priority: "P2",
    sla: makeBadge("warned", 95, "Access P2"),
    review: null,
    reviews: [
      {
        id: DEMO_IDS.workRunbookItem,
        queue: "runbook_approval",
        priority: 2,
        may_decide: true,
        state: "approved",
      },
    ],
    stage: "work",
    version: 4,
    proposed_handoff_summary:
      "Requester's Keycloak SSO account is locked after failed sign-in attempts. Runbook RB-UNLOCK-ACCOUNT is approved and ready to execute.",
    reporter_person: { username: "linh.tran", email: "linh.tran@company.example" },
    resolved_at: null,
    reopened_count: 0,
    routing: [
      {
        branch: "hitl",
        reason_code: "all_checks_passed",
        reason_detail: "Runbook proposals always require human approval before execution.",
        held_back: false,
        decided_at: isoOffset(-54),
      },
    ],
    ai: {
      proposed_intent: "runbook",
      category: "access",
      category_confidence: 0.96,
      degraded_reason: null,
      injection_detected: false,
    },
    customer: { name: "Acme Cloud Corp", tier: "business" },
    customer_lookup: "found",
  };

  map.set(DEMO_IDS.workTicket, {
    detail: workDetail,
    comments: [
      {
        id: "cmt-201-1",
        author: "linh.tran",
        author_kind: "requester",
        visibility: "public",
        body_masked: "I confirmed my password manager now has the updated password, just need the lock cleared.",
        pii_level: "routine",
        hidden_for_review: false,
        discarded: false,
        created_at: isoOffset(-48),
        review_item: null,
      },
      {
        id: "cmt-201-2",
        author: user.username,
        author_kind: "staff",
        visibility: "internal",
        body_masked: "Verified requester identity in directory; ready to run RB-UNLOCK-ACCOUNT.",
        pii_level: "routine",
        hidden_for_review: false,
        discarded: false,
        created_at: isoOffset(-20),
        review_item: null,
      },
    ],
    transfers: [
      {
        id: "xf-201-1",
        trigger: "system",
        state: "completed",
        failure_reason: "",
        before_status_name: "New",
        after_status_name: "Open",
        actor_username: null,
        created_at: isoOffset(-54),
      },
      {
        id: "xf-201-2",
        trigger: "manual",
        state: "completed",
        failure_reason: "",
        before_status_name: "Open",
        after_status_name: "In progress",
        actor_username: user.username,
        created_at: isoOffset(-30),
      },
    ],
    cues: {
      runs: [
        {
          id: "cue-run-201",
          outcome: "done",
          started_at: isoOffset(-53),
          finished_at: isoOffset(-53),
          window_start: isoOffset(-113),
          window_end: isoOffset(-53),
          at_report: false,
          started_by: null,
          overview: [],
          resources: [
            {
              kind: "server",
              resource_id: DEMO_IDS.server,
              project_id: DEMO_IDS.project,
              name: "api-prod-01",
              source: "named",
              token: "api-prod-01",
              cues: [
                {
                  template: "server_state",
                  status: "ok",
                  summary: "Server api-prod-01 is ACTIVE on compute-02; CPU 28%, memory 61%.",
                  evidence: {},
                  link: null,
                },
              ],
            },
          ],
        },
      ],
    },
    reviewItem: null,
    runbookPanel: {
      runbook_id: runbooks[0].code,
      draft_payload: { target_username: "linh.tran" },
      runbook: runbooks[0],
      approved: true,
      review_state: "resolved",
      review_decision: "approve",
      executions: [],
    },
  });

  // 3. Second assigned-to-me ticket (keeps list & board populated)
  const work2Detail: StaffTicketDetail = {
    public_id: DEMO_IDS.workTicket2,
    subject_masked: "Request read-only IAM role for staging S3 bucket",
    body_masked: "Need read-only access to the staging-analytics bucket for Q4 reporting.",
    status: { key: "waiting_on_requester", name: "Waiting on requester", color: "#85520b", kind: "active", is_completed: false },
    category: "access",
    assigned_team: teamSlug,
    assignee: user.username,
    reporter: "hoa.pham",
    source: "form",
    pii_level: "routine",
    pii_placeholders: [],
    created_at: isoOffset(-190),
    sla_due_at: isoOffset(300),
    priority: "P3",
    sla: makeBadge("ok", 300, "Standard P3"),
    review: null,
    reviews: [],
    stage: "work",
    version: 3,
    reporter_person: { username: "hoa.pham", email: "hoa.pham@company.example" },
    resolved_at: null,
    reopened_count: 0,
    routing: [
      {
        branch: "auto_route",
        reason_code: "all_checks_passed",
        reason_detail: "Routed automatically to owning team.",
        held_back: false,
        decided_at: isoOffset(-189),
      },
    ],
    ai: {
      proposed_intent: "no_runbook",
      category: "access",
      category_confidence: 0.93,
      degraded_reason: null,
      injection_detected: false,
    },
    customer: null,
    customer_lookup: "none",
  };
  map.set(DEMO_IDS.workTicket2, {
    detail: work2Detail,
    comments: [
      {
        id: "cmt-202-1",
        author: user.username,
        author_kind: "staff",
        visibility: "public",
        body_masked: "Could you confirm your team lead's approval for staging-analytics read access?",
        pii_level: "routine",
        hidden_for_review: false,
        discarded: false,
        created_at: isoOffset(-120),
        review_item: null,
      },
    ],
    transfers: [],
    cues: { runs: [] },
    reviewItem: null,
    runbookPanel: null,
  });

  // 4. Unassigned ticket in team queue (for `teams` and `board`)
  const unassignedDetail: StaffTicketDetail = {
    public_id: DEMO_IDS.teamUnassignedTicket,
    subject_masked: "EC2 staging instance unreachable over SSH port 22",
    body_masked: "Our staging app server stopped responding on SSH after a security group edit.",
    status: { key: "open", name: "Open", color: "#2d4f78", kind: "backlog", is_completed: false },
    category: "compute",
    assigned_team: teamSlug,
    assignee: null,
    reporter: "tuan.le",
    source: "chat",
    pii_level: "routine",
    pii_placeholders: [],
    created_at: isoOffset(-24),
    sla_due_at: isoOffset(-12),
    priority: "P1",
    sla: makeBadge("breached", -12, "Critical P1"),
    review: null,
    reviews: [],
    stage: "work",
    version: 1,
    reporter_person: { username: "tuan.le", email: "tuan.le@company.example" },
    resolved_at: null,
    reopened_count: 0,
    routing: [
      {
        branch: "auto_route",
        reason_code: "all_checks_passed",
        reason_detail: "Routed automatically to team queue.",
        held_back: false,
        decided_at: isoOffset(-23),
      },
    ],
    ai: {
      proposed_intent: "no_runbook",
      category: "compute",
      category_confidence: 0.91,
      degraded_reason: null,
      injection_detected: false,
    },
    customer: { name: "Acme Cloud Corp", tier: "enterprise" },
    customer_lookup: "found",
  };
  map.set(DEMO_IDS.teamUnassignedTicket, {
    detail: unassignedDetail,
    comments: [],
    transfers: [],
    cues: { runs: [] },
    reviewItem: null,
    runbookPanel: null,
  });

  // 5. Resolved ticket (for `board` Resolved column and `resolved` list)
  const resolvedDetail: StaffTicketDetail = {
    public_id: DEMO_IDS.resolvedTicket,
    subject_masked: "Configure MFA device for new developer account",
    body_masked: "Need instructions to bind TOTP authenticator for my IAM login.",
    status: { key: "resolved", name: "Resolved", color: "#2f6b45", kind: "completed", is_completed: true },
    category: "access",
    assigned_team: teamSlug,
    assignee: user.username,
    reporter: "an.vo",
    source: "chat",
    pii_level: "routine",
    pii_placeholders: [],
    created_at: isoOffset(-600),
    sla_due_at: isoOffset(-200),
    priority: "P3",
    sla: makeBadge("ok", 120, "Standard P3"),
    review: null,
    reviews: [],
    stage: "resolve",
    version: 5,
    reporter_person: { username: "an.vo", email: "an.vo@company.example" },
    resolved_at: isoOffset(-300),
    reopened_count: 0,
    routing: [],
    ai: null,
    customer: null,
    customer_lookup: "none",
  };
  map.set(DEMO_IDS.resolvedTicket, {
    detail: resolvedDetail,
    comments: [],
    transfers: [],
    cues: { runs: [] },
    reviewItem: null,
    runbookPanel: null,
  });

  return map;
}

function buildIncidents(username: string, phase: string): Map<string, IncidentDetailOut> {
  const confirmed = phase === "confirmed";
  const map = new Map<string, IncidentDetailOut>();

  map.set(DEMO_IDS.incident, {
    public_id: DEMO_IDS.incident,
    title: confirmed ? "Corporate VPN gateway TLS handshake failures" : "Proposed: Corporate VPN gateway TLS handshake failures",
    status: confirmed ? "confirmed" : "proposed",
    stage: confirmed ? "investigating" : "investigating",
    category: "network",
    service: "vpn-gateway-ap",
    ticket_count: 4,
    detected_by: "detector",
    eta: confirmed ? isoOffset(90) : null,
    eta_unknown: false,
    target_resolve_at: confirmed ? isoOffset(120) : null,
    target_breached: false,
    created_at: isoOffset(-32),
    confirmed_at: confirmed ? isoOffset(-20) : null,
    resolved_at: null,
    detector: { count: 4, window_minutes: 15, baseline: 0.4, sigma: 3.8, min_count: 3 },
    confirmed_by: confirmed ? username : null,
    resolved_by: null,
    resolution_note_masked: "",
    dismiss_reason: "",
    requesters: 4,
    links: [
      {
        ticket: DEMO_IDS.reviewTicket,
        subject_masked: "Unable to connect to corporate VPN after password rotation",
        requester: "minh.nguyen",
        status: "open",
        assigned_to: username,
        linked_by: "detector",
        linked_at: isoOffset(-31),
        similarity: 0.91,
        clock_state: confirmed ? "paused" : "running",
      },
      {
        ticket: "TKT-DEMO-105",
        subject_masked: "Client VPN hangs on TLS handshake in HCM office",
        requester: "khoa.do",
        status: "open",
        assigned_to: null,
        linked_by: "detector",
        linked_at: isoOffset(-29),
        similarity: 0.89,
        clock_state: confirmed ? "paused" : "running",
      },
    ],
    broadcasts: confirmed
      ? [
          {
            id: "bc-demo-1",
            stage: "investigating",
            body_vi_masked: "Đội hạ tầng đang kiểm tra lỗi bắt tay TLS trên cổng VPN khu vực AP.",
            body_en_masked: "Infrastructure is investigating TLS handshake errors on the AP VPN gateway.",
            eta: isoOffset(90),
            eta_unknown: false,
            sent_by: username,
            sent_at: isoOffset(-18),
            delivery: { requesters: 4, in_app_delivered: 4, email_delivered: 4, email_failed: 0 },
          },
        ]
      : [],
  });

  map.set(DEMO_IDS.incident2, {
    public_id: DEMO_IDS.incident2,
    title: "SSO login latency spike",
    status: "confirmed",
    stage: "monitoring",
    category: "access",
    service: "keycloak-sso",
    ticket_count: 3,
    detected_by: "manual",
    eta: null,
    eta_unknown: true,
    target_resolve_at: isoOffset(150),
    target_breached: false,
    created_at: isoOffset(-110),
    confirmed_at: isoOffset(-105),
    resolved_at: null,
    detector: {},
    confirmed_by: "manager1",
    resolved_by: null,
    resolution_note_masked: "",
    dismiss_reason: "",
    requesters: 3,
    links: [],
    broadcasts: [],
  });

  return map;
}

function buildArticles(): ArticleOut[] {
  return [
    {
      id: "art-demo-1",
      slug: "client-vpn.troubleshooting-tls",
      title: "Troubleshooting Client VPN TLS handshake errors",
      category: "network",
      source_url: "https://docs.example.internal/vpn/tls",
      auto_reply_allowed: true,
      risk_tier: "low",
      approved_by: "manager1",
      is_active: true,
      version: 3,
    },
    {
      id: "art-demo-2",
      slug: "iam.virtual-mfa-setup",
      title: "Setting up a virtual MFA device for IAM login",
      category: "access",
      source_url: "https://docs.example.internal/iam/mfa",
      auto_reply_allowed: true,
      risk_tier: "low",
      approved_by: "manager1",
      is_active: true,
      version: 2,
    },
    {
      id: "art-demo-3",
      slug: "ec2.ssh-key-recovery",
      title: "Recovering SSH access to a Linux EC2 instance",
      category: "compute",
      source_url: "https://docs.example.internal/ec2/ssh-recovery",
      auto_reply_allowed: false,
      risk_tier: "high",
      approved_by: null,
      is_active: true,
      version: 1,
    },
  ];
}

function buildDrafts(user: CurrentUser, articles: ArticleOut[], phase: string): Map<string, { draft: DraftOut; diff: DraftDiffOut }> {
  const reviewerMode = phase === "reviewer";
  const map = new Map<string, { draft: DraftOut; diff: DraftDiffOut }>();

  const primaryDraft: DraftOut = {
    id: DEMO_IDS.draft,
    kind: "edit",
    slug: articles[0].slug,
    title: articles[0].title,
    body:
      "## Symptoms\n\nUsers see `TLS handshake failed` after rotating their domain password.\n\n## Resolution\n\n1. Re-export the Client VPN `.ovpn` profile from the self-service portal.\n2. Re-import the profile into AWS Client VPN.\n3. Sign in with your updated password and MFA code.",
    category: "network",
    proposed_risk_tier: "low",
    change_note: "Added step to re-export .ovpn profile after password rotation.",
    state: reviewerMode ? "in_review" : "draft",
    base_version: 3,
    author: reviewerMode ? { id: "demo-editor-2", username: "lan.editor" } : { id: user.id, username: user.username },
    reviewer: null,
    review_comment: "",
    gap_cluster_id: null,
    article: articles[0],
    authority_pending: false,
    authority_reason: "",
    created_at: isoOffset(-180),
    updated_at: isoOffset(-15),
    published_at: null,
  };

  const primaryDiff: DraftDiffOut = {
    title_diff: [` ${articles[0].title}`],
    body_diff: [
      " ## Resolution",
      "-1. Restart the Client VPN app.",
      "+1. Re-export the Client VPN `.ovpn` profile from the self-service portal.",
      "+2. Re-import the profile into AWS Client VPN.",
    ],
    chunks_preview: [
      {
        section_title: "Symptoms",
        content: "Users see TLS handshake failed after rotating their domain password.",
      },
      {
        section_title: "Resolution",
        content: "Re-export the Client VPN .ovpn profile, re-import it, and sign in with your updated password and MFA code.",
      },
    ],
  };

  map.set(DEMO_IDS.draft, { draft: primaryDraft, diff: primaryDiff });

  const secondDraft: DraftOut = {
    id: DEMO_IDS.draft2,
    kind: "create",
    slug: "vpn.split-tunnel-routing",
    title: "Troubleshooting split-tunnel VPN routes on macOS",
    body: "## Overview\n\nVerify corporate CIDR routes are active when split-tunnel is enabled.",
    category: "network",
    proposed_risk_tier: "low",
    change_note: "Created from weekly KB gap cluster.",
    state: "in_review",
    base_version: null,
    author: { id: "demo-editor-2", username: "lan.editor" },
    reviewer: null,
    review_comment: "",
    gap_cluster_id: "gap-demo-1",
    article: null,
    authority_pending: false,
    authority_reason: "",
    created_at: isoOffset(-420),
    updated_at: isoOffset(-45),
    published_at: null,
  };
  map.set(DEMO_IDS.draft2, {
    draft: secondDraft,
    diff: {
      title_diff: [`+${secondDraft.title}`],
      body_diff: ["+## Overview", "+Verify corporate CIDR routes are active when split-tunnel is enabled."],
      chunks_preview: [{ section_title: "Overview", content: "Verify corporate CIDR routes are active when split-tunnel is enabled." }],
    },
  });

  return map;
}

function buildAlerts(): Map<string, AlertDetailOut> {
  const map = new Map<string, AlertDetailOut>();
  map.set(DEMO_IDS.alert, {
    id: DEMO_IDS.alert,
    kind: "pii_critical",
    severity: "critical",
    state: "new",
    ticket: {
      public_id: "TKT-DEMO-901",
      subject_masked: "Unable to push to private registry with [API_KEY_1]",
      body_masked: "My deploy script fails when using token [API_KEY_1]. Please help verify permissions.",
      status: "blocked",
      pii_level: "critical",
      reporter: "minh.nguyen",
    },
    subject_user: "minh.nguyen",
    first_seen_at: isoOffset(-18),
    last_seen_at: isoOffset(-18),
    count: 1,
    detail: "Critical credential pattern detected in ticket submission; ticket automatically blocked pending security triage.",
    ack_due_at: isoOffset(42),
    overdue: false,
    acknowledged_at: null,
    assignee: null,
    resolution: null,
    events: [
      { kind: "raised", actor: null, note_masked: "API key detected and masked inline", at: isoOffset(-18) },
    ],
    sessions: [
      {
        client: "chat-web",
        ip_address: "10.24.8.41",
        user_agent: "Mozilla/5.0",
        created_at: isoOffset(-120),
        expires_at: isoOffset(360),
      },
    ],
    recent_activity: [
      { event: "ticket_submitted", occurred_at: isoOffset(-18), ticket_id: "TKT-DEMO-901" },
      { event: "session_started", occurred_at: isoOffset(-120), ticket_id: null },
    ],
    duplicate_of: null,
    requester_notified_at: null,
    can_release: true,
    can_notify_requester: true,
  });

  map.set(DEMO_IDS.alert2, {
    id: DEMO_IDS.alert2,
    kind: "injection_detected",
    severity: "high",
    state: "acknowledged",
    ticket: {
      public_id: "TKT-DEMO-902",
      subject_masked: "Suspicious prompt override text in ticket body",
      body_masked: "Ticket flagged by prompt-injection screen and routed for security review.",
      status: "blocked",
      pii_level: "routine",
      reporter: "guest.user",
    },
    subject_user: "guest.user",
    first_seen_at: isoOffset(-95),
    last_seen_at: isoOffset(-95),
    count: 2,
    detail: "Prompt injection heuristic triggered twice within 60 minutes.",
    ack_due_at: isoOffset(145),
    overdue: false,
    acknowledged_at: isoOffset(-70),
    assignee: "sec1",
    resolution: null,
    events: [
      { kind: "raised", actor: null, note_masked: "", at: isoOffset(-95) },
      { kind: "acknowledged", actor: "sec1", note_masked: "", at: isoOffset(-70) },
    ],
    sessions: [],
    recent_activity: [],
    duplicate_of: null,
    requester_notified_at: null,
    can_release: true,
    can_notify_requester: false,
  });

  return map;
}

const PLAN_PHASES = ["draft", "watching", "ready", "live", "stopped"] as const;
type PlanPhase = (typeof PLAN_PHASES)[number];

const planPhaseOf = (phase: string): PlanPhase => PLAN_PHASES.find((p) => `plan-${p}` === phase) ?? "draft";

/** One sample plan at a point in its life. */
function buildPlans(phase: PlanPhase, username: string): PlanOut[] {
  const day = -1440;
  const watched = phase === "watching" ? 5 : 15;
  const tested = phase !== "draft";
  const score = { true_fires: 12, false_fires: 0, misses: 3 };
  return [
    {
      code: "start_stopped_server",
      version: 1,
      goal: "server_running",
      runbook: "RB-START-SERVER",
      context: [{ belief: "context.health.concern", op: "eq", value: "none" }],
      covered: tested ? { "context.health.concern": ["none"] } : {},
      state: phase === "draft" ? "draft" : phase === "live" ? "live" : phase === "stopped" ? "retired" : "shadow",
      reason: "Sample",
      drafted_by: username,
      loop_run: null,
      approved_by: tested ? username : null,
      approved_at: tested ? isoOffset(watched * day) : null,
      shadow_started_at: tested ? isoOffset(watched * day) : null,
      shadow_ends_at: tested ? isoOffset((watched - 14) * day) : null,
      made_live_by: phase === "live" ? username : null,
      made_live_at: phase === "live" ? isoOffset(2 * day) : null,
      retired_at: phase === "stopped" ? isoOffset(0) : null,
      created_at: isoOffset((watched + 1) * day),
      evaluations: tested
        ? ["validation", "holdout"].map((split) => ({
            split,
            score,
            impacts: [],
            passed: true,
            problems: [],
            created_at: isoOffset(watched * day),
          }))
        : [],
      record: tested && phase !== "live" ? { right: phase === "ready" ? 21 : 8, wrong_tickets: [], needed: 20 } : null,
      blockers: phase === "watching" ? ["shadow_days", "few_matches"] : [],
      picks:
        phase === "watching" || phase === "ready"
          ? [
              { ticket: "TKT-2026-000412", resource_id: "sample-1", resource_name: "web-01", created_at: isoOffset(-90), staff: "waiting" },
              { ticket: "TKT-2026-000398", resource_id: "sample-2", resource_name: "batch-02", created_at: isoOffset(-1500), staff: "same" },
            ]
          : [],
      cannot_act: "",
      results: phase === "live" ? { started: 6, worked: 5, needs_person: 1, running: 0 } : null,
      paused_at: null,
      test_outcome: tested ? "passed" : "none",
      runbook_on: true,
    },
  ];
}

const SAMPLE_RUN_MS = 4_000;

/** The sample plan's test: at work for a moment, then done with nothing better to suggest. */
function buildPlanRun(startedAt: number, username: string): PlanLoopRunOut {
  const done = Date.now() - startedAt > SAMPLE_RUN_MS;
  const score = { true_fires: 6, false_fires: 0, misses: 1 };
  const context = [{ belief: "context.health.concern", op: "eq", value: "none" }];
  return {
    id: "sample-run",
    code: "start_stopped_server",
    goal: "server_running",
    runbook: "RB-START-SERVER",
    state: done ? "done" : "running",
    stop: done ? "no_gain" : "",
    dataset_counts: {},
    rounds: [{ round: 0, context, train: score, validation: score }],
    best_context: done ? context : null,
    result_version: null,
    base_version: 1,
    yours: { right: 12, wrong: 0, missed: 2 },
    suggested: null,
    added: [],
    removed: [],
    choice: "",
    attempt: 1,
    max_attempts: 3,
    error: "",
    requested_by: username,
    created_at: new Date(startedAt).toISOString(),
    finished_at: done ? new Date(startedAt + SAMPLE_RUN_MS).toISOString() : null,
    late: false,
  };
}

const PLAN_READINESS: PlanReadinessOut[] = [
  {
    goal: "server_running",
    runbook: "RB-START-SERVER",
    tickets: 120,
    right: 12,
    right_needed: 5,
    wrong: 14,
    wrong_needed: 10,
    can_test: true,
    can_suggest: true,
    runs: 31,
    runs_needed: 25,
    can_draft: false,
  },
];

const PLAN_CATALOG: PlanCatalogOut = {
  goals: ["server_running"],
  beliefs: [
    {
      name: "context.health.concern",
      kind: "enum",
      values: ["none", "warn", "danger"],
      ops: ["eq", "ne"],
      meaning: "",
      unit: "",
    },
    { name: "context.changes.concern", kind: "enum", values: ["none", "warn", "danger"], ops: ["eq", "ne"], meaning: "", unit: "" },
    { name: "server.cpu.peak", kind: "number", values: [], ops: ["gte", "lte"], meaning: "", unit: "ratio" },
  ],
  bounds: { no_error_lines: 0 },
  max_predicates: 8,
  automation_on: true,
  runbooks: ["RB-START-SERVER"],
};

function buildSession(user: CurrentUser, tourId: string, phase: string): MockSession {
  const teamSlug = primaryTeam(user);
  const runbooks = buildRunbooks();
  const workflow = buildWorkflow();
  const articles = buildArticles();
  const tickets = buildTickets(user, teamSlug, runbooks, phase);

  const userTeams: TeamDetailOut[] = (user.teams ?? []).map((t) => ({
    slug: t.team,
    name: t.team === DEMO_IDS.teamFallback ? "IT Operations" : t.team.replace(/[-_]/g, " "),
    categories: ["access", "network", "compute"],
    strategy: "least_loaded",
    max_open_per_member: 10,
    is_fallback: true,
    is_active: true,
    members_count: 3,
    leads: t.role === "lead" ? [user.username] : ["lead1"],
    members: [
      { username: user.username, role: t.role, is_available: true },
      { username: "nam.tech", role: "member", is_available: true },
      { username: "ha.tech", role: "member", is_available: false },
    ],
  }));

  if (!userTeams.some((t) => t.slug === teamSlug)) {
    userTeams.unshift({
      slug: teamSlug,
      name: "IT Operations (Sample)",
      categories: ["access", "network", "compute"],
      strategy: "least_loaded",
      max_open_per_member: 10,
      is_fallback: true,
      is_active: true,
      members_count: 3,
      leads: ["lead1"],
      members: [
        { username: user.username, role: "member", is_available: true },
        { username: "nam.tech", role: "member", is_available: true },
        { username: "ha.tech", role: "member", is_available: false },
      ],
    });
  }

  const calendars: CalendarOut[] = [
    {
      id: DEMO_IDS.calendar,
      name: "Vietnam Business Hours",
      timezone: "Asia/Ho_Chi_Minh",
      working_hours: {
        mon: [["08:00", "17:30"]],
        tue: [["08:00", "17:30"]],
        wed: [["08:00", "17:30"]],
        thu: [["08:00", "17:30"]],
        fri: [["08:00", "17:30"]],
        sat: [],
        sun: [],
      },
      is_default: true,
      holidays_count: 2,
    },
  ];

  const holidays: HolidayOut[] = [
    { id: "hol-1", date: dateOffset(30), name: "National Day (Sample)" },
    { id: "hol-2", date: dateOffset(60), name: "New Year's Day (Sample)" },
  ];

  return {
    userId: user.id,
    username: user.username,
    teamSlug,
    tourId,
    phase,
    categories: [
      { slug: "access", name: "Access & Identity", description: "IAM, SSO, MFA, account unlocks", is_active: true, is_security: false, is_routable: true, sort_order: 1, version: 1 },
      { slug: "network", name: "Network & VPN", description: "Client VPN, VPC, DNS, connectivity", is_active: true, is_security: false, is_routable: true, sort_order: 2, version: 1 },
      { slug: "compute", name: "Compute & Servers", description: "EC2, instances, volumes, SSH", is_active: true, is_security: false, is_routable: true, sort_order: 3, version: 1 },
      { slug: "security", name: "Security", description: "Leaked credentials, suspicious activity", is_active: true, is_security: true, is_routable: false, sort_order: 4, version: 1 },
    ],
    workflow,
    tickets,
    breaches: [
      {
        ticket: DEMO_IDS.teamUnassignedTicket,
        subject: "EC2 staging instance unreachable over SSH port 22",
        team: teamSlug,
        assignee: null,
        priority: "P1",
        kind: "resolution",
        state: "breached",
        due_at: isoOffset(-12),
        breached_at: isoOffset(-12),
        warned_at: isoOffset(-45),
        sla: makeBadge("breached", -12, "Critical P1"),
      },
      {
        ticket: DEMO_IDS.workTicket,
        subject: "Account locked after 5 failed SSO attempts — need unlock",
        team: teamSlug,
        assignee: user.username,
        priority: "P2",
        kind: "resolution",
        state: "warned",
        due_at: isoOffset(95),
        breached_at: null,
        warned_at: isoOffset(-5),
        sla: makeBadge("warned", 95, "Access P2"),
      },
    ],
    policies: [
      {
        id: "pol-1",
        name: "Critical P1 (24×7)",
        order: 10,
        category: null,
        priority: "P1",
        response_minutes: 30,
        resolution_minutes: 240,
        calendar: "Vietnam Business Hours",
        is_24x7: true,
        state: "active",
        replaces: null,
        created_by: "manager1",
        approved_by: "manager1",
        approved_at: isoOffset(-10000),
      },
      {
        id: "pol-2",
        name: "Default Standard P3",
        order: 100,
        category: null,
        priority: "P3",
        response_minutes: 240,
        resolution_minutes: 1710,
        calendar: "Vietnam Business Hours",
        is_24x7: false,
        state: "active",
        replaces: null,
        created_by: "manager1",
        approved_by: "manager1",
        approved_at: isoOffset(-10000),
      },
      {
        id: "pol-3",
        name: "Network P2 Draft",
        order: 25,
        category: "network",
        priority: "P2",
        response_minutes: 60,
        resolution_minutes: 480,
        calendar: "Vietnam Business Hours",
        is_24x7: false,
        state: "draft",
        replaces: null,
        created_by: user.username,
        approved_by: null,
        approved_at: null,
      },
    ],
    calendars,
    holidays,
    incidents: buildIncidents(user.username, phase),
    articles,
    drafts: buildDrafts(user, articles, phase),
    gaps: {
      id: "gap-report-demo",
      window_start: dateOffset(-7),
      window_end: dateOffset(0),
      tickets_considered: 28,
      clusters: [
        {
          id: "gap-demo-1",
          label: "gap",
          size: 5,
          tickets: [
            { public_id: "TKT-DEMO-401", subject_masked: "Split-tunnel VPN drops internal DNS on macOS Sequoia" },
            { public_id: "TKT-DEMO-402", subject_masked: "Internal domains fail to resolve when VPN is active" },
          ],
          nearest_slug: articles[0].slug,
          nearest_title: articles[0].title,
          nearest_similarity: 0.61,
          state: "open",
          dismiss_reason: "",
          dismissed_until: null,
          draft_id: null,
        },
      ],
    },
    authorityQueue: [
      {
        article: { ...articles[0], auto_reply_allowed: false },
        reason: "edited",
        draft_id: DEMO_IDS.draft,
        proposed_risk_tier: "low",
        change_note: "Added .ovpn re-export steps after password rotation.",
        published_at: isoOffset(-90),
        published_by: "lan.editor",
        title_diff: [` ${articles[0].title}`],
        body_diff: [
          " ## Resolution",
          "-1. Restart the Client VPN app.",
          "+1. Re-export the Client VPN `.ovpn` profile from the self-service portal.",
        ],
      },
      {
        article: articles[2],
        reason: "new",
        draft_id: null,
        proposed_risk_tier: "high",
        change_note: "New high-risk guide for SSH key recovery.",
        published_at: isoOffset(-300),
        published_by: "lan.editor",
        title_diff: [`+${articles[2].title}`],
        body_diff: ["+## Recovery", "+Attach root volume to a rescue instance and update authorized_keys."],
      },
    ],
    authorityLog: [
      {
        id: "alog-1",
        slug: articles[1].slug,
        field: "auto_reply_allowed",
        old_value: "false",
        new_value: "true",
        actor: "manager1",
        reason: "Reviewed step-by-step MFA guide; safe for automatic answers.",
        changed_at: isoOffset(-2880),
      },
    ],
    alerts: buildAlerts(),
    accessLog: [
      {
        id: "pii-log-1",
        accessed_at: isoOffset(-65),
        actor: user.username,
        ticket: DEMO_IDS.workTicket,
        placeholder: "[EMAIL_1]",
        level: "routine",
        reason_code: "verification",
        reason: "Confirm requester account before running unlock runbook",
        review_item: null,
        outcome: "revealed",
      },
    ],
    teams: userTeams,
    runbooks,
    planPhase: planPhaseOf(phase),
    planRunAt: null,
    availability: {
      memberships: userTeams.slice(0, 1).map((t) => ({
        team: t.slug,
        team_name: t.name,
        role: t.leads.includes(user.username) ? "lead" : "member",
        is_available: true,
      })),
      leaves: [
        {
          id: "leave-demo-1",
          user: user.username,
          starts_on: dateOffset(14),
          ends_on: dateOffset(16),
          note: "Annual leave (sample)",
        },
      ],
    },
    inbox: {
      unread: 2,
      poll_sec: 60,
      items: [
        {
          id: "notif-demo-1",
          event: "ticket.assigned",
          subject: `${DEMO_IDS.workTicket} assigned to you`,
          body: "Account locked after 5 failed SSO attempts — need unlock",
          link: `/tickets/${DEMO_IDS.workTicket}`,
          ticket: DEMO_IDS.workTicket,
          created_at: isoOffset(-25),
          read_at: null,
        },
        {
          id: "notif-demo-2",
          event: "sla.warned",
          subject: `SLA at risk on ${DEMO_IDS.workTicket}`,
          body: "Resolution clock reached 75% of target.",
          link: `/tickets/${DEMO_IDS.workTicket}`,
          ticket: DEMO_IDS.workTicket,
          created_at: isoOffset(-5),
          read_at: null,
        },
      ],
    },
    preferences: [
      { event: "ticket.assigned", label: "Ticket assigned to you", channel: "in_app", enabled: true, default_on: true, mandatory: true, via: ["assignee"] },
      { event: "ticket.assigned", label: "Ticket assigned to you", channel: "email", enabled: true, default_on: true, mandatory: false, via: ["assignee"] },
      { event: "sla.warned", label: "SLA at risk", channel: "in_app", enabled: true, default_on: true, mandatory: false, via: ["assignee"] },
      { event: "sla.warned", label: "SLA at risk", channel: "email", enabled: false, default_on: false, mandatory: false, via: ["assignee"] },
    ],
    matrix: [
      { event: "ticket.assigned", label: "Ticket assigned", owner: "tickets", active: true, recipient_kind: "assignee", channel: "in_app", default_on: true, mandatory: true, updated_by: "admin1", updated_at: isoOffset(-4000) },
      { event: "sla.breached", label: "SLA breached", owner: "sla", active: true, recipient_kind: "team_lead", channel: "email", default_on: true, mandatory: true, updated_by: "admin1", updated_at: isoOffset(-4000) },
    ],
    deliveries: [
      {
        id: "deliv-1",
        event: "ticket.assigned",
        channel: "email",
        recipient: `${user.username}@company.example`,
        ticket: DEMO_IDS.workTicket,
        state: "delivered",
        attempts: 1,
        last_error: "",
        created_at: isoOffset(-25),
        last_attempt_at: isoOffset(-25),
        next_attempt_at: null,
        delivered_at: isoOffset(-25),
      },
      {
        id: "deliv-2",
        event: "sla.warned",
        channel: "webhook",
        recipient: "https://ops-hooks.company.example/sla",
        ticket: DEMO_IDS.teamUnassignedTicket,
        state: "failed",
        attempts: 3,
        last_error: "503 Service Unavailable (sample)",
        created_at: isoOffset(-45),
        last_attempt_at: isoOffset(-10),
        next_attempt_at: null,
        delivered_at: null,
      },
    ],
    webhooks: [
      {
        id: "wh-demo-1",
        name: "Ops Pager Bridge (Sample)",
        url: "https://ops-hooks.company.example/sla",
        events: ["sla.breached", "incident.confirmed"],
        is_active: true,
        created_by: "admin1",
        created_at: isoOffset(-5000),
      },
    ],
    rollout: {
      thresholds: "v1.4.0-demo",
      flags: [
        {
          branch: "auto_route",
          state: "on",
          live: true,
          changed_by: "manager1",
          changed_at: isoOffset(-2000),
          reason: "Holdout reroute rate met target.",
          gates: [
            { metric: "reroute_rate", comparator: "<", threshold: 0.15, window_days: 14, phase: "P3", value: 0.06, met: true },
          ],
          agreement: 0.94,
          agreement_decided: 42,
        },
      ],
      gates: [
        { id: "gate-1", branch: "auto_route", phase: "P3", metric: "reroute_rate", comparator: "<", threshold: 0.15, window_days: 14 },
      ],
    },
    thresholds: {
      version: "v1.4.0-demo",
      sha256: "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      yaml: "version: v1.4.0-demo\nclassification:\n  min_confidence: 0.70\nretrieval:\n  min_rerank_confidence: 0.65\n",
    },
    securitySummary: {
      days: 30,
      cells: [
        { kind: "pii_critical", state: "new", count: 1 },
        { kind: "injection_detected", state: "acknowledged", count: 2 },
        { kind: "reveal_rate_limited", state: "closed", count: 1 },
      ],
    },
    projects: [
      { id: DEMO_IDS.project, name: "Acme Production", domain_id: "dom-acme" },
      { id: "proj-demo-2", name: "Beta Staging", domain_id: "dom-beta" },
    ],
    servers: [
      {
        id: DEMO_IDS.server,
        name: "api-prod-01",
        project_id: DEMO_IDS.project,
        status: "ACTIVE",
        task_state: null,
        host: "compute-az1-03",
        flavor: "m2.xlarge",
        vcpus: 4,
        ram_mb: 16384,
        addresses: [
          { network: "prod-private", ip: "10.20.4.18", mac: "fa:16:3e:4a:10:01" },
          { network: "floating", ip: "203.0.113.42", mac: "fa:16:3e:4a:10:02" },
        ],
        volume_ids: ["vol-demo-01"],
        security_groups: ["default", "web-https"],
        description: "Primary API node for Acme Cloud production traffic.",
        metadata: { env: "production", tier: "api" },
        created: isoOffset(-43200),
        updated: isoOffset(-180),
        attachments: [{ volume_id: "vol-demo-01", server_id: DEMO_IDS.server, device: "/dev/vdb" }],
      },
      {
        id: "demo-srv-02",
        name: "db-prod-01",
        project_id: DEMO_IDS.project,
        status: "ACTIVE",
        task_state: null,
        host: "compute-az1-04",
        flavor: "m2.2xlarge",
        vcpus: 8,
        ram_mb: 32768,
        addresses: [{ network: "prod-private", ip: "10.20.4.25", mac: "fa:16:3e:4a:20:01" }],
        volume_ids: ["vol-demo-02"],
        security_groups: ["default", "postgres-internal"],
        description: "Primary PostgreSQL database instance.",
        metadata: { env: "production", tier: "database" },
        created: isoOffset(-86400),
        updated: isoOffset(-600),
        attachments: [{ volume_id: "vol-demo-02", server_id: "demo-srv-02", device: "/dev/vdb" }],
      },
    ],
    volumes: [
      {
        id: "vol-demo-01",
        name: "api-prod-data",
        project_id: DEMO_IDS.project,
        status: "in-use",
        size_gb: 200,
        volume_type: "ssd-nvme",
        attachments: [{ volume_id: "vol-demo-01", server_id: DEMO_IDS.server, device: "/dev/vdb" }],
        description: "Application logs & cache volume",
        metadata: { backup: "daily" },
        created: isoOffset(-43000),
      },
      {
        id: "vol-demo-02",
        name: "db-prod-pgdata",
        project_id: DEMO_IDS.project,
        status: "in-use",
        size_gb: 1000,
        volume_type: "ssd-nvme",
        attachments: [{ volume_id: "vol-demo-02", server_id: "demo-srv-02", device: "/dev/vdb" }],
        description: "PostgreSQL data directory",
        metadata: { backup: "hourly" },
        created: isoOffset(-86000),
      },
    ],
    networks: [
      {
        id: "net-demo-01",
        name: "prod-private",
        project_id: DEMO_IDS.project,
        status: "ACTIVE",
        description: "Private tenant VPC network (10.20.4.0/24)",
      },
    ],
    infraAlerts: [
      {
        name: "HighServerCPU",
        fingerprint: "fp-demo-cpu-01",
        state: "firing",
        severity: "warning",
        project_id: DEMO_IDS.project,
        labels: { alertname: "HighServerCPU", server_id: DEMO_IDS.server, severity: "warning" },
        summary: "CPU utilization above 80% for 10m on api-prod-01",
        description: "Sustained CPU load detected on api-prod-01 in Acme Production.",
        starts_at: isoOffset(-15),
        resource_kind: "server",
        resource_id: DEMO_IDS.server,
      },
    ],
    customers: {
      customers: [
        {
          id: "cust-demo-1",
          name: "Acme Cloud Corp",
          keystone_domain_id: "dom-acme",
          tier: "enterprise",
          created_at: isoOffset(-20000),
          created_by: "manager1",
          updated_at: isoOffset(-1500),
        },
        {
          id: "cust-demo-2",
          name: "Beta Labs",
          keystone_domain_id: "dom-beta",
          tier: "business",
          created_at: isoOffset(-12000),
          created_by: "manager1",
          updated_at: isoOffset(-3000),
        },
      ],
      unclaimed_domains: [{ id: "dom-sandbox", name: "Sandbox Partner Domain" }],
      domains_unavailable: false,
    },
    people: [
      {
        username: user.username,
        name: user.name || user.username,
        email: `${user.username}@company.example`,
        role: user.role,
        capabilities: user.capabilities ?? [],
        teams: (user.teams ?? []).map((t) => ({ team: t.team, role: t.role })),
        auth_source: "keycloak",
        is_active: true,
        is_break_glass: false,
        last_login: isoOffset(-5),
        status: "active",
        department: { code: "OPS", name: "IT Operations" },
        line_manager: "manager1",
        job_title: "Support Specialist",
      },
      {
        username: "manager1",
        name: "Minh Quan",
        email: "manager1@company.example",
        role: "manager",
        capabilities: ["workflow_admin", "kb_editor", "incident_manager"],
        teams: [{ team: teamSlug, role: "lead" }],
        auth_source: "keycloak",
        is_active: true,
        is_break_glass: false,
        last_login: isoOffset(-45),
        status: "active",
        department: { code: "OPS", name: "IT Operations" },
        line_manager: null,
        job_title: "Head of IT Operations",
      },
      {
        username: "nam.tech",
        name: "Nam Tran",
        email: "nam.tech@company.example",
        role: "technician",
        capabilities: ["kb_editor"],
        teams: [{ team: teamSlug, role: "member" }],
        auth_source: "keycloak",
        is_active: true,
        is_break_glass: false,
        last_login: isoOffset(-120),
        status: "active",
        department: { code: "ENG", name: "Engineering" },
        line_manager: "manager1",
        job_title: "Systems Engineer",
      },
    ],
    departments: [
      {
        code: "OPS",
        name: "IT Operations",
        parent: null,
        head: "manager1",
        cost_centre: "CC-100",
        is_default: false,
        archived_at: null,
        people: 8,
      },
      {
        code: "OPS-CLOUD",
        name: "Cloud Platform",
        parent: "OPS",
        head: user.username,
        cost_centre: "CC-105",
        is_default: false,
        archived_at: null,
        people: 4,
      },
      {
        code: "ENG",
        name: "Engineering",
        parent: null,
        head: "nam.tech",
        cost_centre: "CC-200",
        is_default: true,
        archived_at: null,
        people: 24,
      },
    ],
    deptGrants: [
      {
        id: "asgn-demo-1",
        user: "nam.tech",
        role: "urn:smart-ticket:role:custom:kb-reviewer",
        role_name: "KB Reviewer",
        scope_kind: "department",
        scope: "OPS",
        source: "delegated",
        granted_by: "manager1",
        reason: "Temporary review coverage for Q4 KB updates",
        starts_at: isoOffset(-10000),
        ends_at: isoOffset(43200),
        ended_at: null,
        ended_reason: "",
        needs_review: false,
        review_due_at: null,
        reviewed_at: null,
        active: true,
      },
    ],
    roles: [
      {
        urn: "urn:smart-ticket:role:system:technician",
        name: "Technician",
        description: "Works tickets, KB drafts, and assigned team queues.",
        is_system: true,
        delegable: false,
        created_at: isoOffset(-100000),
        retired_at: null,
        permissions: ["urn:smart-ticket:perm:tickets:read", "urn:smart-ticket:perm:tickets:comment", "urn:smart-ticket:perm:tickets:take"],
        scopes: ["global"],
        holders: 6,
      },
      {
        urn: "urn:smart-ticket:role:system:manager",
        name: "Manager",
        description: "Runs teams, governance, rollout, and access administration.",
        is_system: true,
        delegable: false,
        created_at: isoOffset(-100000),
        retired_at: null,
        permissions: ["urn:smart-ticket:perm:tickets:read", "urn:smart-ticket:perm:access:grant", "urn:smart-ticket:perm:rollout:flag:on"],
        scopes: ["global"],
        holders: 2,
      },
      {
        urn: "urn:smart-ticket:role:custom:kb-reviewer",
        name: "KB Reviewer",
        description: "Reviews and approves KB drafts within a department.",
        is_system: false,
        delegable: true,
        created_at: isoOffset(-20000),
        retired_at: null,
        permissions: ["urn:smart-ticket:perm:kb:drafts:manage", "urn:smart-ticket:perm:kb:authority:queue"],
        scopes: ["department", "global"],
        holders: 1,
      },
    ],
    permissionsCatalog: [
      { urn: "urn:smart-ticket:perm:tickets:read", area: "Tickets", label: "Read tickets", staff_only: true, locked: false, scopes: ["global", "team"] },
      { urn: "urn:smart-ticket:perm:tickets:comment", area: "Tickets", label: "Comment on tickets", staff_only: true, locked: false, scopes: ["global", "team"] },
      { urn: "urn:smart-ticket:perm:kb:drafts:manage", area: "Knowledge base", label: "Manage KB drafts", staff_only: true, locked: false, scopes: ["global", "department"] },
      { urn: "urn:smart-ticket:perm:kb:authority:queue", area: "Knowledge base", label: "View authority queue", staff_only: true, locked: false, scopes: ["global"] },
      { urn: "urn:smart-ticket:perm:access:grant", area: "Access", label: "Grant and revoke roles", staff_only: true, locked: true, scopes: ["global"] },
    ],
    campaigns: [
      {
        id: "camp-demo-1",
        name: "Quarterly Privileged Role Review (Sample)",
        role: "urn:smart-ticket:role:custom:kb-reviewer",
        department: "OPS",
        on_no_answer: "flag",
        fallback_reviewer: "manager1",
        state: "open",
        created_by: "manager1",
        opened_at: isoOffset(-4320),
        closes_at: isoOffset(14400),
        closed_at: null,
        total: 2,
        kept: 1,
        revoked: 0,
        pending: 1,
        items: [
          {
            id: "crit-demo-1",
            campaign: "camp-demo-1",
            campaign_name: "Quarterly Privileged Role Review (Sample)",
            closes_at: isoOffset(14400),
            user: "nam.tech",
            user_name: "Nam Tran",
            role: "urn:smart-ticket:role:custom:kb-reviewer",
            role_name: "KB Reviewer",
            scope: "dept OPS",
            granted_by: "manager1",
            granted_at: isoOffset(-10000),
            reviewer: user.username,
            decision: "pending",
            note: "",
            decided_at: null,
          },
        ],
      },
    ],
    myAccess: {
      username: user.username,
      role: user.role,
      permissions: (user.permissions ?? []).slice(0, 12).map((urn) => ({
        urn,
        scope: { everywhere: true, teams: [], departments: [] },
        sources: [
          {
            role_urn: `urn:smart-ticket:role:system:${user.role}`,
            role_name: user.role.charAt(0).toUpperCase() + user.role.slice(1),
            scope: "Everywhere",
            assignment_id: null,
            granted_by: null,
            granted_at: null,
            ends_at: null,
          },
        ],
      })),
    },
  };
}

/** Synchronizes the active sandbox session with the running guide and step phase. */
export function syncTourMock(user: CurrentUser | null, tourId: string | null, phase: string | null): void {
  if (!user || !tourId) {
    if (activeSession !== null) {
      activeSession = null;
      forgetCategories();
    }
    return;
  }
  const nextPhase = phase ?? "default";
  if (activeSession && activeSession.userId === user.id && activeSession.tourId === tourId) {
    if (activeSession.phase !== nextPhase) {
      applyPhaseTransition(activeSession, user, nextPhase);
    }
    return;
  }
  activeSession = buildSession(user, tourId, nextPhase);
  forgetCategories();
}

function applyPhaseTransition(session: MockSession, user: CurrentUser, nextPhase: string): void {
  session.phase = nextPhase;
  session.planPhase = planPhaseOf(nextPhase);
  session.planRunAt = null;

  // Review guide: switch between pending ("Claim it") and claimed (4-question ReviewForm)
  const reviewEntry = session.tickets.get(DEMO_IDS.reviewTicket);
  if (reviewEntry && reviewEntry.detail.review && (nextPhase === "pending" || nextPhase === "claimed")) {
    const claimed = nextPhase === "claimed";
    reviewEntry.detail.review.state = claimed ? "claimed" : "pending";
    reviewEntry.detail.reviews = reviewEntry.detail.reviews.map((r) => ({ ...r, state: claimed ? "claimed" : "pending" }));
    if (reviewEntry.reviewItem) reviewEntry.reviewItem.claimed_by = claimed ? user.username : null;
  }

  // Incidents guide: switch between proposed (Confirm/Dismiss) and confirmed (Broadcast/Resolve)
  if (nextPhase === "proposed" || nextPhase === "confirmed") {
    const rebuilt = buildIncidents(user.username, nextPhase);
    const inc = rebuilt.get(DEMO_IDS.incident);
    if (inc) session.incidents.set(DEMO_IDS.incident, inc);
  }

  // KB drafts guide: switch between author editing mode and second-person reviewer mode
  if (nextPhase === "author" || nextPhase === "reviewer") {
    const rebuilt = buildDrafts(user, session.articles, nextPhase);
    const entry = rebuilt.get(DEMO_IDS.draft);
    if (entry) session.drafts.set(DEMO_IDS.draft, entry);
  }
}

export function isTourMockActive(): boolean {
  return activeSession !== null;
}

export function mockDownloadBlob(path: string): Blob | null {
  if (!activeSession) return null;
  const csv = `sample_export,path\ntrue,"${path}"\n`;
  return new Blob([csv], { type: "text/csv;charset=utf-8" });
}

function toRow(d: StaffTicketDetail): StaffTicketRow {
  return {
    public_id: d.public_id,
    subject_masked: d.subject_masked,
    status: d.status,
    category: d.category,
    assigned_team: d.assigned_team,
    assignee: d.assignee,
    reporter: d.reporter,
    source: d.source,
    pii_level: d.pii_level,
    created_at: d.created_at,
    sla_due_at: d.sla_due_at,
    priority: d.priority,
    sla: d.sla,
    review: d.review,
    stage: d.stage,
    version: d.version,
    proposed_handoff_summary: d.proposed_handoff_summary,
    reopened_count: d.reopened_count,
  };
}

function ticketCounts(s: MockSession): Record<string, number> {
  const rows = [...s.tickets.values()].map((e) => e.detail);
  return {
    work: rows.filter((t) => !t.status.is_completed && (!t.assignee || t.assignee === s.username)).length,
    review: rows.filter((t) => t.review !== null).length,
    mine: rows.filter((t) => t.assignee === s.username && !t.status.is_completed).length,
    open: rows.filter((t) => !t.status.is_completed).length,
    resolved: rows.filter((t) => t.status.is_completed).length,
    all: rows.length,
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

/**
 * Intercepts API calls while a guide is active.
 * Returns `{ handled: false }` when no tour is running, for auth routes, or for unhandled GETs.
 */
const teamLoad = (team: Pick<TeamOut, "slug" | "name">, n = 0): TeamLoadOut => ({
  slug: team.slug,
  name: team.name,
  open: Math.max(0, 7 - 2 * n),
  late: n === 0 ? 1 : 0,
  due_soon: n === 0 ? 2 : 0,
  unowned: n === 0 ? 1 : 0,
  members: 3,
  available: 2,
  opened: 20,
  finished: 14,
  per_person: Math.max(0, 7 - 2 * n) / 2,
});

export function matchTourMock(
  method: string,
  rawPath: string,
  rawBody?: BodyInit | null,
): { handled: true; data: unknown } | { handled: false } {
  const s = activeSession;
  if (!s) return { handled: false };

  const url = new URL(rawPath, "http://tour.local");
  const path = url.pathname;
  const q = url.searchParams;

  // Never intercept authentication or session management.
  if (
    path === "/api/accounts/me" ||
    path.startsWith("/api/accounts/login") ||
    path.startsWith("/api/accounts/logout") ||
    path.startsWith("/api/accounts/refresh") ||
    path.startsWith("/api/accounts/oidc")
  ) {
    return { handled: false };
  }

  const body = parseBody(rawBody);

  // ── GET endpoints ──────────────────────────────────────────────────────────
  if (method === "GET") {
    if (path === "/api/categories" || path === "/api/tags") return ok(clone(s.categories));

    if (path === "/api/tickets") {
      const view = q.get("view") ?? "review";
      const search = (q.get("q") ?? "").trim().toLowerCase();
      let rows = [...s.tickets.values()].map((e) => toRow(e.detail));
      if (view === "review") rows = rows.filter((t) => t.review !== null);
      else if (view === "work")
        rows = rows
          .filter((t) => !t.status.is_completed && (!t.assignee || t.assignee === s.username))
          .sort((a, b) => Number(!a.assignee) - Number(!b.assignee));
      else if (view === "mine") rows = rows.filter((t) => t.assignee === s.username && !t.status.is_completed);
      else if (view === "open") rows = rows.filter((t) => !t.status.is_completed);
      else if (view === "resolved") rows = rows.filter((t) => t.status.is_completed);
      if (q.get("due_soon")) rows = rows.filter((t) => ["breached", "at_risk"].includes(t.sla?.level ?? ""));
      if (search) {
        rows = rows.filter(
          (t) => t.public_id.toLowerCase().includes(search) || t.subject_masked.toLowerCase().includes(search),
        );
      }
      const page: StaffTicketPage = { items: rows, total: rows.length, counts: ticketCounts(s) };
      return ok(clone(page));
    }

    if (path === "/api/tickets/board") {
      const search = (q.get("q") ?? "").trim().toLowerCase();
      let items = [...s.tickets.values()].map((e) => toRow(e.detail));
      if (search) {
        items = items.filter(
          (t) => t.public_id.toLowerCase().includes(search) || t.subject_masked.toLowerCase().includes(search),
        );
      }
      const cards = items.map((t) => ({
        ...t,
        column: t.status.is_completed
          ? t.status.key === "closed" ? ("closed" as const) : ("resolved" as const)
          : t.stage === "review" ? ("review" as const) : ("in_progress" as const),
      }));
      const counts: Record<string, number> = {};
      for (const card of cards) counts[card.column] = (counts[card.column] ?? 0) + 1;
      const board: StaffTicketBoard = { items: cards, counts };
      return ok(clone(board));
    }

    const ticketDetailMatch = path.match(/^\/api\/tickets\/([^/]+)\/detail$/);
    if (ticketDetailMatch) {
      const id = decodeURIComponent(ticketDetailMatch[1]);
      const entry = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.workTicket)!;
      return ok(clone(entry.detail));
    }

    const ticketCommentsMatch = path.match(/^\/api\/tickets\/([^/]+)\/comments$/);
    if (ticketCommentsMatch) {
      const id = decodeURIComponent(ticketCommentsMatch[1]);
      const entry = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.workTicket)!;
      return ok(clone(entry.comments));
    }

    if (/^\/api\/tickets\/[^/]+\/reassign-options$/.test(path)) return ok({ note_min_chars: 10, teams: [], may_take_over: false });

    const ticketCuesMatch = path.match(/^\/api\/tickets\/([^/]+)\/cues$/);
    if (ticketCuesMatch) {
      const id = decodeURIComponent(ticketCuesMatch[1]);
      const entry = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.workTicket)!;
      return ok(clone(entry.cues));
    }

    const reviewItemMatch = path.match(/^\/api\/review\/items\/([^/]+)$/);
    if (reviewItemMatch) {
      const entry = s.tickets.get(DEMO_IDS.reviewTicket)!;
      return ok(clone(entry.reviewItem));
    }

    if (path === "/api/agent/actions") return ok([]);

    // Lifecycle & workflows
    if (path === "/api/lifecycle/workflows") {
      const primary: Workflow = {
        id: s.workflow.id,
        name: s.workflow.name,
        description: s.workflow.description,
        transition_policy: s.workflow.transition_policy,
        is_default: s.workflow.is_default,
        updated_at: s.workflow.updated_at,
        triggers: s.workflow.triggers,
      };
      const secondary: Workflow = {
        id: "demo-wf-02",
        name: "High Priority Escalation (Sample)",
        description: "Strict P1 workflow with mandatory incident review and executive updates.",
        transition_policy: "strict",
        is_default: false,
        updated_at: isoOffset(-720),
        triggers: [
          {
            id: "trig-demo-2",
            workflow_id: "demo-wf-02",
            category: null,
            branch: null,
            priority: "P1",
            is_active: true,
            changed_by: "admin1",
            change_reason: "Dedicated workflow for all P1 tickets",
            updated_at: isoOffset(-720),
          },
        ],
      };
      return ok(clone([primary, secondary]));
    }

    if (path === "/api/lifecycle/triggers/preview") {
      const priority = q.get("priority");
      const category = q.get("category");
      const branch = q.get("branch");
      const p1Match = priority === "P1";
      const accessAutoMatch = category === "access" && branch === "auto_route";
      const preview: WorkflowTriggerPreviewOut =
        p1Match && !accessAutoMatch
          ? {
              workflow_id: "demo-wf-02",
              workflow_name: "High Priority Escalation (Sample)",
              selected_by: "trigger",
              trigger_id: "trig-demo-2",
              tied_workflows: [],
            }
          : accessAutoMatch
            ? {
                workflow_id: s.workflow.id,
                workflow_name: s.workflow.name,
                selected_by: "trigger",
                trigger_id: "trig-demo-1",
                tied_workflows: [],
              }
            : {
                workflow_id: s.workflow.id,
                workflow_name: s.workflow.name,
                selected_by: "default",
                trigger_id: null,
                tied_workflows: [],
              };
      return ok(preview);
    }

    if (/^\/api\/lifecycle\/workflows\/[^/]+$/.test(path)) {
      return ok(clone(s.workflow));
    }

    if (/^\/api\/lifecycle\/workflows\/[^/]+\/event-rule-runs$/.test(path)) {
      const runs: EventRuleRunOut[] = [
        {
          id: "err-demo-fail",
          event_rule_id: "er-demo-4",
          rule_name: "Escalate breached P1",
          status_key: null,
          event: "sla.breached",
          event_id: "evt-demo-3",
          ticket_public_id: DEMO_IDS.teamUnassignedTicket,
          outcome: "failed",
          detail: { failure_reason: "Sample failure: target workflow status missing (shown first for quick debugging)" },
          created_at: isoOffset(-12),
        },
        {
          id: "err-demo-1",
          event_rule_id: "er-demo-1",
          rule_name: "Resume when requester replies",
          status_key: "waiting_on_requester",
          event: "ticket.requester_replied",
          event_id: "evt-demo-1",
          ticket_public_id: DEMO_IDS.workTicket,
          outcome: "succeeded",
          detail: { message: "Moved to in_progress" },
          created_at: isoOffset(-42),
        },
        {
          id: "err-demo-2",
          event_rule_id: "er-demo-2",
          rule_name: "1st idle reminder (day 1)",
          status_key: "waiting_on_requester",
          event: "ticket.idle",
          event_id: "evt-demo-2",
          ticket_public_id: DEMO_IDS.workTicket2,
          outcome: "succeeded",
          detail: { message: "Posted reminder comment (occurrence 1)" },
          created_at: isoOffset(-90),
        },
      ];
      return ok(runs);
    }

    if (path === "/api/lifecycle/catalog") {
      const allTypes = ["text", "textarea", "number", "date", "select", "user", "checkbox", "url"];
      const textual = ["text", "textarea", "url"];
      const catalog: Catalog = {
        field_types: allTypes,
        rules: [
          { code: "required", name: "Required", description: "The field must have a value.", err_message: "Required", params: [], field_types: allTypes },
          { code: "min_length", name: "Minimum length", description: "At least `min` characters when set.", err_message: "Too short", params: ["min"], field_types: textual },
          { code: "max_length", name: "Maximum length", description: "At most `max` characters.", err_message: "Too long", params: ["max"], field_types: textual },
          { code: "pattern", name: "Matches regex", description: "Matches regular expression `regex`.", err_message: "Pattern mismatch", params: ["regex"], field_types: textual },
          { code: "min", name: "Minimum number", description: "At least `min`.", err_message: "Too small", params: ["min"], field_types: ["number"] },
          { code: "max", name: "Maximum number", description: "At most `max`.", err_message: "Too large", params: ["max"], field_types: ["number"] },
          { code: "not_past", name: "Not in the past", description: "Date must be today or later.", err_message: "In the past", params: [], field_types: ["date"] },
          { code: "before_sla", name: "Before SLA due", description: "Date must be on or before the ticket's SLA deadline.", err_message: "After SLA", params: [], field_types: ["date"] },
          { code: "one_of", name: "One of", description: "Must be one of `values`.", err_message: "Invalid option", params: ["values"], field_types: ["select", "text"] },
          { code: "must_be_checked", name: "Must be checked", description: "Checkbox must be ticked.", err_message: "Must be checked", params: [], field_types: ["checkbox"] },
          { code: "valid_url", name: "Valid URL", description: "Must start with http:// or https://.", err_message: "Invalid URL", params: [], field_types: ["url"] },
        ],
        events: [
          { code: "on_change", name: "On change", description: "Fires whenever the field value changes.", params: [] },
          { code: "on_set", name: "On set", description: "Fires when the field goes from empty to a value.", params: [] },
          { code: "on_clear", name: "On clear", description: "Fires when the field is cleared.", params: [] },
          { code: "on_equals", name: "On equals", description: "Fires when the field becomes `value`.", params: ["value"] },
        ],
        actions: [
          { code: "set_field", name: "Set field", description: "Write a value (or {{placeholder}}) to a custom field.", blocking: false, phases: ["before", "after", "enter", "event"], params: [{ name: "field", description: "Custom field", type: "customfield", required: true }, { name: "value", description: "Value", type: "text", required: true }] },
          { code: "clear_field", name: "Clear field", description: "Clear a custom field.", blocking: false, phases: ["before", "after", "enter", "event"], params: [{ name: "field", description: "Custom field", type: "customfield", required: true }] },
          { code: "assign_user", name: "Assign user", description: "Assign ticket to a staff username.", blocking: false, phases: ["after", "enter", "event"], params: [{ name: "user", description: "Staff username", type: "user", required: true }] },
          { code: "assign_team", name: "Assign team", description: "Route ticket to another team.", blocking: false, phases: ["after", "enter", "event"], params: [{ name: "team", description: "Team slug", type: "team", required: true }] },
          { code: "set_priority", name: "Set priority", description: "Change ticket priority (recalculates SLA).", blocking: false, phases: ["after", "enter", "event"], params: [{ name: "priority", description: "Priority (P1-P4)", type: "text", required: true }] },
          { code: "set_sla", name: "Set SLA", description: "Apply a specific SLA policy.", blocking: false, phases: ["after", "enter", "event"], params: [{ name: "policy", description: "SLA policy name", type: "text", required: true }] },
          { code: "add_comment", name: "Add comment", description: "Post a public reply or internal note (masked).", blocking: false, phases: ["after", "enter", "event"], params: [{ name: "visibility", description: "public or internal", type: "text", required: true }, { name: "body", description: "Comment text", type: "textarea", required: true }] },
          { code: "move_status", name: "Move status", description: "Automatically move ticket to another status.", blocking: false, phases: ["after", "enter", "event"], params: [{ name: "status_key", description: "Target status", type: "workflowstatus", required: true }] },
          { code: "change_workflow", name: "Change workflow", description: "Hand the ticket off to another workflow.", blocking: false, phases: ["after", "enter", "event"], params: [{ name: "workflow", description: "Target workflow", type: "workflow", required: true }] },
          { code: "send_email", name: "Send email", description: "Send an email using templates and placeholders.", blocking: false, phases: ["after", "enter", "event"], params: [{ name: "to", description: "Recipient", type: "text", required: true }, { name: "subject", description: "Subject", type: "text", required: true }, { name: "body", description: "Body", type: "textarea", required: true }] },
          { code: "call_webhook", name: "Call webhook", description: "POST JSON to an allow-listed webhook.", blocking: true, phases: ["before", "after", "enter", "event"], params: [{ name: "url", description: "Allow-listed URL", type: "text", required: true }, { name: "payload", description: "JSON payload", type: "textarea", required: false }] },
          { code: "trigger_n8n", name: "Trigger n8n flow", description: "Run an n8n workflow (can gate a transition when Before).", blocking: true, phases: ["before", "after", "enter", "event"], params: [{ name: "flow", description: "n8n flow name", type: "text", required: true }, { name: "payload", description: "JSON payload", type: "textarea", required: false }] },
        ],
        variables: {
          "ticket.id": "The ticket's public id (TKT-…)",
          "ticket.subject": "The masked subject",
          "ticket.status": "The current status key",
          "ticket.assignedTeam": "The assigned team",
          "ticket.assignee": "The assignee's username",
          "ticket.reporter": "The reporter's username",
          "ticket.reporterEmail": "The reporter's email",
          "field.<name>": "A custom field's value (e.g. {{field.Root cause}})",
          "event.<key>": "An event payload value (e.g. {{event.business_minutes}})",
          today: "Today's date (ISO 8601)",
        },
      };
      return ok(catalog);
    }

    if (path === "/api/lifecycle/event-rules/conditions") {
      const conds: ConditionCatalogOut = {
        events: [
          { code: "ticket.requester_replied", label_en: "Requester replied", label_vi: "Người gửi trả lời" },
          { code: "ticket.idle", label_en: "Ticket idle timer fired", label_vi: "Hết thời gian chờ" },
          { code: "sla.warning", label_en: "SLA warning (75%)", label_vi: "Cảnh báo SLA" },
          { code: "sla.breached", label_en: "SLA breached", label_vi: "Trễ hạn SLA" },
          { code: "ticket.reopened", label_en: "Ticket reopened", label_vi: "Phiếu được mở lại" },
          { code: "ticket.rated_low", label_en: "Low CSAT rating", label_vi: "Đánh giá thấp" },
          { code: "ticket.priority_changed", label_en: "Priority changed", label_vi: "Đổi độ ưu tiên" },
          { code: "ticket.public_comment", label_en: "Public reply posted", label_vi: "Có trả lời công khai" },
          { code: "runbook.finished", label_en: "Runbook finished", label_vi: "Runbook chạy xong" },
        ],
        paths: [
          { path: "ticket.priority", label: "Ticket priority", value_type: "string" },
          { path: "ticket.category", label: "Ticket category", value_type: "string" },
          { path: "ticket.customer_tier", label: "Customer tier", value_type: "string" },
          { path: "ticket.assigned_team", label: "Assigned team slug", value_type: "string" },
          { path: "ticket.assignee", label: "Assignee username", value_type: "string" },
          { path: "data.occurrence", label: "Repeating timer occurrence", value_type: "number" },
          { path: "data.business_minutes", label: "Idle business minutes", value_type: "number" },
          { path: "data.rating", label: "Requester rating", value_type: "number" },
        ],
        operators: ["eq", "neq", "in", "not_in", "gt", "gte", "lt", "lte", "contains", "is_empty", "not_empty"],
      };
      return ok(conds);
    }

    const lcTicketMatch = path.match(/^\/api\/lifecycle\/tickets\/([^/]+)$/);
    if (lcTicketMatch) {
      const id = decodeURIComponent(lcTicketMatch[1]);
      const entry = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.workTicket)!;
      const st = s.workflow.statuses.find((x) => x.key === entry.detail.status.key) ?? s.workflow.statuses[2];
      return ok({
        status: entry.detail.status.key,
        workflow_id: s.workflow.id,
        workflow_name: s.workflow.name,
        workflow_status: { id: st.id, key: st.key, name: st.name, color: st.color, kind: st.kind, is_pipeline: st.is_pipeline },
        version: entry.detail.version,
        waiting_transform: false,
        fields: s.workflow.fields,
        map: [
          { status: s.workflow.statuses[1], side: [] },
          { status: s.workflow.statuses[2], side: [s.workflow.statuses[3]] },
          { status: s.workflow.statuses[4], side: [] },
        ],
        field_values: [
          { field_id: "fld-2", field_name: "Root cause", value: "Access / IAM" },
        ],
      });
    }

    const lcTransMatch = path.match(/^\/api\/lifecycle\/tickets\/([^/]+)\/transitions$/);
    if (lcTransMatch) {
      const id = decodeURIComponent(lcTransMatch[1]);
      const entry = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.workTicket)!;
      const current = s.workflow.statuses.find((x) => x.key === entry.detail.status.key);
      if (!current || entry.detail.stage === "review") return ok([]);
      const moves = s.workflow.transitions
        .filter((tr) => tr.from_status_id === current.id || (tr.is_bidirectional && tr.to_status_id === current.id))
        .map((tr) => {
          const targetId = tr.from_status_id === current.id ? tr.to_status_id : tr.from_status_id;
          const target = s.workflow.statuses.find((x) => x.id === targetId)!;
          return {
            status: {
              id: target.id,
              key: target.key,
              name: target.name,
              color: target.color,
              kind: target.kind,
              is_pipeline: target.is_pipeline,
            },
            transition_id: tr.id,
            transition_name: tr.name,
            rule_count: tr.rules.length,
            needs: tr.rules.map((rule) => ({
              field_id: rule.field_id,
              rule: rule.rule,
              params: rule.params,
              is_met: rule.field_id === "fld-2",
            })),
            is_usual: target.key === (current.key === "open" ? "in_progress" : "resolved"),
            waits: false,
          };
        });
      return ok(moves);
    }

    const lcTransfersMatch = path.match(/^\/api\/lifecycle\/tickets\/([^/]+)\/transfers$/);
    if (lcTransfersMatch) {
      const id = decodeURIComponent(lcTransfersMatch[1]);
      const entry = s.tickets.get(id) ?? s.tickets.get(DEMO_IDS.workTicket)!;
      return ok(clone(entry.transfers));
    }

    // Runbooks
    if (path === "/api/itsm/runbooks") return ok(clone(s.runbooks));
    if (path === "/api/reports/runbooks") return ok(buildRunbookReport(30));

    // Runbook plans
    if (path === "/api/plans") return ok(buildPlans(s.planPhase, s.username));
    if (path === "/api/plans/intentions") return ok([]);
    if (path === "/api/plans/loops") return ok(s.planRunAt === null ? [] : [buildPlanRun(s.planRunAt, s.username)]);
    if (path === "/api/plans/readiness") return ok(clone(PLAN_READINESS));
    if (path === "/api/plans/catalog") return ok(clone(PLAN_CATALOG));

    if (/^\/api\/itsm\/review-items\/[^/]+\/runbook$/.test(path)) {
      const entry = s.tickets.get(DEMO_IDS.workTicket)!;
      return ok(clone(entry.runbookPanel));
    }
    if (/^\/api\/itsm\/tickets\/[^/]+\/runbooks$/.test(path)) {
      return ok(clone({ catalog: s.runbooks.filter((r) => r.runnable), executions: [] }));
    }

    // SLA
    if (path === "/api/sla/breaches") {
      const state = q.get("state") ?? "";
      const team = q.get("team") ?? "";
      let items = [...s.breaches];
      if (state) items = items.filter((b) => b.state === state);
      if (team) items = items.filter((b) => b.team === team);
      return ok(clone({ items, count: items.length }));
    }
    if (path === "/api/sla/policies") return ok(clone(s.policies));
    if (path === "/api/sla/calendars") return ok(clone(s.calendars));
    if (/^\/api\/sla\/calendars\/[^/]+\/holidays$/.test(path)) return ok(clone(s.holidays));

    // Incidents
    if (path === "/api/incidents") {
      const st = q.get("status") ?? "";
      let rows: IncidentRowOut[] = [...s.incidents.values()].map((i) => ({
        public_id: i.public_id,
        title: i.title,
        status: i.status,
        stage: i.stage,
        category: i.category,
        service: i.service,
        ticket_count: i.ticket_count,
        detected_by: i.detected_by,
        eta: i.eta,
        eta_unknown: i.eta_unknown,
        target_resolve_at: i.target_resolve_at,
        target_breached: i.target_breached,
        created_at: i.created_at,
        confirmed_at: i.confirmed_at,
        resolved_at: i.resolved_at,
      }));
      if (st) rows = rows.filter((r) => r.status === st);
      return ok(clone(rows));
    }
    const incMatch = path.match(/^\/api\/incidents\/([^/]+)$/);
    if (incMatch) {
      const id = decodeURIComponent(incMatch[1]);
      return ok(clone(s.incidents.get(id) ?? s.incidents.get(DEMO_IDS.incident)!));
    }

    // KB & drafts & authority
    if (path === "/api/kb") {
      const search = (q.get("q") ?? "").trim().toLowerCase();
      const cat = q.get("category") ?? "";
      let items = [...s.articles];
      if (search) items = items.filter((a) => a.title.toLowerCase().includes(search) || a.slug.toLowerCase().includes(search));
      if (cat) items = items.filter((a) => a.category === cat);
      return ok(clone({ items, count: items.length }));
    }
    if (path === "/api/kb/drafts") {
      const items = [...s.drafts.values()].map((e) => e.draft);
      return ok(clone({ items }));
    }
    const draftDiffMatch = path.match(/^\/api\/kb\/drafts\/([^/]+)\/diff$/);
    if (draftDiffMatch) {
      const id = decodeURIComponent(draftDiffMatch[1]);
      const entry = s.drafts.get(id) ?? s.drafts.get(DEMO_IDS.draft)!;
      return ok(clone(entry.diff));
    }
    const draftMatch = path.match(/^\/api\/kb\/drafts\/([^/]+)$/);
    if (draftMatch) {
      const id = decodeURIComponent(draftMatch[1]);
      const entry = s.drafts.get(id) ?? s.drafts.get(DEMO_IDS.draft)!;
      return ok(clone(entry.draft));
    }
    if (path === "/api/kb/gaps") return ok(clone(s.gaps));
    if (path === "/api/kb/authority-queue") return ok(clone(s.authorityQueue));
    if (path === "/api/kb/authority-log") return ok(clone({ items: s.authorityLog, count: s.authorityLog.length }));

    // Security
    if (path === "/api/security/alerts") {
      const st = q.get("state") ?? "";
      let rows: AlertRowOut[] = [...s.alerts.values()].map((a) => ({
        id: a.id,
        kind: a.kind,
        severity: a.severity,
        state: a.state,
        ticket: a.ticket,
        subject_user: a.subject_user,
        first_seen_at: a.first_seen_at,
        last_seen_at: a.last_seen_at,
        count: a.count,
        detail: a.detail,
        ack_due_at: a.ack_due_at,
        overdue: a.overdue,
        acknowledged_at: a.acknowledged_at,
        assignee: a.assignee,
        resolution: a.resolution,
      }));
      if (st === "open") rows = rows.filter((a) => a.state !== "closed");
      else if (st) rows = rows.filter((a) => a.state === st);
      return ok(clone(rows));
    }
    const alertMatch = path.match(/^\/api\/security\/alerts\/([^/]+)$/);
    if (alertMatch) {
      const id = decodeURIComponent(alertMatch[1]);
      return ok(clone(s.alerts.get(id) ?? s.alerts.get(DEMO_IDS.alert)!));
    }
    if (path === "/api/security/summary") return ok(clone(s.securitySummary));
    if (path === "/api/pii/access-log") return ok(clone({ items: s.accessLog, count: s.accessLog.length }));

    // Teams & availability
    if (path === "/api/teams") {
      const list: TeamOut[] = s.teams.map(({ members: _m, ...rest }) => rest);
      return ok(clone(list));
    }
    const teamQueueMatch = path.match(/^\/api\/teams\/([^/]+)\/queue$/);
    if (teamQueueMatch) {
      const onlyUnassigned = q.get("unassigned") === "true";
      let items = [...s.tickets.values()]
        .map((e) => toRow(e.detail))
        .filter((t) => !t.status.is_completed);
      if (onlyUnassigned) items = items.filter((t) => !t.assignee);
      items.sort((a, b) => Number(!!a.assignee) - Number(!!b.assignee));
      return ok(clone({ items, count: items.length }));
    }
    if (path === "/api/teams/workload") return ok(s.teams.map((t, n) => teamLoad(t, n)));
    const teamWorkloadMatch = path.match(/^\/api\/teams\/([^/]+)\/workload$/);
    if (teamWorkloadMatch) {
      const row = { role: "member", available: true, on_leave: false, elsewhere: 0, late: 0, due_soon: 0, cap: 10, next_pick: false, flagged: false };
      const members: WorkloadRowOut[] = [
        { ...row, user: s.username, open: 4, here: 3, elsewhere: 1, late: 1, due_soon: 1, oldest_due: isoOffset(95), last_assigned_at: isoOffset(-55) },
        { ...row, user: "nam.tech", open: 1, here: 1, due_soon: 1, oldest_due: isoOffset(180), last_assigned_at: isoOffset(-200), next_pick: true },
        { ...row, user: "ha.tech", available: false, on_leave: true, open: 2, here: 2, oldest_due: isoOffset(300), last_assigned_at: null, flagged: true },
      ];
      const today = Date.now();
      let left = 4;
      const flow: FlowDayOut[] = Array.from({ length: 14 }, (_, n) => {
        const opened = (n * 7) % 4;
        const finished = Math.min(left + opened, (n * 5) % 3);
        left += opened - finished;
        return { day: new Date(today - (13 - n) * 86_400_000).toISOString().slice(0, 10), opened, finished, open_at_end: left };
      });
      const rows: TeamWorkloadOut = {
        load: teamLoad(s.teams.find((t) => t.slug === decodeURIComponent(teamWorkloadMatch[1])) ?? s.teams[0]),
        flow,
        findings: [
          { code: "late", tone: "danger", count: 1, of: 7, user: "" },
          { code: "unowned", tone: "danger", count: 1, of: 7, user: "" },
          { code: "away_holding", tone: "warn", count: 2, of: 1, user: "" },
        ],
        average: 2,
        members,
      };
      return ok(rows);
    }
    const teamDetailMatch = path.match(/^\/api\/teams\/([^/]+)$/);
    if (teamDetailMatch) {
      const slug = decodeURIComponent(teamDetailMatch[1]);
      return ok(clone(s.teams.find((t) => t.slug === slug) ?? s.teams[0]));
    }
    if (path === "/api/me/availability") return ok(clone(s.availability));

    // Notifications
    if (path === "/api/notifications") return ok(clone(s.inbox));
    if (path === "/api/notifications/preferences") return ok(clone(s.preferences));
    if (path === "/api/notifications/matrix") return ok(clone(s.matrix));
    if (path === "/api/notifications/deliveries") return ok(clone({ items: s.deliveries, count: s.deliveries.length }));
    if (path === "/api/notifications/webhooks") return ok(clone(s.webhooks));

    // Rollout & thresholds
    if (path === "/api/rollout") return ok(clone(s.rollout));
    if (path === "/api/thresholds/current") return ok(clone(s.thresholds));

    // Dashboard & reports
    if (path === "/api/metrics/dashboard") {
      return ok({
        quality: {
          override_rate: 0.08,
          reroute_rate: 0.05,
          refusal_rate: 0.12,
          override_rate_by_category: [
            { review_item__ticket__category: "network", n: 4 },
            { review_item__ticket__category: "access", n: 2 },
          ],
        },
        hitl_health: {
          queue_depth_by_queue: [
            { queue: "low_confidence", n: 3 },
            { queue: "runbook_approval", n: 1 },
          ],
          time_in_queue_p50_sec: 420,
          time_in_queue_p95_sec: 1680,
          approve_rate_per_reviewer: [
            { reviewer__username: s.username, total: 14, approve_rate: 0.86, median_time_spent_sec: 95 },
          ],
        },
        ops: {
          latency_p50_ms: 1450,
          latency_p95_ms: 3200,
          cost_per_ticket_usd: 0.012,
          degraded_run_ratio: 0.01,
          circuit_open_events: 0,
        },
        business: {
          automation_rate_live: 0.62,
          automation_rate_would_have: 0.68,
          sla_compliance: 0.94,
        },
      });
    }

    if (path === "/api/reports/sla") {
      const report: SlaReportOut = {
        month: q.get("month") ?? dateOffset(0).slice(0, 7),
        team: q.get("team") || null,
        priority: null,
        category: null,
        response: { met: 38, breached: 2, compliance: 0.95 },
        resolution: { met: 35, breached: 3, compliance: 0.921 },
        breaches_warned_in_time: { warned: 2, breached: 3, rate: 0.667 },
        excluded: { linked_incident: 2, no_sla_data: 1 },
        open_overdue_now: 1,
        by_priority: [
          { key: "P1", response: { met: 4, breached: 1, compliance: 0.8 }, resolution: { met: 4, breached: 1, compliance: 0.8 } },
          { key: "P2", response: { met: 14, breached: 1, compliance: 0.933 }, resolution: { met: 13, breached: 1, compliance: 0.929 } },
          { key: "P3", response: { met: 20, breached: 0, compliance: 1.0 }, resolution: { met: 18, breached: 1, compliance: 0.947 } },
        ],
        by_team: [
          { key: s.teamSlug, response: { met: 38, breached: 2, compliance: 0.95 }, resolution: { met: 35, breached: 3, compliance: 0.921 } },
        ],
        by_category: [
          { key: "access", response: { met: 18, breached: 0, compliance: 1.0 }, resolution: { met: 17, breached: 1, compliance: 0.944 } },
          { key: "network", response: { met: 12, breached: 1, compliance: 0.923 }, resolution: { met: 11, breached: 1, compliance: 0.917 } },
          { key: "compute", response: { met: 8, breached: 1, compliance: 0.889 }, resolution: { met: 7, breached: 1, compliance: 0.875 } },
        ],
      };
      return ok(report);
    }

    if (path === "/api/reports/sla/tickets") {
      const page: SlaTicketPageOut = {
        items: [
          {
            id: DEMO_IDS.teamUnassignedTicket,
            public_id: DEMO_IDS.teamUnassignedTicket,
            subject: "EC2 staging instance unreachable over SSH port 22",
            team: s.teamSlug,
            priority: "P1",
            category: "compute",
            state: "breached",
            met_at: null,
            linked_incident: false,
          },
        ],
        total: 1,
        page: 1,
        page_size: 50,
      };
      return ok(page);
    }

    const teamReportMatch = path.match(/^\/api\/reports\/teams\/([^/]+)$/);
    if (teamReportMatch) {
      const report: TeamReportOut = {
        team: decodeURIComponent(teamReportMatch[1]),
        start: dateOffset(-30),
        end: dateOffset(0),
        members: [
          {
            username: s.username,
            display_name: s.username,
            role: "member",
            open_now: 2,
            age_buckets: { "0-1d": 1, "1-3d": 1, "3-7d": 0, "7d+": 0 },
            resolved_in_period: 12,
            time_to_assign_median_min: 14,
            time_to_assign_p90_min: 38,
            reassigned_in: 1,
            reassigned_out: 0,
          },
        ],
        tickets_assigned: 24,
        tickets_reassigned_cross_team: 2,
        reassignment_rate: 0.083,
        unassigned_now: 1,
        time_to_assign_median_min: 16,
        time_to_assign_p90_min: 42,
      };
      return ok(report);
    }

    if (path === "/api/reports/reviewers") {
      const report: ReviewerReportOut = {
        days: Number(q.get("days") ?? 30),
        min_decisions_for_flag: 20,
        approve_rate_max: 0.95,
        median_time_min_sec: 15,
        rows: [
          {
            username: s.username,
            decisions: 14,
            approved: 12,
            approve_rate: 0.857,
            median_seconds: 95,
            previous_approve_rate: 0.82,
            flagged: false,
          },
        ],
      };
      return ok(report);
    }

    if (path === "/api/reports/kb") {
      const report: KbReportOut = {
        weeks: 8,
        refusals: [
          { week_start: dateOffset(-14), decisions: 40, refused: 5, refusal_rate: 0.125 },
          { week_start: dateOffset(-7), decisions: 46, refused: 4, refusal_rate: 0.087 },
        ],
        open_clusters: 1,
        open_by_label: { gap: 1 },
        closures: [],
        graph: {
          pages: 3,
          pages_with_edges: 3,
          edges: 6,
          stale_edges: 0,
          hidden: 0,
          added: 1,
          pending_requests: 0,
          failed_requests: 0,
        },
      };
      return ok(report);
    }

    if (path === "/api/reports/csat") {
      const report: CsatReportOut = {
        month: q.get("month") ?? dateOffset(0).slice(0, 7),
        team: q.get("team") || null,
        csat: { ratings: 18, resolved: 35, mean: 4.5, response_rate: 0.514, distribution: { "1": 0, "2": 1, "3": 1, "4": 4, "5": 12 } },
        by_team: [
          {
            team: s.teamSlug,
            csat: { ratings: 18, resolved: 35, mean: 4.5, response_rate: 0.514, distribution: { "1": 0, "2": 1, "3": 1, "4": 4, "5": 12 } },
          },
        ],
        low_rated: [],
      };
      return ok(report);
    }

    if (path === "/api/reports/rollout") {
      const report: RolloutReportOut = {
        days: 14,
        branches: [
          {
            branch: "auto_route",
            decision_branch: "auto_route",
            live: true,
            agreement: { decided: 42, agreed: 39, rerouted: 3, rate: 0.929, reroute_rate: 0.071 },
            shadow_decisions: 0,
            total_decisions: 42,
            coverage: 0.68,
            gates: [{ metric: "reroute_rate", comparator: "<", threshold: 0.15, window_days: 14, phase: "P3", value: 0.071, met: true }],
          },
        ],
        automation: { total: 62, live: 39, would_have: 42, live_rate: 0.629, would_have_rate: 0.677 },
      };
      return ok(report);
    }

    if (path === "/api/reports/security") {
      const report: SecurityReportOut = {
        month: q.get("month") ?? dateOffset(0).slice(0, 7),
        detail: true,
        total: 4,
        by_kind: [
          { kind: "pii_critical", count: 1, open: 1 },
          { kind: "injection_detected", count: 2, open: 1 },
          { kind: "reveal_rate_limited", count: 1, open: 0 },
        ],
        ack_p50_sec: 720,
        ack_p90_sec: 1900,
        ack_in_target: 3,
        acknowledged: 3,
        closed: 2,
        false_positive: 1,
        false_positive_rate: 0.5,
      };
      return ok(report);
    }

    if (path === "/api/reports/incidents") {
      const report: IncidentReportOut = {
        month: q.get("month") ?? dateOffset(0).slice(0, 7),
        detected: 3,
        confirmed: 2,
        dismissed: 1,
        linked_tickets: 7,
        links_created: 8,
        links_unlinked: 1,
        unlink_rate: 0.125,
        confirm_p50_sec: 480,
        first_broadcast_p50_sec: 660,
        first_broadcast_p90_sec: 1200,
      };
      return ok(report);
    }

    if (path === "/api/reports/notifications") {
      const report: NotificationReportOut = {
        days: Number(q.get("days") ?? 30),
        channels: [
          { channel: "in_app", messages: 120, delivered: 120, failed: 0, latency_p95_sec: 0.4 },
          { channel: "email", messages: 84, delivered: 82, failed: 2, latency_p95_sec: 3.1 },
          { channel: "webhook", messages: 16, delivered: 15, failed: 1, latency_p95_sec: 1.8 },
        ],
      };
      return ok(report);
    }

    // Cloud resources & Customers (F17)
    if (path === "/api/infra/projects") return ok(clone(s.projects));
    if (path === "/api/infra/servers") {
      const pid = q.get("project_id") ?? "";
      const list: ServerOut[] = s.servers
        .filter((srv) => !pid || srv.project_id === pid)
        .map(({ attachments: _a, ...rest }) => rest);
      return ok(clone(list));
    }
    const srvDetailMatch = path.match(/^\/api\/infra\/servers\/([^/]+)$/);
    if (srvDetailMatch) {
      const id = decodeURIComponent(srvDetailMatch[1]);
      return ok(clone(s.servers.find((srv) => srv.id === id) ?? s.servers[0]));
    }
    if (path === "/api/infra/volumes") {
      const pid = q.get("project_id") ?? "";
      return ok(clone(s.volumes.filter((v) => !pid || v.project_id === pid)));
    }
    if (path === "/api/infra/networks") {
      const pid = q.get("project_id") ?? "";
      return ok(clone(s.networks.filter((n) => !pid || n.project_id === pid)));
    }
    if (path === "/api/infra/alerts") {
      const pid = q.get("project_id") ?? "";
      return ok(clone(s.infraAlerts.filter((a) => !pid || a.project_id === pid)));
    }
    if (path === "/api/infra/customers") return ok(clone(s.customers));

    // People, departments, roles & access reviews (F14)
    if (path === "/api/accounts/people") return ok(clone(s.people));
    if (path === "/api/org/departments") return ok(clone(s.departments));
    const deptPeopleMatch = path.match(/^\/api\/org\/departments\/([^/]+)\/people$/);
    if (deptPeopleMatch) {
      const code = decodeURIComponent(deptPeopleMatch[1]);
      const inDept = s.people.filter((p) => p.department?.code === code);
      return ok(clone(inDept.length ? inDept : s.people.slice(0, 2)));
    }
    if (/^\/api\/org\/departments\/[^/]+\/grants$/.test(path)) return ok(clone(s.deptGrants));
    if (path === "/api/org/delegable-roles") return ok(clone(s.roles.filter((r) => r.delegable)));
    if (path === "/api/access/roles") return ok(clone(s.roles));
    if (path === "/api/access/permissions") return ok(clone(s.permissionsCatalog));
    if (path === "/api/access/reviews") {
      const rows: CampaignOut[] = s.campaigns.map(({ items: _i, ...rest }) => rest);
      return ok(clone(rows));
    }
    if (path === "/api/access/reviews/inbox") {
      return ok(clone(s.campaigns.flatMap((c) => c.items ?? [])));
    }
    const reviewCampMatch = path.match(/^\/api\/access\/reviews\/([^/]+)$/);
    if (reviewCampMatch) {
      const id = decodeURIComponent(reviewCampMatch[1]);
      return ok(clone(s.campaigns.find((c) => c.id === id) ?? s.campaigns[0]));
    }
    if (path === "/api/access/me") return ok(clone(s.myAccess));

    return { handled: false };
  }

  // Cloud metrics queries (POST)
  if (method === "POST" && (path === "/api/infra/metrics/query" || path === "/api/infra/metrics/promql")) {
    const nowSec = Math.floor(Date.now() / 1000);
    const metric = String(body.metric ?? "promql");
    const base = metric.includes("cpu") ? 0.34 : metric.includes("memory") ? 0.61 : 0.42;
    const answer: MetricAnswerOut = {
      query_id: `q-demo-${Date.now()}`,
      series: [
        {
          labels: { server_id: DEMO_IDS.server, instance: "api-prod-01" },
          points: [
            [nowSec - 1800, Number((base - 0.05).toFixed(3))],
            [nowSec - 1200, Number((base + 0.09).toFixed(3))],
            [nowSec - 600, Number((base + 0.02).toFixed(3))],
            [nowSec, base],
          ],
        },
      ],
      truncated: false,
      link: "",
    };
    return ok(answer);
  }

  // ── Simulated interactive mutations (NEVER touch core-api during a guide) ──
  const claimMatch = path.match(/^\/api\/review\/items\/([^/]+)\/claim$/);
  if (method === "POST" && claimMatch) {
    const entry = s.tickets.get(DEMO_IDS.reviewTicket);
    if (entry?.detail.review) {
      entry.detail.review.state = "claimed";
      entry.detail.reviews = entry.detail.reviews.map((r) => ({ ...r, state: "claimed" }));
      if (entry.reviewItem) entry.reviewItem.claimed_by = s.userId;
    }
    return ok({ ok: true });
  }

  const decideMatch = path.match(/^\/api\/review\/items\/([^/]+)\/decide$/);
  if (method === "POST" && decideMatch) {
    const entry = s.tickets.get(DEMO_IDS.reviewTicket);
    if (entry) {
      entry.detail.review = null;
      entry.detail.reviews = [];
      entry.detail.stage = "work";
      entry.detail.version += 1;
    }
    return ok({ ok: true });
  }

  const postCommentMatch = path.match(/^\/api\/tickets\/([^/]+)\/comments$/);
  if (method === "POST" && postCommentMatch) {
    const id = decodeURIComponent(postCommentMatch[1]);
    const entry = s.tickets.get(id);
    const created: CommentOut = {
      id: `cmt-demo-${Date.now()}`,
      author: s.username,
      author_kind: "staff",
      visibility: String(body.visibility ?? "public"),
      body_masked: String(body.body ?? ""),
      pii_level: "routine",
      hidden_for_review: false,
      discarded: false,
      created_at: new Date().toISOString(),
      review_item: null,
    };
    if (entry) {
      entry.comments.push(created);
      if (body.move_to_waiting) {
        entry.detail.status = { key: "waiting_on_requester", name: "Waiting on requester", color: "#85520b", kind: "active", is_completed: false };
        entry.detail.version += 1;
      }
    }
    return ok(clone(created));
  }

  const moveMatch = path.match(/^\/api\/lifecycle\/tickets\/([^/]+)\/move$/);
  if (method === "POST" && moveMatch) {
    const id = decodeURIComponent(moveMatch[1]);
    const entry = s.tickets.get(id);
    const target = s.workflow.statuses.find((st) => st.id === body.status_id);
    if (entry && target) {
      const before = entry.detail.status.name;
      entry.detail.status = {
        key: target.key,
        name: target.name,
        color: target.color,
        kind: target.kind,
        is_completed: target.kind === "completed",
      };
      if (target.kind === "completed") {
        entry.detail.resolved_at = new Date().toISOString();
        entry.detail.stage = "resolve";
      }
      if (body.reply)
        entry.comments.push({
          id: `cmt-demo-${Date.now()}`,
          author: s.username,
          author_kind: "staff",
          visibility: "public",
          body_masked: String(body.reply),
          pii_level: "routine",
          hidden_for_review: false,
          discarded: false,
          created_at: new Date().toISOString(),
          review_item: null,
        });
      entry.detail.version += 1;
      entry.transfers.unshift({
        id: `xf-demo-${Date.now()}`,
        trigger: "manual",
        state: "completed",
        failure_reason: "",
        before_status_name: before,
        after_status_name: target.name,
        actor_username: s.username,
        created_at: new Date().toISOString(),
      });
    }
    return ok({ waiting_transform: false });
  }

  const takeMatch = path.match(/^\/api\/tickets\/([^/]+)\/take$/);
  if (method === "POST" && takeMatch) {
    const id = decodeURIComponent(takeMatch[1]);
    const entry = s.tickets.get(id);
    if (entry) {
      entry.detail.assignee = s.username;
      entry.detail.may_take = false;
      entry.detail.version += 1;
    }
    return ok({ ok: true });
  }

  const putBackMatch = path.match(/^\/api\/tickets\/([^/]+)\/put-back$/);
  if (method === "POST" && putBackMatch) {
    const entry = s.tickets.get(decodeURIComponent(putBackMatch[1]));
    if (entry) {
      entry.detail.assignee = null;
      entry.detail.may_take = true;
      entry.detail.version += 1;
    }
    return ok({ ok: true });
  }

  const revealMatch = path.match(/^\/api\/tickets\/([^/]+)\/pii\/reveal$/);
  if (method === "POST" && revealMatch) {
    return ok({
      placeholder: String(body.placeholder ?? "[EMAIL_1]"),
      value: "minh.nguyen@company.example",
      shown_until: isoOffset(5),
    });
  }

  const execRunbookMatch = path.match(/^\/api\/itsm\/review-items\/([^/]+)\/execute$/);
  if (method === "POST" && execRunbookMatch) {
    const entry = s.tickets.get(DEMO_IDS.workTicket);
    if (entry?.runbookPanel) {
      entry.runbookPanel.executions.push({
        id: `exec-demo-${Date.now()}`,
        runbook_id: entry.runbookPanel.runbook_id ?? "RB-UNLOCK-ACCOUNT",
        runbook_title: entry.runbookPanel.runbook?.title ?? "Unlock account",
        executor: "keycloak",
        state: "succeeded",
        attempt: 1,
        payload: (body.payload as Record<string, unknown>) ?? { target_username: "linh.tran" },
        executed_payload: (body.payload as Record<string, unknown>) ?? { target_username: "linh.tran" },
        executed_by: s.username,
        approved_by: "manager1",
        second_approver: null,
        external_ref: "demo-keycloak-unlock-001",
        error: "",
        result: { unlocked: true },
        executed_at: new Date().toISOString(),
        started_at: new Date().toISOString(),
        finished_at: new Date().toISOString(),
        awaiting_until: null,
        resolved_by: null,
        resolved_at: null,
        resolution_note: "",
      });
    }
    return ok({ ok: true });
  }

  const planMatch = path.match(/^\/api\/plans\/[^/]+\/versions\/\d+\/(approve|live|retire)$/);
  if (method === "POST" && planMatch) {
    s.planPhase = planMatch[1] === "approve" ? "watching" : planMatch[1] === "live" ? "live" : "stopped";
    return ok(buildPlans(s.planPhase, s.username)[0]);
  }
  if (method === "POST" && /^\/api\/plans\/[^/]+\/versions$/.test(path)) {
    s.planPhase = "draft";
    return ok(buildPlans(s.planPhase, s.username)[0]);
  }
  if (method === "POST" && path === "/api/plans/loops") {
    s.planRunAt = Date.now();
    return ok(buildPlanRun(s.planRunAt, s.username));
  }
  if (method === "POST" && path === "/api/plans/preview") {
    const guarded = Array.isArray(body.context) && body.context.length > 0;
    const preview: PlanPreviewOut = {
      problems: [],
      tickets: 96,
      right: 31,
      wrong: guarded ? 0 : 4,
      missed: 3,
      wrong_tickets: [],
      idle: [],
    };
    return ok(preview);
  }

  if (method === "PUT" && path === "/api/me/availability") {
    const next = Boolean(body.is_available);
    s.availability.memberships = s.availability.memberships.map((m) => ({ ...m, is_available: next }));
    return ok(clone(s.availability));
  }

  if (method === "POST" && path === "/api/me/leaves") {
    const leave: LeaveOut = {
      id: `leave-demo-${Date.now()}`,
      user: s.username,
      starts_on: String(body.starts_on ?? dateOffset(7)),
      ends_on: String(body.ends_on ?? dateOffset(8)),
      note: String(body.note ?? ""),
    };
    s.availability.leaves.push(leave);
    return ok(clone(leave));
  }

  const delLeaveMatch = path.match(/^\/api\/me\/leaves\/([^/]+)$/);
  if (method === "DELETE" && delLeaveMatch) {
    const id = decodeURIComponent(delLeaveMatch[1]);
    s.availability.leaves = s.availability.leaves.filter((l) => l.id !== id);
    return ok(undefined);
  }

  if (method === "POST" && path === "/api/notifications/read-all") {
    const now = new Date().toISOString();
    s.inbox.unread = 0;
    s.inbox.items = s.inbox.items.map((n) => ({ ...n, read_at: n.read_at ?? now }));
    return ok(undefined);
  }

  // Catch-all for any other mutation during a guide: simulate success safely without hitting core-api.
  return ok({});
}
