"use client";

// Everything about a plan that its card leaves out: when it acts, its final tests and its runs,
// one version at a time.

import Link from "next/link";
import { useState } from "react";
import type { PlanCatalogOut, PlanLoopRunOut, PlanOut } from "@/lib/types/generated";
import { dateTime } from "@/lib/format";
import {
  BELIEF,
  LOOP_STATE,
  LOOP_STOP,
  SPLIT,
  STATE,
  neverSeen,
  planName,
  valueLabel,
  type PlanGroup,
  type Predicate,
} from "@/lib/plans";
import { Attempts } from "@/components/plans/Attempts";
import Modal, { Tabs } from "@/components/Modal";
import type { PlanAction, PlanRights } from "@/components/plans/PlanCard";
import { Conditions, SafetyChecks } from "@/components/plans/Conditions";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Disclosure } from "@/components/ui/motion";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export type DetailTab = "when" | "tests";

const SUMMARY =
  "inline-flex min-h-8 items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground";

// The coverage worth reading beside any fact that keeps the plan from acting.
const FAMILIAR = ["context.health.concern", "context.changes.concern", "server.error_logs.total", "resource.source"];

function Tickets({ ids }: { ids: string[] }) {
  return (
    <span className="inline-flex flex-wrap gap-x-2">
      {ids.map((id) => (
        <Link key={id} href={`/tickets/${id}`} className="font-mono text-xs underline underline-offset-4">
          {id}
        </Link>
      ))}
    </span>
  );
}

function When({ plan, catalog }: { plan: PlanOut; catalog: PlanCatalogOut | null }) {
  const missing = neverSeen(plan);
  const familiar = Object.entries(plan.covered ?? {}).filter(
    ([belief]) => FAMILIAR.includes(belief) || missing.includes(belief),
  );
  return (
    <div className="flex flex-col gap-4">
      <section>
        <h3 className="mb-1.5 text-sm font-medium">Your conditions</h3>
        <Conditions context={plan.context as Predicate[]} catalog={catalog} />
      </section>
      <section>
        <h3 className="mb-1.5 text-sm font-medium">Always checked</h3>
        <SafetyChecks goal={plan.goal} />
      </section>
      {plan.state !== "draft" && familiar.length > 0 && (
        <Disclosure showChevron summaryClassName={SUMMARY} summary="Situations it may act in">
          <ul className="flex list-disc flex-col gap-1 pl-5 text-sm">
            {familiar.map(([belief, kinds]) => (
              <li key={belief}>
                <span>{BELIEF[belief] ?? belief}</span>
                {": "}
                {kinds.length === 0 ? (
                  <span className="text-danger">nothing seen yet, so it never acts</span>
                ) : (
                  kinds.map((k, i) => (
                    <span key={k}>
                      {i > 0 && ", "}
                      <span className="font-medium">{valueLabel(k, belief)}</span>
                    </span>
                  ))
                )}
              </li>
            ))}
          </ul>
        </Disclosure>
      )}
    </div>
  );
}

function Tests({ plan }: { plan: PlanOut }) {
  const wrong = plan.record?.wrong_tickets ?? [];
  return (
    <div className="flex flex-col gap-3 text-sm">
      {wrong.length > 0 && (
        <p className="text-danger">
          <span>Would have been wrong on</span> <Tickets ids={wrong} />
        </p>
      )}
      {plan.evaluations.length === 0 && <p className="text-muted-foreground">Not tested yet.</p>}
      <ul className="divide-y divide-border">
        {plan.evaluations.map((e) => {
          const score = e.score as Record<string, number>;
          return (
            <li key={`${e.split}-${e.created_at}`} className="py-2">
              <p className="flex flex-wrap items-center gap-2">
                <Badge variant={e.passed ? "ok" : "warn"}>{e.passed ? "Passed" : "Not passed"}</Badge>
                <span>{SPLIT[e.split] ?? e.split}</span>
                <span className="text-muted-foreground">
                  {`${score.true_fires} right, ${score.false_fires} wrong, ${score.misses} missed`}
                </span>
              </p>
              {e.problems.map((problem) => (
                <p key={problem} className="mt-1 text-danger first-letter:uppercase">
                  {problem}
                </p>
              ))}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function LoopRun({ run, catalog }: { run: PlanLoopRunOut; catalog: PlanCatalogOut | null }) {
  const state = LOOP_STATE[run.state] ?? { label: run.state, tone: "neutral" as const };
  return (
    <li className="py-2 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        <Badge variant={state.tone}>{state.label}</Badge>
        <span className="text-xs text-muted-foreground">{`${run.requested_by} · ${dateTime(run.created_at)}`}</span>
      </p>
      {run.late && <p className="mt-1">Nothing has picked it up yet. Background jobs may be off.</p>}
      {run.state === "failed" && <p className="mt-1">No suggestion was made. Your plan is unchanged; try again.</p>}
      {run.result_version != null && <p className="mt-1">{`Its suggestion became version ${run.result_version}`}</p>}
      {run.choice === "kept" && <p className="mt-1">You kept your conditions.</p>}
      {run.state === "done" && !run.suggested && run.result_version == null && (
        <p className="mt-1">It found nothing better than the conditions it started from.</p>
      )}
      {run.yours && run.suggested && (
        <p className="mt-1 text-muted-foreground">
          {`Wrong starts on past tickets: ${run.yours.wrong} before, ${run.suggested.wrong} after`}
        </p>
      )}
      {run.stop && <p className="mt-1 text-muted-foreground">{LOOP_STOP[run.stop] ?? run.stop}</p>}
      {(run.source_tickets?.length ?? 0) > 0 && (
        <Disclosure
          showChevron
          summaryClassName={SUMMARY}
          summary={run.source_tickets?.length === 1 ? "Learned from 1 ticket" : `Learned from ${run.source_tickets?.length} tickets`}
        >
          <Tickets ids={run.source_tickets ?? []} />
        </Disclosure>
      )}
      <Attempts run={run} catalog={catalog} />
    </li>
  );
}

export function PlanDetails({
  group,
  catalog,
  loops,
  open,
  startOn,
  startTab,
  canTest,
  busy,
  rights,
  onAct,
  onFinalTest,
  onEdit,
  onClose,
}: {
  group: PlanGroup;
  catalog: PlanCatalogOut | null;
  loops: PlanLoopRunOut[];
  open: boolean;
  /** The version shown first. */
  startOn: number;
  startTab: DetailTab;
  /** Whether the past tickets can test a plan yet. */
  canTest: boolean;
  busy: boolean;
  rights: PlanRights;
  onAct: (plan: PlanOut, action: PlanAction) => void;
  onFinalTest: (plan: PlanOut) => void;
  onEdit: (plan: PlanOut) => void;
  onClose: () => void;
}) {
  const [version, setVersion] = useState(startOn);
  const [tab, setTab] = useState<DetailTab>(startTab);
  const versions = [...(group.live ? [group.live] : []), ...group.next, ...group.stopped];
  const plan = versions.find((p) => p.version === version) ?? group.latest;
  // The runs it started or came from, and those made before a run kept its version.
  const runs = loops.filter((l) => l.base_version == null || l.base_version === plan.version || l.result_version === plan.version);
  const canStart = plan.state === "shadow" && !plan.blockers?.length && rights.operator;
  return (
    <Modal
      open={open}
      title={planName(group.code)}
      onClose={onClose}
      footer={
        rights.approver &&
        plan.state !== "retired" && (
          <>
            <Button variant="outline" size="sm" disabled={busy} onClick={() => onAct(plan, "retire")}>
              {plan.state === "live" ? "Stop this plan" : plan.state === "draft" ? "Discard" : "Stop watching"}
            </Button>
            {plan.test_outcome === "failed" && plan.state === "draft" && rights.manager && (
              <Button size="sm" disabled={busy} onClick={() => onEdit(plan)}>
                Change conditions
              </Button>
            )}
            {plan.state === "draft" && canTest && plan.test_outcome !== "failed" && (
              <Button size="sm" disabled={busy} onClick={() => onFinalTest(plan)}>
                Run final test
              </Button>
            )}
            {canStart && (
              <Button size="sm" disabled={busy} onClick={() => onAct(plan, "live")}>
                Turn live
              </Button>
            )}
          </>
        )
      }
    >
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select value={String(plan.version)} onValueChange={(v) => setVersion(Number(v))}>
          <SelectTrigger className="w-[230px]" aria-label="Version">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {versions.map((p) => (
              <SelectItem key={p.version} value={String(p.version)}>
                <span>{`Version ${p.version}`}</span>{" "}
                <span className="text-muted-foreground">{STATE[p.state]?.label ?? p.state}</span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {plan.made_live_by && plan.state === "live" && (
          <span className="text-xs text-muted-foreground">{`Acts in ${plan.made_live_by}'s name`}</span>
        )}
      </div>
      <Tabs
        tabs={[
          { key: "when", label: "When it acts" },
          { key: "tests", label: "Test history" },
        ]}
        value={tab}
        onChange={setTab}
      />
      {tab === "when" && <When plan={plan} catalog={catalog} />}
      {tab === "tests" && (
        <div className="flex flex-col gap-5">
          <section>
            <h3 className="mb-1.5 text-sm font-medium">Final tests</h3>
            <Tests plan={plan} />
          </section>
          {runs.length > 0 && (
            <section>
              <h3 className="text-sm font-medium">Test and improve runs</h3>
              <ul className="divide-y divide-border">
                {runs.map((l) => (
                  <LoopRun key={l.id} run={l} catalog={catalog} />
                ))}
              </ul>
            </section>
          )}
        </div>
      )}
    </Modal>
  );
}
