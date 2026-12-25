// Plain words for runbook plans (F23): their states, conditions, results and refusals.

import { ApiError } from "@/lib/api";
import type { Stage } from "@/components/StageBar";
import type { BeliefOut, PlanIntentionOut, PlanLoopRunOut, PlanOut, PlanReadinessOut } from "@/lib/types/generated";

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

/** What a plan of each goal does, in words. */
export const FIX: Record<string, { name: string; short: string; live: string; checks: string[] }> = {
  server_running: {
    name: "Start the server",
    short: "Start it",
    live: "It will start customers' stopped servers without asking, in your name.",
    checks: ["The server is stopped, with no fault", "Nobody turned it off on purpose"],
  },
  server_recovered: {
    name: "Reboot the server",
    short: "Reboot it",
    live: "It will reboot customers' crashed servers without asking, in your name. Unsaved data on them is lost.",
    checks: ["The server has crashed, but its host is up", "Nobody turned it off on purpose"],
  },
};

/** The fixed safety checks of a plan of `goal`. */
export const safetyChecks = (goal: string): string[] => [
  ...(FIX[goal]?.checks ?? []),
  "The customer named or picked it",
  "It is the first time the ticket reaches staff",
  "No security hold or mass incident",
  "No plan ran on it in the last hour",
];

export const RESULT: Record<string, { label: string; tone: Tone }> = {
  shadow: { label: "Would have run", tone: "info" },
  pending: { label: "Sending the fix", tone: "neutral" },
  sent: { label: "Checking the result", tone: "neutral" },
  succeeded: { label: "Server running", tone: "ok" },
  goal_not_reached: { label: "Not confirmed running", tone: "danger" },
  send_failed: { label: "Could not run", tone: "danger" },
  outcome_unknown: { label: "Result unknown", tone: "warn" },
};

/** Whether a failed start is still waiting for someone. */
export const needsPerson = (i: PlanIntentionOut) => Boolean(i.needs_person);

/** Whether a live version can start servers now. */
export const canAct = (live: PlanOut, automationOn: boolean, runbookOn: boolean) =>
  automationOn && runbookOn && !live.cannot_act;

/** The facts its past starts never agreed on, each of which keeps a tested version from acting. */
export const neverSeen = (plan: PlanOut): string[] =>
  plan.state === "draft" ? [] : Object.keys(plan.covered ?? {}).filter((belief) => plan.covered[belief].length === 0);

/** What a person does about each failed start. */
export const TODO: Record<string, string> = {
  goal_not_reached: "Check the server",
  send_failed: "Fix it yourself",
  outcome_unknown: "Check it before you fix it",
};

export const BELIEF: Record<string, string> = {
  "server.status": "Server status",
  "server.state.concern": "Server condition",
  "server.fault.present": "The cloud reports a fault",
  "server.host_up": "The server's host is up",
  "server.error_logs.total": "Server log error count",
  "context.health.concern": "Cloud services",
  "context.changes.concern": "Recent changes",
  "resource.source": "How the ticket names the server",
  "run.servers_linked": "Server count on the ticket",
  "server.cpu.peak": "Highest CPU use",
  "server.cpu.latest": "Latest CPU use",
  "server.memory.peak": "Highest memory use",
  "server.memory.latest": "Latest memory use",
  "server.minutes_since_change": "Minutes since its status changed",
  "server.alerts.count": "Number of alerts",
  "server.alerts.concern": "Alerts on the server",
  "context.history.tickets": "Number of recent tickets",
  "context.account.concern": "Cloud account",
  "context.quota.concern": "Quota",
  "context.access.concern": "Access and API keys",
  "context.security.concern": "Refused requests",
  "context.request.concern": "The request in the ticket",
};

// The facts a condition may check, grouped as the form lists them; any other the catalog names
// comes last.
export const BELIEF_GROUPS: { label: string; beliefs: string[] }[] = [
  {
    label: "Server",
    beliefs: [
      "server.status",
      "server.state.concern",
      "server.fault.present",
      "server.host_up",
      "server.cpu.peak",
      "server.cpu.latest",
      "server.memory.peak",
      "server.memory.latest",
      "server.error_logs.total",
      "server.alerts.concern",
      "server.alerts.count",
      "server.minutes_since_change",
    ],
  },
  {
    label: "Ticket",
    beliefs: ["resource.source", "run.servers_linked", "context.history.tickets", "context.request.concern"],
  },
  {
    label: "Customer",
    beliefs: [
      "context.account.concern",
      "context.quota.concern",
      "context.access.concern",
      "context.security.concern",
      "context.changes.concern",
    ],
  },
  { label: "Cloud", beliefs: ["context.health.concern"] },
];

/** What a fact covers beyond its name. */
const SCOPE: Record<string, string> = {
  "context.health.concern": "Read when the ticket arrived.",
  "context.changes.concern": "Every change in the customer's projects.",
  "context.history.tickets": "Other tickets about this server or its project.",
  "server.cpu.latest": "Read when the ticket arrived.",
  "server.memory.latest": "Read when the ticket arrived.",
  "server.alerts.count": "Read when the ticket arrived.",
  "server.alerts.concern": "Read when the ticket arrived.",
  "server.minutes_since_change": "How long it had been stopped.",
  "run.servers_linked": "How many servers the ticket is about.",
  "resource.source": "How we know which server the ticket is about.",
};

/** The period before the ticket a fact covers, in words; empty for one read at a single moment. */
export function periodOf(belief: BeliefOut | undefined): string {
  const minutes = belief?.lookback_minutes ?? 0;
  if (!minutes) return "";
  const [n, unit] =
    minutes % 1440 === 0 ? [minutes / 1440, "day"] : minutes % 60 === 0 ? [minutes / 60, "hour"] : [minutes, "minute"];
  return n === 1 ? `In the ${unit} before the ticket.` : `In the ${n} ${unit}s before the ticket.`;
}

/** What a condition on a fact covers: its scope, its period, and whether some tickets lack it. */
export const notesOn = (belief: BeliefOut): string[] =>
  [
    SCOPE[belief.name] ?? "",
    periodOf(belief),
    belief.on_demand ? "Only checked on some tickets. The rest are left for a person." : "",
  ].filter(Boolean);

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
  read: "any value",
  "up to 0": "none",
  "up to 1": "one at most",
  "above every bound": "above every limit",
};

// What each verdict means for the fact it is about: only the ones core-api can give.
const VERDICT: Record<string, Record<string, string>> = {
  "context.health.concern": {
    none: "all running, no open incident",
    danger: "one is down or an incident is open",
  },
  "context.changes.concern": { none: "no change failed", warn: "at least one change failed" },
  "server.alerts.concern": { none: "no alert", warn: "a warning alert", danger: "a critical alert" },
  "context.account.concern": { none: "active", danger: "suspended" },
  "context.quota.concern": { none: "below every limit", warn: "at a limit" },
  "context.access.concern": { none: "no expired key or refused request", warn: "an expired key or a refused request" },
  "context.security.concern": { none: "no burst from one address", danger: "a burst from one address" },
  "context.request.concern": { none: "it did not fail", warn: "it failed" },
};

/** A value in words, for the fact it is about. */
export const valueLabel = (value: string, belief = ""): string => VERDICT[belief]?.[value] ?? VALUE[value] ?? value;

/** The values a fact can really have, and any a stored condition holds. */
export function valuesFor(belief: BeliefOut, held: string[]): string[] {
  const means = VERDICT[belief.name];
  const real = means ? belief.values.filter((v) => v in means) : belief.values;
  return [...real, ...held.filter((v) => !real.includes(v))];
}

const BOUND: Record<string, string> = { no_error_lines: "0", one_server: "1" };

const PERCENT = new Set(["server.cpu.peak", "server.cpu.latest", "server.memory.peak", "server.memory.latest"]);

/** A share from 0 to 1 as a percentage, to one decimal. */
export const asPercent = (share: number): number => Math.round(share * 1000) / 10;

/** The number a condition compares with, typed or a preset; undefined while none is. */
export function limitOf(p: Predicate, bounds: Record<string, number>): number | undefined {
  const value = p.value as { threshold?: string; number?: number } | undefined;
  if (typeof value?.number === "number") return value.number;
  return value?.threshold === undefined ? undefined : bounds[value.threshold];
}

/** Whether a condition has its value: a ticked one at least, or a limit in range. */
export function isFinished(p: Predicate): boolean {
  if (Array.isArray(p.value)) return p.value.length > 0;
  return !(typeof p.value === "object" && p.value !== null && "number" in p.value && p.value.number === null);
}

/** How a condition compares, in words; a list of one reads as "is" or "is not". */
export function opLabel(p: Predicate): string {
  const one = Array.isArray(p.value) && p.value.length === 1;
  if (p.op === "eq" && typeof p.value === "object") return "is exactly";
  return OP[one && p.op === "in" ? "eq" : one && p.op === "not_in" ? "ne" : p.op] ?? p.op;
}

/** A condition's values in words. */
export function valuesOf(p: Predicate): string[] {
  if (p.value === undefined) return [];
  if (Array.isArray(p.value)) return p.value.map((v) => valueLabel(String(v), p.belief));
  if (typeof p.value === "object" && p.value !== null) {
    const { threshold, number } = p.value as { threshold?: string; number?: number };
    if (threshold !== undefined) return [BOUND[threshold] ?? threshold];
    return [PERCENT.has(p.belief) ? `${asPercent(number ?? 0)}%` : `${number}`];
  }
  return [valueLabel(String(p.value), p.belief)];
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
  too_few_cases: "There are no solved tickets to learn from yet.",
  no_room: "The conditions you typed fill the plan, so there is no room for a suggestion.",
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

/** The version to act on next: the one furthest along, else the newest draft. */
export function nextVersion(group: PlanGroup): PlanOut | null {
  const watching = group.next.filter((p) => p.state === "shadow");
  return watching.find((p) => !p.blockers?.length) ?? watching[0] ?? group.next[0] ?? null;
}

export type PlanStage = "collect" | "draft" | "test" | "watch" | "live";

/** What a runbook goes through to run by itself, in order. */
export const STAGES: Stage<PlanStage>[] = [
  { key: "collect", name: "Collect tickets", about: "Staff run the runbook on tickets. A plan learns from the ones it fixed." },
  { key: "draft", name: "Draft", about: "The AI writes a first plan from those tickets. No server is touched." },
  { key: "test", name: "Test", about: "The plan is tried on solved tickets. No server is touched." },
  { key: "watch", name: "Watch", about: "It compares itself with your staff on new tickets. No server is touched." },
  { key: "live", name: "Go live", about: "It runs by itself. You can stop it any time." },
];

export interface Progress {
  label: string;
  done: number;
  needed: number;
}

/** What a stage still waits for, as counts. */
export function progressOf(plan: PlanOut, stage: PlanStage, readiness: PlanReadinessOut | null): Progress[] {
  if (readiness && needsTickets(plan, readiness))
    return [
      { label: "Tickets where it was the right fix", done: readiness.right, needed: readiness.right_needed },
      { label: "Tickets where it was the wrong fix", done: readiness.wrong, needed: readiness.wrong_needed },
    ];
  if (stage === "watch") {
    const { done, total } = watchedDays(plan);
    return [
      { label: "Days watched", done, needed: total },
      { label: "Tickets where it matched your staff", done: plan.record?.right ?? 0, needed: plan.record?.needed ?? 0 },
    ];
  }
  return [];
}

/** Whether the newest test would have started a server it should not have. */
export const madeMistake = (plan: PlanOut): boolean => failedTest(plan) && Boolean(plan.made_mistake);

/** Where a version stands on `STAGES`. */
export function stageOf(plan: PlanOut): PlanStage {
  if (plan.state === "live") return "live";
  if (plan.state === "shadow") return plan.blockers?.length ? "watch" : "live";
  return "test";
}

/** Whether a draft waits for more solved tickets before it can be tested. */
export const needsTickets = (plan: PlanOut, readiness: PlanReadinessOut | null): boolean =>
  plan.state === "draft" && readiness !== null && !readiness.can_test && !madeMistake(plan);

/** Where a runbook with no plan stands on `STAGES`. */
export const stageBeforePlan = (readiness: PlanReadinessOut): PlanStage => (readiness.can_draft ? "draft" : "collect");

/** Whether a failed test says nothing about the conditions, because there are none to loosen. */
const hadTooLittle = (plan: PlanOut): boolean =>
  plan.test_outcome === "more_tickets" || (!madeMistake(plan) && plan.context.length === 0);

export type TestStep =
  | "ready"
  | "running"
  | "run_failed"
  | "better"
  | "works"
  | "mistakes"
  | "failed_test"
  | "retest";

export interface Testing {
  step: TestStep;
  /** The newest run that started from the version. */
  run: PlanLoopRunOut | null;
}

/** How far a version is in its test on past tickets, from its plan's runs. */
export function testingOf(plan: PlanOut, loops: PlanLoopRunOut[]): Testing {
  const newest = loops
    .filter((l) => l.base_version === plan.version)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const testedAt = plan.evaluations.map((e) => e.created_at).sort().at(-1) ?? "";
  // A run older than the final test has nothing left to say.
  const run = newest && newest.created_at > testedAt ? newest : null;
  if (run?.state === "queued" || run?.state === "running") return { step: "running", run };
  if (run?.state === "failed") return { step: "run_failed", run };
  if (run?.suggested && !run.choice) return { step: "better", run };
  if (failedTest(plan)) return { step: hadTooLittle(plan) ? "retest" : "failed_test", run };
  if (run?.yours) return { step: run.yours.wrong > 0 || run.yours.right === 0 ? "mistakes" : "works", run };
  return { step: loops.some((l) => l.result_version === plan.version) ? "works" : "ready", run };
}

const DAY_MS = 86_400_000;

/** Whole days a version has watched, and how many it must. */
export function watchedDays(plan: PlanOut, now = Date.now()): { done: number; total: number } {
  if (!plan.shadow_started_at || !plan.shadow_ends_at) return { done: 0, total: 0 };
  const start = new Date(plan.shadow_started_at).getTime();
  const total = Math.round((new Date(plan.shadow_ends_at).getTime() - start) / DAY_MS);
  return { done: Math.min(total, Math.max(0, Math.floor((now - start) / DAY_MS))), total };
}
