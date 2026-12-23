"use client";

// One runbook plan at a glance: its status, how far it is, and the one thing to do next.

import { Check, MoreHorizontal } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import type { PlanLoopRunOut, PlanOut } from "@/lib/types/generated";
import {
  STATE,
  STEPS,
  failedTest,
  leftToWatch,
  nextVersion,
  planName,
  stepOf,
  type PlanGroup,
} from "@/lib/plans";
import type { DetailTab } from "@/components/plans/PlanDetails";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Finding } from "@/components/ui/finding";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

export type PlanAction = "approve" | "live" | "retire" | "take-over";

export interface PlanRights {
  approver: boolean;
  manager: boolean;
  operator: boolean;
}

function Track({ plan }: { plan: PlanOut }) {
  const at = stepOf(plan);
  const failed = failedTest(plan) && plan.test_outcome !== "more_tickets";
  return (
    <ol className="flex items-center" data-tour="plan-track" aria-label="Progress">
      {STEPS.map((label, i) => (
        <li
          key={label}
          aria-current={i === at ? "step" : undefined}
          className={cn("flex items-center", i > 0 && "flex-1")}
        >
          {i > 0 && <span className={cn("mx-2 h-px flex-1", i <= at ? "bg-primary" : "bg-border")} aria-hidden />}
          <span
            className={cn(
              "inline-flex size-5 shrink-0 items-center justify-center rounded-full border text-[11px]",
              i < at && "border-primary bg-primary text-primary-foreground",
              i === at && (failed ? "border-danger text-danger" : "border-primary text-primary"),
              i > at && "border-border text-muted-foreground",
            )}
            aria-hidden
          >
            {i < at ? <Check className="size-3" /> : i + 1}
          </span>
          <span className={cn("ml-1.5 text-sm whitespace-nowrap", i === at ? "font-medium" : "text-muted-foreground max-sm:sr-only")}>
            {label}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function PlanCard({
  group,
  loops,
  busy,
  automationOn,
  rights,
  onAct,
  onEdit,
  onImprove,
  onDetails,
  onFailures,
}: {
  group: PlanGroup;
  loops: PlanLoopRunOut[];
  busy: boolean;
  automationOn: boolean;
  rights: PlanRights;
  onAct: (plan: PlanOut, action: PlanAction) => void;
  onEdit: (plan: PlanOut) => void;
  onImprove: (plan: PlanOut) => void;
  onDetails: (tab: DetailTab, version: number) => void;
  onFailures: () => void;
}) {
  const next = nextVersion(group);
  const live = group.live;
  const shown = live ?? next ?? group.latest;
  const state =
    live && !automationOn
      ? { label: "Live, but switched off", tone: "warn" as const }
      : (STATE[shown.state] ?? { label: shown.state, tone: "neutral" as const });
  const working = loops.some((l) => l.state === "queued" || l.state === "running");

  /** The one line that says what to do next, with its button. */
  const step = (): { text: ReactNode; action?: ReactNode } => {
    const fix = rights.manager && next && (
      <Button size="sm" disabled={busy} onClick={() => onEdit(next)}>
        Fix conditions
      </Button>
    );
    const why = next && (
      <Button size="sm" variant="ghost" onClick={() => onDetails("tests", next.version)}>
        See why
      </Button>
    );
    if (!next)
      return {
        text: "It does nothing now",
        action: rights.manager && (
          <Button size="sm" variant="outline" disabled={busy} onClick={() => onEdit(group.latest)}>
            Start again
          </Button>
        ),
      };
    if (next.test_outcome === "more_tickets")
      return {
        text: "No mistakes so far, but it needs more past tickets",
        action: (
          <>
            {why}
            {rights.approver && (
              <Button size="sm" variant="outline" disabled={busy} onClick={() => onAct(next, "approve")}>
                Test again
              </Button>
            )}
          </>
        ),
      };
    if (failedTest(next)) return { text: "It didn't pass the test", action: <>{why}{fix}</> };
    if (next.state === "draft")
      return {
        text: rights.approver ? "Try it on past tickets" : "Ask a manager to test it",
        action: rights.approver && (
          <Button size="sm" disabled={busy} onClick={() => onAct(next, "approve")}>
            Test it
          </Button>
        ),
      };
    const blockers = next.blockers ?? [];
    if (blockers.includes("wrong_picks")) return { text: "It would have made a mistake", action: <>{why}{fix}</> };
    const left = leftToWatch(next);
    if (left)
      return { text: <><span>Nothing to do yet.</span> <span className="text-muted-foreground">{left}</span></> };
    if (blockers.includes("runbook_off"))
      return {
        text: "Its runbook is off",
        action: (
          <Button asChild size="sm" variant="outline">
            <Link href="/admin/settings/runbooks">Open catalog</Link>
          </Button>
        ),
      };
    if (!rights.operator || !rights.approver) return { text: "Ready. Ask a manager to turn it live" };
    return {
      text: "Ready to go live",
      action: (
        <Button size="sm" disabled={busy} onClick={() => onAct(next, "live")}>
          Turn live
        </Button>
      ),
    };
  };
  const now = !live || next ? step() : null;

  return (
    <article id={`plan-${group.code}`} className="scroll-mt-6 rounded-lg border border-border bg-card" data-tour="plan">
      <div className="flex flex-wrap items-center gap-3 px-4 py-4 sm:px-5">
        <h2 className="font-display text-lg font-semibold">{planName(group.code)}</h2>
        <Badge variant={state.tone}>{state.label}</Badge>
        <div className="ml-auto flex items-center gap-1">
          {live && rights.approver && (
            <Button
              size="sm"
              variant="outline"
              className="text-danger"
              data-tour="plan-stop"
              disabled={busy}
              onClick={() => onAct(live, "retire")}
            >
              Stop
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => onDetails("when", shown.version)}>
            Details
          </Button>
          {rights.manager && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button size="icon-sm" variant="ghost" aria-label="More actions" data-tour="plan-menu" disabled={busy}>
                  <MoreHorizontal className="size-4" aria-hidden />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem onSelect={() => onEdit(group.latest)}>Change conditions</DropdownMenuItem>
                <DropdownMenuItem disabled={working} onSelect={() => onImprove(live ?? group.latest)}>
                  Suggest improvements
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
      </div>

      {!live && group.next.some((p) => p.paused_at) && (
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 pb-4 sm:px-5">
          <Finding tone="danger">It stopped itself after repeated failures. Start servers yourself for now.</Finding>
          <Button size="sm" variant="outline" onClick={onFailures}>
            Show them
          </Button>
        </div>
      )}

      {live?.cannot_act && (
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 pb-4 sm:px-5">
          <Finding tone="danger">{`It can't start anything: ${live.made_live_by ?? "its person"} no longer has access`}</Finding>
          {rights.approver && rights.operator && (
            <Button size="sm" disabled={busy} onClick={() => onAct(live, "take-over")}>
              Take it over
            </Button>
          )}
        </div>
      )}

      {live?.results && (
        <dl className="flex flex-wrap gap-x-8 gap-y-2 px-4 pb-4 sm:px-5">
          {[
            { label: "Started", n: live.results.started, tone: "" },
            { label: "Running again", n: live.results.worked, tone: "text-ok" },
            { label: "Needed a person", n: live.results.needs_person, tone: live.results.needs_person ? "text-danger" : "" },
          ].map((f) => (
            <div key={f.label} className="flex items-baseline gap-1.5">
              <dd className={cn("num text-lg font-semibold", f.tone)}>{f.n}</dd>
              <dt className="text-sm text-muted-foreground">{f.label}</dt>
            </div>
          ))}
        </dl>
      )}

      {working && (
        <p className="border-t border-border px-4 py-3 text-sm text-muted-foreground sm:px-5" role="status">
          Looking for improvements…
        </p>
      )}

      {now && (
        <div className="flex flex-col gap-3 border-t border-border px-4 py-4 sm:px-5">
          {live && next && <p className="text-xs font-medium text-muted-foreground">{`New version ${next.version}`}</p>}
          {next && <Track plan={next} />}
          <div className="flex min-h-8 flex-wrap items-center justify-between gap-2" data-tour="plan-next">
            <p className="text-sm">{now.text}</p>
            {now.action && <div className="flex items-center gap-1">{now.action}</div>}
          </div>
        </div>
      )}
    </article>
  );
}
