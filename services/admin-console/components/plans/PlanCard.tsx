"use client";

// One runbook plan: what it is doing now with the one thing to do next, a picture of what it does,
// and how it went on recent tickets.

import { ChevronDown, CircleAlert, CircleCheck, Ellipsis, Eye, Hourglass, Pause, Rocket } from "lucide-react";
import { useState, type ReactNode } from "react";
import StageBar from "@/components/StageBar";
import { Conditions, SafetyChecks } from "@/components/plans/Conditions";
import { Headline, type Now } from "@/components/plans/Headline";
import type { DetailTab } from "@/components/plans/PlanDetails";
import { Meters } from "@/components/plans/Meters";
import { PlanPicture, type PictureBox } from "@/components/plans/PlanPicture";
import { RecentTickets } from "@/components/plans/RecentTickets";
import { TestAndImprove, type TestActions } from "@/components/plans/TestAndImprove";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Finding } from "@/components/ui/finding";
import { Collapse, Disclosure } from "@/components/ui/motion";
import {
  STAGES,
  STATE,
  canAct,
  failedTest,
  needsTickets,
  neverSeen,
  nextVersion,
  planName,
  progressOf,
  stageOf,
  testingOf,
  type PlanGroup,
  type PlanStage,
  safetyChecks,
  type Predicate,
  type Testing,
} from "@/lib/plans";
import type { PlanCatalogOut, PlanIntentionOut, PlanLoopRunOut, PlanOut, PlanReadinessOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

// How many other versions are named.
const OTHERS = 3;

export type PlanAction = "live" | "retire" | "take-over";

export interface PlanRights {
  approver: boolean;
  manager: boolean;
  operator: boolean;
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

/** The stage a version is at; a press shows all five. */
function StageMark({ stage, children }: { stage: PlanStage; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const at = STAGES.findIndex((s) => s.key === stage);
  return (
    <div>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 basis-80">{children}</div>
        <button
          type="button"
          data-tour="plan-track"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="flex min-h-8 cursor-pointer flex-col gap-1.5 rounded-sm text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring max-sm:min-h-11 max-sm:w-full"
        >
          <span className="flex items-center gap-1.5">
            <span className="text-muted-foreground">{`Step ${at + 1} of ${STAGES.length}`}</span>
            <span className="font-semibold">{STAGES[at].name}</span>
            <ChevronDown aria-hidden className={cn("size-4 text-muted-foreground transition-transform", open && "rotate-180")} />
          </span>
          <span aria-hidden className="grid w-full min-w-40 grid-cols-5 gap-1">
            {STAGES.map((s, i) => (
              <span key={s.key} className={cn("h-1 rounded-full", i < at ? "bg-primary" : i === at ? "bg-primary/45" : "bg-border")} />
            ))}
          </span>
        </button>
      </div>
      <Collapse open={open} mountOnOpen>
        <StageBar stages={STAGES} stage={stage} label="Plan progress" className="border-y-0 pt-5 pb-0" />
      </Collapse>
    </div>
  );
}

/** Where on the picture a version's problem is. */
function wrongBox(plan: PlanOut, testing: Testing | null, failures: number): PictureBox | null {
  if (plan.cannot_act) return "start";
  if (plan.paused_at || (plan.state === "live" && failures > 0)) return "result";
  if (plan.state === "live") return null;
  const unsafe = plan.blockers?.includes("wrong_picks") || neverSeen(plan).length > 0;
  return unsafe || testing?.step === "failed_test" || testing?.step === "mistakes" ? "checks" : null;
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
  tests,
  onDetails,
  onFailures,
  intentions,
  failures,
  onAll,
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
  tests: TestActions;
  onDetails: (tab: DetailTab, version: number) => void;
  onFailures: () => void;
  /** What the runbook's plans did, newest first. */
  intentions: PlanIntentionOut[];
  /** How many tickets a failed start left waiting for a person. */
  failures: number;
  /** Opens every ticket a plan acted on, or only watched. */
  onAll: (watching: boolean) => void;
  /** Starts the guided tour; none when there is none to start. */
  onGuide?: () => void;
}) {
  const next = nextVersion(group);
  const live = group.live;
  const shown = live ?? next ?? group.latest;
  const others = group.next.filter((p) => p !== next);
  // The version a test starts from: the one on its way to live, else the live one.
  const target = next ?? live;
  const testing = target && testingOf(target, loops);
  const testStage = next !== null && stageOf(next) === "test" && !needsTickets(next, readiness);
  // Off the test stage, a run on the card's version gets a place of its own.
  const improving = !testStage && testing !== null && ["running", "run_failed", "better"].includes(testing.step);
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
    const fix = rights.manager && press("Change conditions", () => onEdit(plan), main);
    if (stage === "test")
      return {
        icon: Hourglass,
        tone: "neutral",
        title: "It needs more solved tickets",
        detail: "Solve tickets as usual. They count by themselves.",
      };
    if (stage === "watch") {
      if (plan.blockers?.includes("wrong_picks"))
        return {
          icon: CircleAlert,
          tone: "danger",
          title: "It would have made a mistake",
          action: <>{why}{fix}</>,
        };
      if (neverSeen(plan).length > 0)
        return {
          icon: CircleAlert,
          tone: "warn",
          title: "It can't act on any ticket",
          action: <>{press("See why", () => onDetails("when", plan.version), "ghost")}{fix}</>,
        };
      return runbookOn
        ? {
            icon: Eye,
            tone: "info",
            title: "Watching, does nothing yet",
          }
        : { icon: Pause, tone: "warn", title: "Turn the runbook on, so it can watch" };
    }
    const ready = { icon: Rocket, tone: "ok" as const, detail: "Once live, it runs by itself." };
    if (!rights.operator || !rights.approver) return { ...ready, title: "Ready. Ask a technician to turn it live" };
    return { ...ready, title: "Ready to go live", action: press("Turn live", () => onAct(plan, "live"), main) };
  };

  const liveNow = (plan: PlanOut): Now => ({
    icon: acting ? CircleCheck : Pause,
    tone: acting ? "ok" : "warn",
    title: acting ? "Live. It runs by itself" : "Live, but it does nothing right now",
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

  const testPanel = (plan: PlanOut, tour?: string) => (
    <TestAndImprove
      plan={plan}
      testing={testingOf(plan, loops)}
      readiness={readiness}
      catalog={catalog}
      rights={rights}
      busy={busy}
      quiet={!runbookOn}
      tour={tour}
      actions={tests}
      onEdit={onEdit}
      onWhy={() => onDetails("tests", plan.version)}
    />
  );

  const track = (plan: PlanOut) => {
    const stage = stageOf(plan);
    return (
      <StageMark stage={stage}>
        {stage === "test" && !readiness ? (
          <Headline now={{ icon: Hourglass, tone: "neutral", title: "Checking past tickets…" }} tour="plan-next" />
        ) : stage === "test" && !needsTickets(plan, readiness) ? (
          testPanel(plan, "plan-next")
        ) : (
          <Headline now={nowOf(plan, stage)} tour="plan-next" />
        )}
      </StageMark>
    );
  };

  /** How far a version is, in counts, and the tickets it picked. */
  const evidence = (plan: PlanOut) => (
    <>
      <Meters items={progressOf(plan, stageOf(plan), readiness)} />
      {plan.state !== "draft" && plan.state !== "retired" && (
        <RecentTickets plan={plan} intentions={intentions} onAll={() => onAll(plan.state !== "live")} />
      )}
    </>
  );

  const paused = !live && group.next.some((p) => p.paused_at);
  const context = shown.context as Predicate[];
  const checks = safetyChecks(shown.goal).length + context.length;
  // What a finished run off the test stage came to, when it left nothing to choose.
  const lastRun = !testStage && !improving && testing?.run?.state === "done" && !testing.run.choice ? testing.run : null;
  const menu: { label: string; press: () => void }[] = [
    ...(rights.manager && (live || next) ? [{ label: "Change conditions", press: () => onEdit(shown) }] : []),
    ...(rights.manager && target && !testStage && !improving && readiness?.can_suggest
      ? [{ label: "Test and improve", press: () => tests.onImprove(target) }]
      : []),
    { label: "Test history", press: () => onDetails("tests", (target ?? shown).version) },
    ...(onGuide ? [{ label: "Show me how", press: onGuide }] : []),
  ];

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
              text="It stopped itself after repeated failures. Fix these servers yourself for now."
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

      <div className="flex flex-col gap-5">
        {live ? (
          <Headline now={liveNow(live)} />
        ) : next ? (
          track(next)
        ) : (
          <Headline
            now={{
              icon: Pause,
              tone: "neutral",
              title: "Stopped. It does nothing now",
              action: rights.manager && press("Start again", () => onEdit(group.latest), main),
            }}
          />
        )}
        <PlanPicture goal={shown.goal} checks={checks} live={acting} wrong={wrongBox(shown, testing, failures)} />
        <Disclosure
          showChevron
          summaryClassName="inline-flex min-h-8 items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground max-sm:min-h-11"
          bodyClassName="grid gap-4 pt-2 sm:grid-cols-2"
          summary={`See the ${checks} checks`}
        >
          {context.length > 0 && (
            <section>
              <h3 className="mb-1.5 text-sm font-semibold">Your conditions</h3>
              <Conditions context={context} catalog={catalog} />
            </section>
          )}
          <section>
            <h3 className="mb-1.5 text-sm font-semibold">Always checked</h3>
            <SafetyChecks goal={shown.goal} />
          </section>
        </Disclosure>
      </div>

      {(live || (next && stageOf(next) !== "test") || (next && needsTickets(next, readiness))) && (
        <div className="flex flex-col gap-5">
          {live?.results && (
            <dl className="flex flex-wrap gap-x-8 gap-y-2">
              {[
                { label: "Runs", n: live.results.started, tone: "" },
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
          {evidence(live ?? shown)}
        </div>
      )}

      {live && next && (
        <div className="flex flex-col gap-5">
          <h3 className="text-sm font-semibold">{`New version ${next.version}`}</h3>
          {track(next)}
          {evidence(next)}
        </div>
      )}

      {improving && target && testPanel(target)}

      <div className="flex items-center justify-between gap-2 py-2!">
        <p className="min-w-0 text-sm text-muted-foreground" role="status">
          {lastRun &&
            (lastRun.stop === "drafter_failed"
              ? "The AI did not answer, so there is no suggestion."
              : "The last run found nothing better.")}
        </p>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="sm" disabled={busy} data-tour="plan-more" className="max-sm:h-11">
              <Ellipsis aria-hidden />
              More
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="min-w-48">
            {menu.map((m) => (
              <DropdownMenuItem key={m.label} className="px-2 max-sm:h-11" onSelect={m.press}>
                {m.label}
              </DropdownMenuItem>
            ))}
            {others.length > 0 && <DropdownMenuSeparator />}
            {others.slice(0, OTHERS).map((p) => (
              <DropdownMenuItem
                key={p.version}
                className="px-2 max-sm:h-11"
                onSelect={() => onDetails(failedTest(p) ? "tests" : "when", p.version)}
              >
                <span>{`Version ${p.version}`}</span>
                <span className="text-muted-foreground">
                  {failedTest(p) ? "Not passed" : (STATE[p.state]?.label ?? p.state)}
                </span>
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </article>
  );
}
