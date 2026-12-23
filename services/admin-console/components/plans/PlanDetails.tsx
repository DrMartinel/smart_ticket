"use client";

// Everything about a plan that its card leaves out: when it acts, its tests and its suggestions,
// one version at a time.

import Link from "next/link";
import { useState } from "react";
import type { PlanLoopRunOut, PlanOut } from "@/lib/types/generated";
import { dateTime } from "@/lib/format";
import {
  BELIEF,
  LOOP_STATE,
  LOOP_STOP,
  SPLIT,
  STATE,
  opLabel,
  planName,
  valueLabel,
  valuesOf,
  type PlanGroup,
  type Predicate,
} from "@/lib/plans";
import Modal, { Tabs } from "@/components/Modal";
import type { PlanAction, PlanRights } from "@/components/plans/PlanCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Disclosure } from "@/components/ui/motion";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export type DetailTab = "when" | "tests" | "ideas";

const SUMMARY =
  "inline-flex min-h-8 items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground";

// The coverage worth reading; the rest repeats the fixed rules.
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

function Conditions({ context }: { context: Predicate[] }) {
  if (context.length === 0) return <p className="text-sm">No extra conditions.</p>;
  return (
    <ol className="flex list-decimal flex-col gap-1 pl-5 text-sm">
      {context.map((p, i) => (
        <li key={i}>
          <span>{BELIEF[p.belief] ?? p.belief}</span> <span className="text-muted-foreground">{opLabel(p)}</span>
          {valuesOf(p).map((v, j) => (
            <span key={v}>
              {j > 0 ? ", " : " "}
              <span className="font-medium">{v}</span>
            </span>
          ))}
        </li>
      ))}
    </ol>
  );
}

function When({ plan }: { plan: PlanOut }) {
  const familiar = Object.entries(plan.covered ?? {}).filter(([belief]) => FAMILIAR.includes(belief));
  return (
    <div className="flex flex-col gap-4">
      <section>
        <h3 className="mb-1.5 text-sm font-medium">Your conditions</h3>
        <Conditions context={plan.context as Predicate[]} />
      </section>
      <section>
        <h3 className="mb-1.5 text-sm font-medium">Always checked</h3>
        <ul className="flex list-disc flex-col gap-1 pl-5 text-sm text-muted-foreground">
          <li>The server is stopped, with no fault</li>
          <li>Nobody turned it off on purpose just before</li>
          <li>The customer named it and allowed the start</li>
          <li>No security hold or mass incident</li>
          <li>It was not started in the last hour</li>
        </ul>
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
                      <span className="font-medium">{valueLabel(k)}</span>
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

function LoopRun({ run }: { run: PlanLoopRunOut }) {
  const state = LOOP_STATE[run.state] ?? { label: run.state, tone: "neutral" as const };
  const wrong = (r: Record<string, unknown> | undefined) =>
    (r?.validation as { false_fires?: number } | undefined)?.false_fires;
  const scored = run.rounds.filter((r) => wrong(r) !== undefined);
  const before = wrong(scored[0]);
  const after = Math.min(...scored.map((r) => wrong(r) as number));
  return (
    <li className="py-2 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        <Badge variant={state.tone}>{state.label}</Badge>
        <span className="text-xs text-muted-foreground">{`${run.requested_by} · ${dateTime(run.created_at)}`}</span>
      </p>
      {run.state === "failed" && <p className="mt-1">No suggestion was made. Your plan is unchanged; try again.</p>}
      {run.result_version != null && (
        <p className="mt-1">{`Suggested version ${run.result_version}, saved as a draft. Nothing runs until you test it.`}</p>
      )}
      {run.state === "done" && run.result_version == null && <p className="mt-1">It found nothing better than the current conditions.</p>}
      {before !== undefined && scored.length > 1 && (
        <p className="mt-1 text-muted-foreground">{`Wrong starts on the test tickets: ${before} before, ${after} after`}</p>
      )}
      {run.stop && <p className="mt-1 text-muted-foreground">{LOOP_STOP[run.stop] ?? run.stop}</p>}
      {run.rounds.length > 0 && (
        <Disclosure showChevron summaryClassName={SUMMARY} bodyClassName="pt-1" summary="What it tried">
          <ol className="flex flex-col gap-3">
            {run.rounds.map((r, i) => {
              const score = r.validation as Record<string, number> | undefined;
              return (
                <li key={i}>
                  <p className="text-xs font-medium">{r.round === 0 ? "Where it started" : `Attempt ${r.round as number}`}</p>
                  <Conditions context={(r.context as Predicate[] | undefined) ?? []} />
                  <p className="text-muted-foreground">
                    {"lint" in r
                      ? "Not usable: it broke the rules for conditions."
                      : `${score?.true_fires ?? 0} right, ${score?.false_fires ?? 0} wrong, ${score?.misses ?? 0} missed`}
                  </p>
                </li>
              );
            })}
          </ol>
        </Disclosure>
      )}
    </li>
  );
}

export function PlanDetails({
  group,
  loops,
  open,
  startOn,
  startTab,
  busy,
  rights,
  onAct,
  onEdit,
  onClose,
}: {
  group: PlanGroup;
  loops: PlanLoopRunOut[];
  open: boolean;
  /** The version shown first. */
  startOn: number;
  startTab: DetailTab;
  busy: boolean;
  rights: PlanRights;
  onAct: (plan: PlanOut, action: PlanAction) => void;
  onEdit: (plan: PlanOut) => void;
  onClose: () => void;
}) {
  const [version, setVersion] = useState(startOn);
  const [tab, setTab] = useState<DetailTab>(startTab);
  const versions = [...(group.live ? [group.live] : []), ...group.next, ...group.stopped];
  const plan = versions.find((p) => p.version === version) ?? group.latest;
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
                Fix conditions
              </Button>
            )}
            {plan.state === "draft" && plan.test_outcome !== "failed" && (
              <Button size="sm" disabled={busy} onClick={() => onAct(plan, "approve")}>
                {plan.test_outcome === "none" ? "Test it" : "Test again"}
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
          { key: "tests", label: "Tests" },
          { key: "ideas", label: "Suggestions", count: loops.length },
        ]}
        value={tab}
        onChange={setTab}
      />
      {tab === "when" && <When plan={plan} />}
      {tab === "tests" && <Tests plan={plan} />}
      {tab === "ideas" &&
        (loops.length === 0 ? (
          <p className="text-sm text-muted-foreground">No suggestions yet.</p>
        ) : (
          <ul className="divide-y divide-border">
            {loops.map((l) => (
              <LoopRun key={l.id} run={l} />
            ))}
          </ul>
        ))}
    </Modal>
  );
}
