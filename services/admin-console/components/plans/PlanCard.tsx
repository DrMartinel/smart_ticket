"use client";

// One runbook plan: what it is doing now with the one thing to do next, then the rule it follows.

import { CircleAlert, CircleCheck, Eye, FlaskConical, Hourglass, Pause, Rocket, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import StageBar from "@/components/StageBar";
import { Conditions, SAFETY_CHECKS, SafetyChecks } from "@/components/plans/Conditions";
import type { DetailTab } from "@/components/plans/PlanDetails";
import { Button } from "@/components/ui/button";
import { Finding } from "@/components/ui/finding";
import { Disclosure } from "@/components/ui/motion";
import {
  STAGES,
  STATE,
  canAct,
  failedTest,
  madeMistake,
  neverSeen,
  nextVersion,
  planName,
  progressOf,
  stageOf,
  type PlanGroup,
  type PlanStage,
  type Predicate,
  type Progress,
} from "@/lib/plans";
import type { PlanCatalogOut, PlanLoopRunOut, PlanOut, PlanReadinessOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

// How many other versions are named.
const OTHERS = 3;

export type PlanAction = "approve" | "live" | "retire" | "take-over";

export interface PlanRights {
  approver: boolean;
  manager: boolean;
  operator: boolean;
}

function Meters({ items }: { items: Progress[] }) {
  if (items.length === 0) return null;
  return (
    <dl className="grid gap-4 sm:grid-cols-2">
      {items.map((m) => {
        const full = m.done >= m.needed;
        return (
          <div key={m.label} className="flex flex-col gap-1.5">
            <div className="flex items-baseline justify-between gap-3">
              <dt className="text-sm text-muted-foreground">{m.label}</dt>
              <dd className={cn("num text-sm font-semibold whitespace-nowrap", full && "text-ok")}>{`${m.done} / ${m.needed}`}</dd>
            </div>
            <span aria-hidden className="h-1.5 overflow-hidden rounded-full bg-border">
              <span
                className={cn("block h-full rounded-full", full ? "bg-ok" : "bg-primary")}
                style={{ width: `${m.needed ? Math.min(100, (100 * m.done) / m.needed) : 100}%` }}
              />
            </span>
          </div>
        );
      })}
    </dl>
  );
}

/** A problem that needs a press, with its button. */
function Problem({ text, action }: { text: string; action?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <Finding tone="danger">{text}</Finding>
      {action}
    </div>
  );
}

/** How the newest suggestion run ended. */
function lastRun(run: PlanLoopRunOut): string {
  if (run.state === "failed" || run.stop === "drafter_failed") return "The last suggestion run failed";
  if (run.result_version != null) return `Version ${run.result_version} was suggested from past tickets`;
  if (run.stop === "no_room") return "No suggestion: your own conditions leave no room for more";
  if (run.stop === "too_few_cases") return "No suggestion: there are no solved tickets to learn from yet";
  return "No suggestion: nothing beat the current conditions";
}

/** Whether a failed test says nothing about the conditions, because there are none to loosen. */
const stale = (plan: PlanOut) => failedTest(plan) && !madeMistake(plan) && plan.context.length === 0;

const INK = { neutral: "text-muted-foreground", info: "text-primary", ok: "text-ok", warn: "text-warn", danger: "text-danger" };

interface Now {
  icon: LucideIcon;
  tone: keyof typeof INK;
  title: string;
  detail?: string;
  action?: ReactNode;
}

/** What the plan is doing, why, and the one press that moves it on. */
function Headline({ now, tour }: { now: Now; tour?: string }) {
  const Icon = now.icon;
  return (
    <div data-tour={tour} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
      <div className="flex min-w-0 flex-1 basis-72 items-start gap-3">
        <Icon aria-hidden className={cn("mt-0.5 size-6 shrink-0", INK[now.tone])} />
        <div className="min-w-0">
          <p className="text-lg leading-7 font-semibold">{now.title}</p>
          {now.detail && <p className="mt-0.5 max-w-prose text-sm text-muted-foreground">{now.detail}</p>}
        </div>
      </div>
      {now.action && <div className="flex flex-wrap items-center gap-2">{now.action}</div>}
    </div>
  );
}

function Part({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 sm:grid-cols-[6rem_1fr] sm:gap-4">
      <dt className="text-sm font-semibold">{name}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </div>
  );
}

export function PlanCard({
  group,
  loops,
  readiness,
  catalog,
  busy,
  automationOn,
  runbookOn,
  named,
  rights,
  onAct,
  onEdit,
  onImprove,
  onDetails,
  onFailures,
  onGuide,
}: {
  group: PlanGroup;
  loops: PlanLoopRunOut[];
  /** Null until it is known. */
  readiness: PlanReadinessOut | null;
  catalog: PlanCatalogOut | null;
  busy: boolean;
  automationOn: boolean;
  runbookOn: boolean;
  /** Whether to show the plan's name, for a runbook with several. */
  named: boolean;
  rights: PlanRights;
  onAct: (plan: PlanOut, action: PlanAction) => void;
  onEdit: (plan: PlanOut) => void;
  onImprove: (plan: PlanOut) => void;
  onDetails: (tab: DetailTab, version: number) => void;
  onFailures: () => void;
  /** Starts the guided tour; none when there is none to start. */
  onGuide?: () => void;
}) {
  const next = nextVersion(group);
  const live = group.live;
  const shown = live ?? next ?? group.latest;
  const others = group.next.filter((p) => p !== next);
  const working = loops.some((l) => l.state === "queued" || l.state === "running");
  const late = loops.some((l) => l.late);
  const newest = [...loops].sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const acting = live !== null && canAct(live, automationOn, runbookOn);

  const press = (label: string, onClick: () => void, variant: "default" | "outline" | "ghost" = "default") => (
    <Button size="sm" variant={variant} disabled={busy} onClick={onClick}>
      {label}
    </Button>
  );
  // While the runbook is off, turning it on is the first thing to do.
  const main = runbookOn ? "default" : "outline";

  /** What a version waiting to go live is doing. */
  const nowOf = (plan: PlanOut, stage: PlanStage): Now => {
    const why = press("See why", () => onDetails("tests", plan.version), "ghost");
    const fix = rights.manager && press("Fix conditions", () => onEdit(plan), main);
    if (stage === "collect")
      return {
        icon: Hourglass,
        tone: "neutral",
        title: "It needs more solved tickets",
        detail: "A ticket counts once it is solved and the customer had ticked “Let support start it for me”.",
      };
    if (stage === "test") {
      if (!readiness) return { icon: Hourglass, tone: "neutral", title: "Checking past tickets…" };
      if (stale(plan))
        return {
          icon: FlaskConical,
          tone: "info",
          title: "Test it again",
          detail: "The last test had too few tickets to judge it.",
          action: <>{why}{rights.approver && press("Test again", () => onAct(plan, "approve"), main)}</>,
        };
      if (failedTest(plan) && plan.test_outcome !== "more_tickets")
        return {
          icon: CircleAlert,
          tone: "danger",
          title: "It didn't pass the test",
          detail: madeMistake(plan)
            ? "It would have started servers your staff left alone. Make the conditions stricter."
            : "It matched too few past tickets. Make the conditions looser.",
          action: <>{why}{fix}</>,
        };
      const ready = { icon: FlaskConical, tone: "info" as const, detail: "It is tried on past tickets. No server is started." };
      if (!rights.approver) return { ...ready, title: "Ready. Ask a technician to test it" };
      return plan.test_outcome === "more_tickets"
        ? { ...ready, title: "Ready to test again", action: <>{why}{press("Test again", () => onAct(plan, "approve"), main)}</> }
        : { ...ready, title: "Ready to test", action: press("Test it", () => onAct(plan, "approve"), main) };
    }
    if (stage === "watch") {
      if (plan.blockers?.includes("wrong_picks"))
        return {
          icon: CircleAlert,
          tone: "danger",
          title: "It would have made a mistake",
          detail: "While watching, it picked a server your staff left alone.",
          action: <>{why}{fix}</>,
        };
      if (neverSeen(plan).length > 0)
        return {
          icon: CircleAlert,
          tone: "warn",
          title: "It can't act on any ticket",
          detail: "Its past starts were too different to say when acting is safe. Test a new version.",
          action: <>{press("See why", () => onDetails("when", plan.version), "ghost")}{fix}</>,
        };
      return runbookOn
        ? {
            icon: Eye,
            tone: "info",
            title: "Watching. Nothing for you to do",
            detail: "It compares itself with your staff on new tickets and starts nothing. You get a notice when it is ready.",
          }
        : { icon: Pause, tone: "warn", title: "Turn the runbook on, so it can watch" };
    }
    const ready = { icon: Rocket, tone: "ok" as const, detail: "It agreed with your staff every time. Once live, it starts servers by itself." };
    if (!rights.operator || !rights.approver) return { ...ready, title: "Ready. Ask a technician to turn it live" };
    return { ...ready, title: "Ready to go live", action: press("Turn live", () => onAct(plan, "live"), main) };
  };

  const liveNow = (plan: PlanOut): Now => ({
    icon: acting ? CircleCheck : Pause,
    tone: acting ? "ok" : "warn",
    title: acting ? "Live. It starts servers by itself" : "Live, but it starts nothing right now",
    detail: runbookOn ? undefined : "Turn the runbook on, so it can work.",
    action: rights.approver && (
      <Button
        size="sm"
        variant="outline"
        className="text-danger"
        data-tour="plan-stop"
        disabled={busy}
        onClick={() => onAct(plan, "retire")}
      >
        Stop
      </Button>
    ),
  });

  const track = (plan: PlanOut) => {
    const stage = stageOf(plan, readiness);
    return (
      <>
        <Headline now={nowOf(plan, stage)} tour="plan-next" />
        <StageBar
          stages={STAGES}
          stage={stage}
          label="Plan progress"
          tour="plan"
          className="border-y-0 py-0"
          notes={{ test: "Passed" }}
        />
        <Meters items={progressOf(plan, stage, readiness)} />
      </>
    );
  };

  const paused = !live && group.next.some((p) => p.paused_at);
  const fixing = next !== null && !live && failedTest(next) && !stale(next) && next.test_outcome !== "more_tickets";

  return (
    <article
      id={`plan-${group.code}`}
      className="flex scroll-mt-6 flex-col divide-y divide-border rounded-lg border border-border bg-card *:px-4 *:py-5 sm:*:px-5"
      data-tour="plan"
    >
      <h2 className={named ? "font-display text-lg font-semibold" : "sr-only"}>{planName(group.code)}</h2>

      {(paused || live?.cannot_act) && (
        <div className="flex flex-col gap-3">
          {paused && (
            <Problem
              text="It stopped itself after repeated failures. Start servers yourself for now."
              action={press("Show them", onFailures, "outline")}
            />
          )}
          {live?.cannot_act && (
            <Problem
              text={`It can't start anything: ${live.made_live_by ?? "its person"} no longer has access`}
              action={rights.approver && rights.operator && press("Take it over", () => onAct(live, "take-over"))}
            />
          )}
        </div>
      )}

      {live && (
        <div className="flex flex-col gap-5">
          <Headline now={liveNow(live)} />
          {!next && (
            <StageBar stages={STAGES} stage="done" label="Plan progress" tour="plan" className="border-y-0 py-0" />
          )}
          {live.results && (
            <dl className="flex flex-wrap gap-x-8 gap-y-2">
              {[
                { label: "Started", n: live.results.started, tone: "" },
                { label: "Running again", n: live.results.worked, tone: "text-ok" },
                {
                  label: "Needed a person",
                  n: live.results.needs_person,
                  tone: live.results.needs_person ? "text-danger" : "",
                },
              ].map((f) => (
                <div key={f.label} className="flex items-baseline gap-1.5">
                  <dd className={cn("num text-lg font-semibold", f.tone)}>{f.n}</dd>
                  <dt className="text-sm text-muted-foreground">{f.label}</dt>
                </div>
              ))}
            </dl>
          )}
        </div>
      )}

      {next && (
        <div className="flex flex-col gap-5">
          {live && <p className="text-sm font-medium">{`New version ${next.version}`}</p>}
          {track(next)}
        </div>
      )}
      {!live && !next && (
        <div>
          <Headline
            now={{
              icon: Pause,
              tone: "neutral",
              title: "Stopped. It does nothing now",
              action: rights.manager && press("Start again", () => onEdit(group.latest), main),
            }}
          />
        </div>
      )}

      <section aria-label="What it does" className="flex flex-col gap-4" data-tour="plan-rule">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold">{live && next ? "What the live version does" : "What it does"}</h3>
          {rights.manager && !fixing && (live || next) && press("Change conditions", () => onEdit(shown), "outline")}
        </div>
        <dl className="flex flex-col gap-4">
          <Part name="When">A customer reports a stopped server and lets support start it</Part>
          <Part name="Only if">
            <Conditions context={shown.context as Predicate[]} catalog={catalog} />
            <Disclosure
              showChevron
              summaryClassName="mt-1 inline-flex min-h-8 items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
              summary={`And ${SAFETY_CHECKS.length} safety checks that always apply`}
            >
              <SafetyChecks />
            </Disclosure>
          </Part>
          <Part name="Then">
            {shown.state === "live"
              ? "It starts the server and checks that it runs. If it doesn't, a person is told."
              : "Once live, it starts the server and checks that it runs. If it doesn't, a person is told."}
          </Part>
        </dl>
      </section>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-col gap-1">
          {others.length > 0 && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
              <span className="text-muted-foreground">Other versions:</span>
              {others.slice(0, OTHERS).map((p) => (
                <Button key={p.version} variant="link" size="inline" onClick={() => onDetails(failedTest(p) ? "tests" : "when", p.version)}>
                  <span>{`Version ${p.version}`}</span>{" "}
                  <span className="font-normal text-muted-foreground">
                    {failedTest(p) ? "Not passed" : (STATE[p.state]?.label ?? p.state)}
                  </span>
                </Button>
              ))}
            </div>
          )}
          <p className="min-w-0 text-sm text-muted-foreground" role="status">
            {late ? (
              "Suggestions haven't started. Background jobs may be off."
            ) : working ? (
              "Looking for improvements…"
            ) : newest ? (
              <>
                <span>{lastRun(newest)}</span>{" "}
                <Button variant="link" size="inline" onClick={() => onDetails("ideas", shown.version)}>
                  See it
                </Button>
              </>
            ) : (
              !rights.manager && "Only a workflow admin can change this plan"
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {onGuide && press("Show me how", onGuide, "ghost")}
          {press("Test results", () => onDetails("tests", shown.version), "ghost")}
          {rights.manager && (
            <Button
              size="sm"
              variant="ghost"
              disabled={busy || working || !readiness?.can_suggest}
              title={readiness && !readiness.can_suggest ? "There are no solved tickets to learn from yet." : undefined}
              onClick={() => onImprove(shown)}
            >
              Suggest improvements
            </Button>
          )}
        </div>
      </div>
    </article>
  );
}
