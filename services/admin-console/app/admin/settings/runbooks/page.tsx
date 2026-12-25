"use client";

// The runbooks (F12) as a report: how they are doing, then each runbook's figures,
// with the one being worked on open in a panel beside them.

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { ExportButton, Field } from "@/components/reports/shared";
import { RunbookForm } from "@/components/runbooks/RunbookForm";
import { FixesChart, RunbookHeadline, RunbookStats, WaitingFixes } from "@/components/runbooks/RunbookReport";
import { RunbookView } from "@/components/runbooks/RunbookView";
import Modal from "@/components/Modal";
import { useTours } from "@/components/tour/TourProvider";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Page, PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { BESIDE_PANEL, SidePanel, usePanelFits } from "@/components/ui/side-panel";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { P, can } from "@/lib/permissions";
import { dateTime, relativeTime } from "@/lib/format";
import { STAGES, canAct, groupPlans, nextVersion, stageBeforePlan, stageOf, type PlanStage } from "@/lib/plans";
import { catalogRefusal } from "@/lib/runbooks";
import type { FixCountsOut, PlanCatalogOut, PlanOut, PlanReadinessOut, RunbookOut, RunbookReportOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const LIST = "/admin/settings/runbooks";
const WINDOWS = [7, 30, 90];
const COLUMNS = "md:grid md:grid-cols-[minmax(0,2fr)_minmax(0,1.1fr)_minmax(0,.8fr)_minmax(0,.9fr)_minmax(0,1.4fr)_auto] md:items-center md:gap-5";

/** Where a runbook stands on its way to running by itself. */
function Stage({ stage, note }: { stage: PlanStage; note?: string }) {
  const at = STAGES.findIndex((s) => s.key === stage);
  return (
    <div className="flex max-w-44 flex-col gap-1.5">
      <span className="flex flex-wrap items-baseline gap-x-1.5">
        <span>{STAGES[at].name}</span>
        <span className="text-xs text-muted-foreground">{note ?? `Step ${at + 1} of ${STAGES.length}`}</span>
      </span>
      <span aria-hidden className="grid grid-cols-5 gap-1">
        {STAGES.map((s, i) => (
          <span key={s.key} className={cn("h-1 rounded-full", i < at ? "bg-primary" : i === at ? "bg-primary/45" : "bg-border")} />
        ))}
      </span>
    </div>
  );
}

/** Who runs a runbook, or how far its plan is from running it. */
function Automation({
  runbook,
  plans,
  readiness,
  automationOn,
}: {
  runbook: RunbookOut;
  plans: PlanOut[];
  readiness: PlanReadinessOut[];
  automationOn: boolean;
}) {
  const [group] = groupPlans(plans);
  const ready = readiness.find((r) => r.runbook === runbook.code) ?? null;
  if (!group)
    return ready ? (
      <Stage
        stage={stageBeforePlan(ready)}
        note={ready.can_draft ? undefined : `${ready.runs} of ${ready.runs_needed} tickets`}
      />
    ) : (
      <span className="text-muted-foreground">Staff run it</span>
    );
  if (group.live)
    return canAct(group.live, automationOn, runbook.runnable) ? (
      <Badge variant="info">Runs by itself</Badge>
    ) : (
      <span className="text-muted-foreground">{runbook.runnable ? "Live, but starts nothing now" : "Can't run while off"}</span>
    );
  const next = nextVersion(group);
  if (!next) return <span className="text-muted-foreground">Stopped</span>;
  const stage = stageOf(next);
  return (
    <Stage
      stage={stage}
      note={stage === "watch" && next.record ? `${next.record.right} of ${next.record.needed} matches` : undefined}
    />
  );
}

/** A cell with its column's name on narrow screens, where the header row is hidden. */
function Cell({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 items-start justify-between gap-4 text-sm md:block">
      <span className="text-muted-foreground md:sr-only">{label}</span>
      <div className="text-right md:text-left">{children}</div>
    </div>
  );
}

/** Whether a runbook is on and whether it waits for a person. */
function State({ runbook, needsYou }: { runbook: RunbookOut; needsYou: boolean }) {
  return (
    <>
      <Badge variant={runbook.runnable ? "ok" : "neutral"}>{runbook.runnable ? "On" : "Off"}</Badge>
      {needsYou && <Badge variant="danger">Needs you</Badge>}
    </>
  );
}

/** How many times a runbook ran lately. */
function Runs({ count }: { count: number }) {
  if (!count) return <span className="text-muted-foreground">No runs</span>;
  return <span className="block tabular-nums">{count === 1 ? "1 run" : `${count} runs`}</span>;
}

/** A runbook's runs in the window and how they ended. */
function Outcome({ counts }: { counts: FixCountsOut | undefined }) {
  return (
    <>
      <Runs count={counts?.runs ?? 0} />
      {counts && counts.worked + counts.failed > 0 && (
        <span className="block text-xs tabular-nums">
          <span className="text-muted-foreground">{`${counts.worked} worked`}</span>
          {counts.failed > 0 && <span className="ml-2 text-destructive">{`${counts.failed} failed`}</span>}
        </span>
      )}
    </>
  );
}

function LastRun({ at }: { at: string | null }) {
  if (!at) return <span className="text-muted-foreground">Never</span>;
  return (
    <time dateTime={at} title={dateTime(at)}>
      {relativeTime(at)}
    </time>
  );
}

export default function RunbooksPage() {
  return (
    <Suspense>
      <Runbooks />
    </Suspense>
  );
}

function Runbooks() {
  const user = useRequireAuth();
  const router = useRouter();
  const open = useSearchParams().get("runbook");
  const fits = usePanelFits();
  const { active: touring } = useTours();
  const [rows, setRows] = useState<RunbookOut[] | null>(null);
  const [plans, setPlans] = useState<PlanOut[]>([]);
  const [report, setReport] = useState<RunbookReportOut | null>(null);
  const [days, setDays] = useState(30);
  const [readiness, setReadiness] = useState<PlanReadinessOut[]>([]);
  const [automationOn, setAutomationOn] = useState(true);
  const [failed, setFailed] = useState(false);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);

  // The newest load; an older one that answers later is dropped.
  const asked = useRef(0);

  const load = useCallback(async () => {
    const mine = ++asked.current;
    try {
      const [r, p, figures, ready, catalog] = await Promise.all([
        api.get<RunbookOut[]>("/api/itsm/runbooks"),
        api.get<PlanOut[]>("/api/plans"),
        api.get<RunbookReportOut>(`/api/reports/runbooks?days=${days}`),
        api.get<PlanReadinessOut[]>("/api/plans/readiness"),
        api.get<PlanCatalogOut>("/api/plans/catalog"),
      ]);
      if (mine !== asked.current) return;
      setRows(r);
      setPlans(p);
      setReport(figures);
      setReadiness(ready);
      setAutomationOn(catalog.automation_on);
      setFailed(false);
    } catch {
      if (mine === asked.current) setFailed(true);
    }
  }, [days]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!user) return null;

  const show = (code: string) => router.push(`${LIST}?runbook=${encodeURIComponent(code)}`, { scroll: false });
  const follow = (e: MouseEvent, code: string) => {
    if (touring || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    show(code);
  };

  const create = async (code: string, body: Record<string, unknown>) => {
    setBusy(true);
    setRefused(null);
    try {
      await api.post("/api/itsm/runbooks", { code, ...body });
      setAdding(false);
      show(code);
      await load();
    } catch (err) {
      setRefused(catalogRefusal(err));
    } finally {
      setBusy(false);
    }
  };

  const plansOf = (r: RunbookOut) => plans.filter((p) => p.runbook === r.code);
  const figuresOf = (r: RunbookOut) => report?.rows.find((x) => x.code === r.code);
  const needs = (r: RunbookOut) => (report?.waiting ?? []).filter((w) => w.runbook === r.code).length;
  const used = (r: RunbookOut) => (figuresOf(r)?.counts.runs ?? 0) + (figuresOf(r)?.counts.by_hand ?? 0);
  const titleOf = (code: string) => rows?.find((r) => r.code === code)?.title ?? code;
  const listed = [...(rows ?? [])].sort(
    (a, b) => needs(b) - needs(a) || used(b) - used(a) || Number(b.runnable) - Number(a.runnable) || a.title.localeCompare(b.title),
  );
  const ready = listed.find((r) =>
    groupPlans(plansOf(r)).some((g) => r.runnable && !g.live && nextVersion(g)?.state === "shadow" && !nextVersion(g)?.blockers?.length),
  );

  return (
    <div inert={open !== null && fits === false} className={cn("transition-[padding] duration-200", open && BESIDE_PANEL)}>
      <Page width="record">
        <PageHeader
          eyebrow="Admin / Settings"
          vi="Sổ tay xử lý"
          title="Runbooks"
          description="How well fixes run, and how many still need a person."
          actions={
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Window">
                <Select value={String(days)} onValueChange={(v) => setDays(Number(v))}>
                  <SelectTrigger className="w-32">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {WINDOWS.map((d) => (
                      <SelectItem key={d} value={String(d)}>{`${d} days`}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
              {!open && <ExportButton path={`/api/reports/runbooks.csv?days=${days}`} filename={`runbooks-${days}d.csv`} />}
              {can(user, P.runbooksManage) && (
                <Button
                  variant="outline"
                  onClick={() => {
                    setRefused(null);
                    setAdding(true);
                  }}
                >
                  Add runbook
                </Button>
              )}
            </div>
          }
        />

        {failed && <ErrorState title="Couldn't load the runbooks" onRetry={() => void load()} />}
        {rows === null && !failed && <LoadingState rows={4} label="Loading runbooks" />}
        {rows?.length === 0 && <EmptyState title="No runbooks yet" />}
        {rows && rows.length > 0 && report && (
          <div className="flex flex-col gap-5">
            <div data-tour="runbook-figures">
              <RunbookHeadline report={report} ready={ready?.code ?? null} planned={(code) => plans.some((p) => p.runbook === code && p.state !== "retired")} titleOf={titleOf} onOpen={show} />
              <RunbookStats report={report} narrow={open !== null} />
            </div>
            {!open && <WaitingFixes report={report} titleOf={titleOf} />}
            {!open && <FixesChart days={report.by_day} />}

            {open ? (
              <ul data-tour="runbook-list" className="divide-y divide-border overflow-hidden rounded-md border border-border bg-card">
                {listed.map((r) => (
                  <li key={r.code}>
                    <Link
                      href={`${LIST}/${r.code}`}
                      data-runbook={r.code}
                      aria-current={r.code === open ? "true" : undefined}
                      onClick={(e) => follow(e, r.code)}
                      className={cn("flex flex-col gap-1.5 px-4 py-3 text-sm hover:bg-muted/60", r.code === open && "bg-muted")}
                    >
                      <span className="font-medium">{r.title}</span>
                      <span className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                        <State runbook={r} needsYou={needs(r) > 0} />
                        <Runs count={figuresOf(r)?.counts.runs ?? 0} />
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <div data-tour="runbook-list" className="rounded-md border border-border bg-card">
                <div aria-hidden className={cn("hidden border-b border-border px-5 py-2 text-xs text-muted-foreground", COLUMNS)}>
                  <span>Runbook</span>
                  <span>Runs</span>
                  <span>By hand</span>
                  <span>Last run</span>
                  <span>Automation</span>
                  <span className="w-18" />
                </div>
                <ul className="divide-y divide-border">
                  {listed.map((r) => (
                    <li key={r.code} className={cn("flex flex-col gap-2.5 px-4 py-3.5 sm:px-5", COLUMNS)}>
                      <div className="min-w-0">
                        <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                          <span className="font-medium">{r.title}</span>
                          <State runbook={r} needsYou={needs(r) > 0} />
                        </span>
                        {r.risk === "high" && <span className="text-xs text-muted-foreground">High risk</span>}
                      </div>
                      <Cell label="Runs">
                        <Outcome counts={figuresOf(r)?.counts} />
                      </Cell>
                      <Cell label="By hand">
                        {figuresOf(r)?.hand_tracked ? (
                          <span className="tabular-nums">{figuresOf(r)?.counts.by_hand}</span>
                        ) : (
                          <span className="text-muted-foreground">Not tracked</span>
                        )}
                      </Cell>
                      <Cell label="Last run">
                        <LastRun at={figuresOf(r)?.last_run_at ?? null} />
                      </Cell>
                      <Cell label="Automation">
                        <Automation automationOn={automationOn} runbook={r} plans={plansOf(r)} readiness={readiness} />
                      </Cell>
                      <Button asChild size="sm" variant="outline" className="self-end md:self-auto">
                        <Link href={`${LIST}/${r.code}`} data-runbook={r.code} onClick={(e) => follow(e, r.code)}>
                          Details<span className="sr-only">: {r.title}</span>
                        </Link>
                      </Button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <Modal open={adding} size="xl" title="New runbook" onClose={() => setAdding(false)}>
          <div className="flex flex-col gap-4">
            {refused && (
              <Alert variant="danger" className="text-sm">
                <AlertDescription>{refused}</AlertDescription>
              </Alert>
            )}
            <RunbookForm runbook={null} busy={busy} onSave={(code, body) => void create(code, body)} />
          </div>
        </Modal>
      </Page>
      <SidePanel
        id={open}
        title={(code) => rows?.find((r) => r.code === code)?.title ?? code}
        href={(code) => `${LIST}/${code}`}
        row={(code) => `[data-runbook="${CSS.escape(code)}"]`}
        onClose={() => router.push(LIST, { scroll: false })}
      >
        {(code) => <RunbookView key={code} code={code} onChanged={() => void load()} />}
      </SidePanel>
    </div>
  );
}
