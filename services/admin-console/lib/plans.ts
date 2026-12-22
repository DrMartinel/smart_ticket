// Plain words for runbook plans (F23): their states, conditions, results and refusals.

import { ApiError } from "@/lib/api";
import type { PlanIntentionOut, PlanOut } from "@/lib/types/generated";

export type Predicate = { belief: string; op: string; value?: unknown };
export type Tone = "neutral" | "info" | "warn" | "ok" | "danger";

/** "start_stopped_server" → "Start stopped server". */
export function planName(code: string): string {
  const words = code.replace(/_/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const STATE: Record<string, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  shadow: { label: "Watching only", tone: "info" },
  live: { label: "Live", tone: "ok" },
  retired: { label: "Stopped", tone: "neutral" },
};

export const GOAL: Record<string, string> = {
  server_running: "Starts a customer's stopped server",
};

export const RESULT: Record<string, { label: string; tone: Tone }> = {
  shadow: { label: "Would have started it", tone: "info" },
  pending: { label: "Starting", tone: "neutral" },
  sent: { label: "Checking the result", tone: "neutral" },
  succeeded: { label: "Server running", tone: "ok" },
  goal_not_reached: { label: "Not confirmed running", tone: "danger" },
  send_failed: { label: "Could not start it", tone: "danger" },
  outcome_unknown: { label: "Result unknown", tone: "warn" },
};

const FAILED = new Set(["goal_not_reached", "send_failed", "outcome_unknown"]);

/** Whether a failed start's ticket is still waiting for someone. */
export const needsPerson = (i: PlanIntentionOut) => FAILED.has(i.state) && !i.ticket_done;

/** What a person does about each failed start. */
export const TODO: Record<string, string> = {
  goal_not_reached: "Check the server",
  send_failed: "Start it yourself",
  outcome_unknown: "Check it before starting it",
};

export const BELIEF: Record<string, string> = {
  "server.status": "Server status",
  "server.state.concern": "Server condition",
  "server.fault.present": "The cloud reports a fault",
  "server.host_up": "The server's host is up",
  "server.error_logs.total": "Server log error count",
  "context.health.concern": "Cloud health",
  "context.changes.concern": "Result of recent changes",
  "resource.source": "How the ticket names the server",
  "run.servers_linked": "Server count on the ticket",
};

export const BELIEF_HINT: Record<string, string> = {
  "context.health.concern": "Whether the cloud's own services are healthy.",
  "context.changes.concern": "Whether recent changes to the customer's projects failed.",
  "server.error_logs.total": "How many error lines the server logged shortly before the ticket.",
  "resource.source": "How the system knows which server the ticket is about.",
  "run.servers_linked": "How many servers the ticket is about.",
};

// What the fixed rules already require, so a condition on it adds nothing.
export const ALWAYS_CHECKED = new Set([
  "server.status",
  "server.state.concern",
  "server.fault.present",
  "server.host_up",
]);

export const OP: Record<string, string> = {
  eq: "is",
  ne: "is not",
  in: "is one of",
  not_in: "is none of",
  is_true: "is true",
  is_false: "is false",
  lte: "is at most",
  gte: "is at least",
};

const VALUE: Record<string, string> = {
  none: "OK",
  warn: "Warning",
  danger: "Problem",
  unknown: "couldn't be checked",
  unread: "couldn't be checked",
  SHUTOFF: "stopped",
  ACTIVE: "running",
  true: "yes",
  false: "no",
  picked: "chosen by the customer",
  named: "named in the text",
  help_box: "chosen in the help form",
  attached: "attached to another resource",
  linked: "related to another resource",
  every_server: "not named",
  "up to 0": "none",
  "up to 1": "one at most",
  "above every bound": "above every limit",
};

export const valueLabel = (value: string): string => VALUE[value] ?? value;

const BOUND: Record<string, string> = { no_error_lines: "0 lines", one_server: "1 server" };
const BOUND_OF: Record<string, string> = {
  "server.error_logs.total": "no_error_lines",
  "run.servers_linked": "one_server",
};

export function boundLabel(bound: string, limit?: number): string {
  return BOUND[bound] ?? (limit === undefined ? bound : `${limit}`);
}

/** The bounds that make sense for a belief: its own when it has one, else all of them. */
export function boundsFor(belief: string, bounds: string[]): string[] {
  const own = BOUND_OF[belief];
  return own && bounds.includes(own) ? [own] : bounds;
}

/** How a condition compares, in words; a list of one reads as "is" or "is not". */
export function opLabel(p: Predicate): string {
  const one = Array.isArray(p.value) && p.value.length === 1;
  return OP[one && p.op === "in" ? "eq" : one && p.op === "not_in" ? "ne" : p.op] ?? p.op;
}

/** A condition's values in words. */
export function valuesOf(p: Predicate): string[] {
  if (p.value === undefined) return [];
  if (Array.isArray(p.value)) return p.value.map((v) => valueLabel(String(v)));
  if (typeof p.value === "object" && p.value !== null && "threshold" in p.value)
    return [boundLabel((p.value as { threshold: string }).threshold)];
  return [valueLabel(String(p.value))];
}

export const SPLIT: Record<string, string> = {
  train: "Older tickets",
  validation: "Recent tickets",
  holdout: "Newest tickets (final test)",
};

export const LOOP_STATE: Record<string, { label: string; tone: Tone }> = {
  queued: { label: "Waiting to start", tone: "neutral" },
  running: { label: "Working on it", tone: "info" },
  done: { label: "Finished", tone: "ok" },
  failed: { label: "Failed", tone: "danger" },
};

export const LOOP_STOP: Record<string, string> = {
  perfect: "No wrong starts were left to fix.",
  no_gain: "The last attempt was no better, so it stopped.",
  round_cap: "It used all its attempts.",
  too_few_cases: "There are not enough resolved tickets to learn from yet.",
  drafter_failed: "The AI did not answer. Your plan is unchanged; try again later.",
};

function strings(details: unknown): string[] {
  if (Array.isArray(details)) return details.flatMap(strings);
  if (typeof details === "string")
    return [details.replace(/^predicate (\d+): /, (_, i) => `Condition ${Number(i) + 1}: `)];
  if (details && typeof details === "object")
    return Object.values(details).flatMap((v) => (Array.isArray(v) ? strings(v) : []));
  return [];
}

/** What a refused request tells the person: what happened, then each reason once. */
export function refusal(err: unknown): string[] {
  if (!(err instanceof ApiError)) return ["Couldn't save. Check your connection and try again."];
  const reasons = [...new Set(strings(err.details))];
  const head = err.message.charAt(0).toUpperCase() + err.message.slice(1);
  return [head, ...reasons.filter((r) => !err.message.includes(r))];
}

/** Whether a draft's newest test on past tickets did not pass. */
export function failedTest(plan: PlanOut): boolean {
  const newest = new Map<string, PlanOut["evaluations"][number]>();
  for (const e of plan.evaluations) {
    const seen = newest.get(e.split);
    if (!seen || e.created_at > seen.created_at) newest.set(e.split, e);
  }
  return plan.state === "draft" && [...newest.values()].some((e) => !e.passed);
}

export interface PlanGroup {
  code: string;
  goal: string;
  live: PlanOut | null;
  /** Drafts and versions in shadow, newest first. */
  next: PlanOut[];
  stopped: PlanOut[];
  /** The version a new one starts from. */
  latest: PlanOut;
}

const rank = (g: PlanGroup) => (g.live ? 0 : g.next.some((p) => p.state === "shadow") ? 1 : g.next.length ? 2 : 3);

/** The versions by plan: live plans first, plans with nothing running last. */
export function groupPlans(plans: PlanOut[]): PlanGroup[] {
  const codes = [...new Set(plans.map((p) => p.code))];
  return codes
    .map((code) => {
      const all = plans.filter((p) => p.code === code).sort((a, b) => b.version - a.version);
      const active = all.filter((p) => p.state !== "retired");
      return {
        code,
        goal: all[0].goal,
        live: all.find((p) => p.state === "live") ?? null,
        next: active.filter((p) => p.state !== "live"),
        stopped: all.filter((p) => p.state === "retired"),
        latest: active[0] ?? all[0],
      };
    })
    .sort((a, b) => rank(a) - rank(b));
}

/** The version to act on next: one ready to turn live, else the newest that isn't live. */
export function nextVersion(group: PlanGroup): PlanOut | null {
  return group.next.find((p) => p.state === "shadow" && !p.blockers?.length) ?? group.next[0] ?? null;
}

export const STEPS = ["Write", "Test", "Watch", "Live"] as const;

/** Where a version stands on `STEPS`. */
export function stepOf(plan: PlanOut): number {
  return { draft: 1, shadow: 2, live: 3 }[plan.state] ?? 0;
}

const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** What a watching version still waits for: "9 days and 12 matching tickets to go". */
export function leftToWatch(plan: PlanOut): string {
  const { done, total } = watchedDays(plan);
  const days = total - done;
  const matches = Math.max(0, (plan.record?.needed ?? 0) - (plan.record?.right ?? 0));
  const parts = [days > 0 && count(days, "day"), matches > 0 && count(matches, "matching ticket")].filter(Boolean);
  return parts.length ? `${parts.join(" and ")} to go` : "";
}

const DAY_MS = 86_400_000;

/** Whole days a version has watched, and how many it must. */
export function watchedDays(plan: PlanOut, now = Date.now()): { done: number; total: number } {
  if (!plan.shadow_started_at || !plan.shadow_ends_at) return { done: 0, total: 0 };
  const start = new Date(plan.shadow_started_at).getTime();
  const total = Math.round((new Date(plan.shadow_ends_at).getTime() - start) / DAY_MS);
  return { done: Math.min(total, Math.max(0, Math.floor((now - start) / DAY_MS))), total };
}
