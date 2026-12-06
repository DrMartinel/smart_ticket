// Shapes the lifecycle endpoints return, and the canvas's connection-point geometry.

import type { EventRuleOut, IdleTimerOut, WorkflowTriggerOut } from "@/lib/types/generated";

export type StatusKind = "backlog" | "active" | "completed";

export const STATUS_KINDS: StatusKind[] = ["backlog", "active", "completed"];

export const KIND_LABEL: Record<StatusKind, string> = {
  backlog: "Not started",
  active: "In progress",
  completed: "Resolved",
};

export const KIND_HINT: Record<StatusKind, string> = {
  backlog: "not picked up yet; no SLA clock runs",
  active: "someone is working on it; SLA clocks run",
  completed: "the ticket is resolved and its SLA stops",
};

export interface Action {
  id?: string;
  action: string;
  params: Record<string, string>;
  position: "before" | "after" | "both";
  is_active: boolean;
}

export interface Rule {
  id?: string;
  field_id: string;
  rule: string;
  params: Record<string, string>;
  is_active: boolean;
}

export interface Status {
  id: string;
  workflow_id: string;
  key: string;
  name: string;
  color: string;
  order: number;
  coordinates: string | null;
  kind: StatusKind;
  is_pipeline: boolean;
  actions: Action[];
}

export type Point = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8";

export interface Transition {
  id: string;
  workflow_id: string;
  from_status_id: string;
  to_status_id: string;
  name: string;
  point_start: Point;
  point_end: Point;
  is_bidirectional: boolean;
  rules: Rule[];
  actions: Action[];
}

export interface FieldEvent {
  id?: string;
  event: string;
  params: Record<string, string>;
  is_active: boolean;
  actions: Action[];
}

export interface Field {
  id: string;
  workflow_id: string;
  name: string;
  field_type: string;
  options: string[];
  order: number;
  rules: Omit<Rule, "field_id">[];
  events: FieldEvent[];
}

export interface Workflow {
  id: string;
  name: string;
  description: string;
  transition_policy: "strict" | "open";
  is_default: boolean;
  updated_at: string;
  triggers: WorkflowTriggerOut[];
}

export interface WorkflowDetail extends Workflow {
  statuses: Status[];
  transitions: Transition[];
  fields: Field[];
  event_rules?: EventRuleOut[];
  idle_timers?: IdleTimerOut[];
}

export interface ActionParam {
  name: string;
  description: string;
  type: string;
  required: boolean;
}

export interface Catalog {
  field_types: string[];
  rules: { code: string; name: string; description: string; err_message: string; params: string[]; field_types: string[] }[];
  events: { code: string; name: string; description: string; params: string[] }[];
  actions: { code: string; name: string; description: string; blocking: boolean; phases: string[]; params: ActionParam[] }[];
  variables: Record<string, string>;
}

export const POINTS: Point[] = ["1", "2", "3", "4", "5", "6", "7", "8"];

// Clockwise from top-left: which side each point sits on, and how far along it.
export const POINT_PLACEMENT: Record<Point, { side: "top" | "right" | "bottom" | "left"; at: number }> = {
  "1": { side: "top", at: 25 },
  "2": { side: "top", at: 75 },
  "3": { side: "right", at: 25 },
  "4": { side: "right", at: 75 },
  "5": { side: "bottom", at: 75 },
  "6": { side: "bottom", at: 25 },
  "7": { side: "left", at: 75 },
  "8": { side: "left", at: 25 },
};

export function parseCoordinates(coordinates: string | null): { x: number; y: number } | null {
  if (!coordinates) return null;
  const [x, y] = coordinates.split("|").map(Number);
  return Number.isFinite(x) && Number.isFinite(y) ? { x, y } : null;
}

export const PALETTE = ["#6b665c", "#2d4f78", "#ef0032", "#2f6b45", "#85520b", "#a3271c", "#6a3d8a", "#0f6f7a"];

export interface StatusBrief {
  id: string;
  key: string;
  name: string;
  color: string;
  kind: StatusKind;
  is_pipeline: boolean;
}

/** One rule a ticket's field must meet before a move. */
export interface MoveNeed {
  field_id: string;
  rule: string;
  params: Record<string, unknown>;
  is_met: boolean;
}

/** A status a ticket may move to now. */
export interface TicketMove {
  status: StatusBrief;
  transition_id: string | null;
  transition_name: string | null;
  rule_count: number;
  needs: MoveNeed[];
  is_usual: boolean;
  /** Its actions must succeed before the ticket moves, so no message can go with it. */
  waits: boolean;
  /** What else the move does: a new owner, a message to the customer, an email. */
  effects?: { kind: "owner" | "customer" | "email"; text: string }[];
}

export interface TicketField {
  id: string;
  name: string;
  field_type: string;
  options: string[];
  order: number;
  rules: { id?: string; rule: string; params: Record<string, unknown>; is_active: boolean }[];
}

export interface TicketFieldValue {
  field_id: string;
  field_name: string;
  value: unknown;
}

/** A ticket's place in its workflow. */
export interface TicketLifecycle {
  status: string;
  workflow_id: string | null;
  workflow_name: string | null;
  workflow_status: StatusBrief | null;
  version: number;
  waiting_transform: boolean;
  fields: TicketField[];
  field_values: TicketFieldValue[];
  map: { status: StatusBrief; side: StatusBrief[] }[];
}

/** One status change in a ticket's history. */
export interface TicketTransfer {
  id: string;
  trigger: string;
  state: string;
  failure_reason: string;
  committed_at: string | null;
  before_status_name: string | null;
  after_status_name: string | null;
  actor_username: string | null;
  created_at: string;
}

export const WAITING_ON_REQUESTER = "waiting_on_requester";

/** The fields a move still needs, or every field its rules name. */
export function fieldsOf(move: TicketMove, fields: TicketField[], which: "unmet" | "all"): TicketField[] {
  const ids = new Set(move.needs.filter((n) => which === "all" || !n.is_met).map((n) => n.field_id));
  return fields.filter((f) => ids.has(f.id));
}

/** Whether a move asks for something first: fields, a question, a confirmation, or the last stage. */
export function needsForm(move: TicketMove, canReply: boolean): boolean {
  return (
    move.status.kind === "completed" ||
    move.needs.some((n) => !n.is_met) ||
    Boolean(move.effects?.length) ||
    (canReply && !move.waits && move.status.key === WAITING_ON_REQUESTER)
  );
}

/** A move's name on a button. */
export function moveName(move: TicketMove): string {
  return move.transition_name || `Move to ${move.status.name}`;
}

// ── Workflow simulator ──

export type SimSlaState = "not_started" | "running" | "paused" | "stopped";

export interface SimTicketState {
  public_id: string;
  subject: string;
  body: string;
  category: string | null;
  branch: string | null;
  priority: "P1" | "P2" | "P3" | "P4";
  assigned_team: string | null;
  assignee: string | null;
  reporter: string;
  reporter_email: string;
  customer_tier: string;
  routing_reason_code: string | null;
  held_by_security: boolean;
  text_withheld: boolean;
  status_id: string | null;
  status_key: string | null;
  status_name: string | null;
  status_kind: string | null;
  sla_state: SimSlaState;
  fields: Record<string, unknown>;
  timer_occurrences: Record<string, number>;
  visited_status_ids: string[];
  traversed_transition_ids: string[];
}

export interface SimTriggerMatch {
  matched_this_workflow: boolean;
  selected_workflow_id: string | null;
  selected_workflow_name: string | null;
  selected_by: string;
  matched_trigger_id: string | null;
  tied_workflow_ids: string[];
  explanation: string;
}

export interface SimRuleCheck {
  field_id: string;
  field_name: string;
  rule: string;
  params: Record<string, unknown>;
  passed: boolean;
  message: string;
}

export interface SimMoveOption {
  status_id: string;
  status_key: string;
  status_name: string;
  status_color: string;
  status_kind: StatusKind;
  pauses_sla: boolean;
  transition_id: string | null;
  transition_name: string | null;
  direction: string | null;
  is_usual: boolean;
  allowed: boolean;
  waits: boolean;
  rules: SimRuleCheck[];
  effects: { kind: string; text: string }[];
}

export interface SimArmedTimer {
  id: string;
  status_key: string;
  business_minutes: number;
  repeat: boolean;
  next_occurrence: number;
}

export type SimTraceKind =
  | "entry"
  | "rule_check"
  | "field_update"
  | "field_event"
  | "status_change"
  | "sla_change"
  | "action"
  | "event_emitted"
  | "event_rule"
  | "warning"
  | "error";

export type SimTraceStatus = "info" | "pass" | "fail" | "warn" | "dry_run";

export interface SimTraceEntry {
  kind: SimTraceKind;
  title: string;
  detail: string;
  status: SimTraceStatus;
  phase: string | null;
  data: Record<string, unknown>;
}

export interface SimulateRequest {
  command: "init" | "move" | "set_fields" | "fire_event" | "fire_idle_timer";
  state: Partial<SimTicketState>;
  target_status_id?: string | null;
  field_updates?: Record<string, unknown>;
  event_name?: string | null;
  event_data?: Record<string, unknown>;
  timer_id?: string | null;
  simulate_before_abort?: boolean;
}

export interface SimulateResponse {
  state: SimTicketState;
  trigger_match: SimTriggerMatch;
  moves: SimMoveOption[];
  armed_timers: SimArmedTimer[];
  trace: SimTraceEntry[];
}

export interface WorkflowCanvasSimulation {
  currentStatusId: string | null;
  slaState: SimSlaState;
  visitedStatusIds: string[];
  traversedTransitionIds: string[];
  availableMoves: SimMoveOption[];
  matchedTriggerId: string | null;
  matchedThisWorkflow: boolean;
  onMoveToStatus: (statusId: string) => void;
}
