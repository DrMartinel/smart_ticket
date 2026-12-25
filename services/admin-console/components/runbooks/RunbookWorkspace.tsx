"use client";

// What one runbook does by itself (F23, ADR-0079): its plans, what they did, and beside them its
// settings. core-api decides every state; this only shows them and sends presses.

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { PlanCatalogOut, PlanIntentionOut, PlanLoopRunOut, PlanOut, PlanReadinessOut } from "@/lib/types/generated";
import { groupPlans, isFinished, needsPerson, planName, refusal, type Predicate } from "@/lib/plans";
import { P, can } from "@/lib/permissions";
import { ContextBuilder } from "@/components/plans/ContextBuilder";
import { DraftOffer } from "@/components/plans/DraftOffer";
import { PlanActivity, type ActivityFilter } from "@/components/plans/PlanActivity";
import { PlanCard, type PlanAction } from "@/components/plans/PlanCard";
import { TryIt } from "@/components/plans/TryIt";
import { PlanDetails, type DetailTab } from "@/components/plans/PlanDetails";
import { useTours } from "@/components/tour/TourProvider";
import Modal, { Labeled, Tabs } from "@/components/Modal";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm";
import { Finding } from "@/components/ui/finding";
import { ErrorState, LoadingState } from "@/components/ui/states";
import { Textarea } from "@/components/ui/textarea";
import { useToast } from "@/components/ui/toast";

type Tab = "plan" | "activity" | "settings";

const POLL_MS = 5_000;

function Refused({ reasons }: { reasons: string[] }) {
  if (reasons.length === 0) return null;
  return (
    <Alert variant="danger" className="text-sm">
      <AlertDescription>
        <p>{reasons[0]}</p>
        {reasons.length > 1 && (
          <ul className="mt-1 list-disc pl-5">
            {reasons.slice(1).map((r) => (
              <li key={r} className="first-letter:uppercase">
                {r}
              </li>
            ))}
          </ul>
        )}
      </AlertDescription>
    </Alert>
  );
}

function wording(
  plan: PlanOut,
  action: PlanAction,
  automationOn: boolean,
): { title: string; confirm: string; done: string; body: string } {
  const name = `${planName(plan.code)} v${plan.version}`;
  if (action === "take-over")
    return {
      title: `Take over ${name}?`,
      confirm: "Take it over",
      done: "The plan now acts in your name",
      body: "It keeps starting servers without asking, from now on in your name.",
    };
  if (action === "live")
    return {
      title: `Turn ${name} live?`,
      confirm: "Turn live",
      done: "The plan is live",
      body: automationOn
        ? "It will start customers' stopped servers without asking, in your name."
        : "Automation is switched off, so it waits. Once on, it starts servers without asking, in your name.",
    };
  if (plan.state === "draft")
    return { title: `Discard ${name}?`, confirm: "Discard", done: "The draft was discarded", body: "This can't be undone." };
  return {
    title: `Stop ${name}?`,
    confirm: "Stop",
    done: "The plan is stopped",
    body:
      plan.state === "live"
        ? "No more automatic starts. A start already sent still runs. This version can't be turned back on."
        : "This version can't be started again.",
  };
}

export function RunbookWorkspace({
  code,
  runbookOn,
  settings,
  onChanged,
}: {
  code: string;
  runbookOn: boolean;
  settings: ReactNode;
  /** Called after a plan was changed. */
  onChanged?: () => void;
}) {
  const { user } = useAuth();
  const toast = useToast();
  const { tours, start, active: guiding } = useTours();
  const [plans, setPlans] = useState<PlanOut[] | null>(null);
  const [intentions, setIntentions] = useState<PlanIntentionOut[]>([]);
  const [loops, setLoops] = useState<PlanLoopRunOut[]>([]);
  const [readiness, setReadiness] = useState<PlanReadinessOut[] | null>(null);
  const [catalog, setCatalog] = useState<PlanCatalogOut | null>(null);
  const [editing, setEditing] = useState<{ open: boolean; plan: PlanOut; context: Predicate[]; reason: string } | null>(null);
  const [asking, setAsking] = useState<{ open: boolean; plan: PlanOut; action: PlanAction; reason: string } | null>(null);
  const [filter, setFilter] = useState<ActivityFilter>("person");
  const [details, setDetails] = useState<{ open: boolean; code: string; tab: DetailTab; version: number; key: number } | null>(null);
  const [tab, setTab] = useState<Tab>("plan");
  const [loadFailed, setLoadFailed] = useState(false);
  // Shown in the open dialog, or on the page when none is open.
  const [refused, setRefused] = useState<string[]>([]);
  const lastCode = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Asking whether to drop unsaved conditions.
  const [leaving, setLeaving] = useState(false);
  const [stopping, setStopping] = useState<{ open: boolean; reason: string }>({ open: false, reason: "" });
  // Conditions being edited that change nothing on past tickets.
  const [idle, setIdle] = useState<number[]>([]);

  const load = useCallback(async () => {
    try {
      const [p, i, l, c] = await Promise.all([
        api.get<PlanOut[]>("/api/plans"),
        api.get<PlanIntentionOut[]>("/api/plans/intentions"),
        api.get<PlanLoopRunOut[]>("/api/plans/loops"),
        api.get<PlanCatalogOut>("/api/plans/catalog"),
      ]);
      setPlans(p);
      setIntentions(i);
      setLoops(l);
      setCatalog(c);
      setLoadFailed(false);
    } catch {
      setLoadFailed(true);
    }
  }, []);

  // Counted from every solved ticket, so read apart from the plans and never while polling.
  const loadReadiness = useCallback(async () => {
    try {
      setReadiness(await api.get<PlanReadinessOut[]>("/api/plans/readiness"));
    } catch {
      setLoadFailed(true);
    }
  }, []);

  useEffect(() => {
    if (!user) return;
    void load();
    void loadReadiness();
  }, [user, load, loadReadiness]);

  // A tab left open catches up when someone comes back to it.
  useEffect(() => {
    if (!user) return;
    const refresh = () => {
      void load();
      void loadReadiness();
    };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [user, load, loadReadiness]);

  const reload = () => {
    void load();
    void loadReadiness();
  };

  const working = loops.some((l) => l.state === "queued" || l.state === "running");
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  }, [working, load]);

  if (!user) return null;
  const rights = {
    approver: can(user, P.runbooksExecute),
    manager: can(user, P.runbooksManage),
    operator: can(user, P.infraOperate),
  };

  /** Sends a change; false when core-api refused it, with the reasons shown. */
  const send = async (call: () => Promise<unknown>, said: string): Promise<boolean> => {
    setBusy(true);
    setRefused([]);
    try {
      await call();
      toast.success(said);
      onChanged?.();
      await load();
      return true;
    } catch (err) {
      setRefused(refusal(err));
      lastCode.current = err instanceof ApiError ? err.code : null;
      await load();
      return false;
    } finally {
      setBusy(false);
    }
  };

  // The dialogs keep what they show while they fade out.
  const closeAsking = () => setAsking((a) => a && { ...a, open: false });
  const closeEditing = () => setEditing((e) => e && { ...e, open: false });

  const changed =
    editing !== null &&
    (editing.reason.trim() !== "" || JSON.stringify(editing.context) !== JSON.stringify(editing.plan.context));
  const leaveEditing = () => {
    if (changed) return setLeaving(true);
    setRefused([]);
    closeEditing();
  };

  const all = plans ?? [];
  const groups = groupPlans(all.filter((p) => p.runbook === code));
  const own = intentions.filter((i) => groups.some((g) => g.code === i.plan));
  const waiting = new Set(own.filter(needsPerson).map((i) => i.ticket)).size;
  const live = all.filter((p) => p.state === "live");
  const switchedOff = catalog !== null && !catalog.automation_on;
  const unfinished = editing?.context.some((p) => !isFinished(p)) ?? false;
  const base = editing && live.find((p) => p.code === editing.plan.code);
  const text = asking && wording(asking.plan, asking.action, !switchedOff);
  const rivals =
    asking?.action === "live" ? live.filter((p) => p.goal === asking.plan.goal && p.code !== asking.plan.code) : [];
  const openActivity = (f: ActivityFilter) => {
    setFilter(f);
    setTab("activity");
  };
  const guide = !guiding && tours.some((t) => t.id === "plans");
  const ask = (plan: PlanOut, action: PlanAction) => {
    setRefused([]);
    setDetails((d) => d && { ...d, open: false });
    setAsking({ open: true, plan, action, reason: "" });
  };
  const edit = (plan: PlanOut) => {
    setRefused([]);
    setDetails((d) => d && { ...d, open: false });
    setEditing({ open: true, plan, context: plan.context as Predicate[], reason: "" });
  };
  const improve = (plan: PlanOut) =>
    void send(
      () =>
        api.post("/api/plans/loops", {
          code: plan.code,
          goal: plan.goal,
          runbook: plan.runbook,
          base_context: plan.context,
          version: plan.version,
        }),
      "The test has started",
    );
  /** Sends a final test; one that didn't pass opens the version's test history. */
  const sendTest = async (code: string, call: () => Promise<number>) => {
    let version = 0;
    const ok = await send(async () => {
      version = await call();
      await api.post(`/api/plans/${code}/versions/${version}/approve`, { reason: "Tested on past tickets" });
    }, "It passed, and is now watching");
    if (ok || lastCode.current !== "plan_replay_failed") return;
    setRefused([]);
    setDetails({ open: true, code, tab: "tests", version, key: Date.now() });
  };
  const finalTest = (plan: PlanOut) => void sendTest(plan.code, async () => plan.version);
  const choose = (run: PlanLoopRunOut, use: boolean, test: boolean) => {
    const pick = async () => {
      const chosen = await api.post<PlanLoopRunOut>(`/api/plans/loops/${run.id}/choose`, { use_suggested: use });
      return chosen.result_version ?? 0;
    };
    if (use && test) void sendTest(run.code, pick);
    else void send(pick, use ? "Saved as a draft" : "You kept your conditions");
  };
  const ready = readiness?.find((r) => r.runbook === code) ?? null;
  const shownDetails = details && groups.find((g) => g.code === details.code);

  const canStopAll =
    live.length > 0 && !switchedOff && can(user, P.rolloutOff) && (live.length > 1 || !rights.approver);

  if (plans === null)
    return loadFailed ? (
      <ErrorState title="Couldn't load this runbook's plan" onRetry={reload} />
    ) : (
      <LoadingState rows={4} label="Loading the plan" />
    );
  // Only a runbook whose fix core-api can check gets a plan.
  const canHavePlan = (catalog?.runbooks.includes(code) ?? false) && (readiness === null || ready !== null);
  if (groups.length === 0 && !canHavePlan) return <>{settings}</>;

  return (
    <div>
      <Tabs
        tabs={[
          { key: "plan", label: "Automation" },
          ...(groups.length > 0 ? [{ key: "activity" as const, label: "Activity", count: waiting }] : []),
          { key: "settings", label: "Settings" },
        ]}
        value={tab}
        onChange={setTab}
      />
      {/* Kept mounted, so unsaved settings survive a look at another tab. */}
      <div hidden={tab !== "settings"}>{settings}</div>
      {tab === "activity" && <PlanActivity intentions={own} filter={filter} onFilter={setFilter} />}
      {tab === "plan" && (
        <div className="flex flex-col gap-4">
          {loadFailed && (
            <ErrorState compact title="Couldn't refresh this page, so it may be out of date" onRetry={reload} />
          )}
          {!asking?.open && !editing?.open && !stopping.open && <Refused reasons={refused} />}

      {switchedOff && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Finding tone="warn">Automation is switched off</Finding>
          <Button asChild size="sm" variant="outline">
            <Link href="/admin/settings/rollout">Open Rollout</Link>
          </Button>
        </div>
      )}
      {waiting > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Finding tone="danger">{waiting === 1 ? "1 ticket needs you" : `${waiting} tickets need you`}</Finding>
          <Button size="sm" variant="outline" onClick={() => openActivity("person")}>
            Show them
          </Button>
        </div>
      )}

      {groups.length === 0 && (
        <DraftOffer
          readiness={ready}
          run={loops.find((l) => l.runbook === code) ?? null}
          manager={rights.manager}
          busy={busy}
          onDraft={() => void send(() => api.post("/api/plans/loops/draft", { runbook: code }), "The draft has started")}
        />
      )}
      {groups.map((g) => (
        <PlanCard
          key={g.code}
          group={g}
          loops={loops.filter((l) => l.code === g.code)}
          readiness={ready}
          catalog={catalog}
          onGuide={guide ? () => start("plans") : undefined}
          busy={busy}
          automationOn={!switchedOff}
          runbookOn={runbookOn}
          named={groups.length > 1}
          rights={rights}
          onAct={(plan, action) => ask(plan, action)}
          onDetails={(tab, version) => setDetails({ open: true, code: g.code, tab, version, key: Date.now() })}
          onEdit={edit}
          onFailures={() => openActivity(waiting > 0 ? "person" : "live")}
          intentions={own}
          failures={waiting}
          onAll={(watching) => openActivity(watching ? "watching" : "live")}
          tests={{ onImprove: improve, onChoose: choose, onFinalTest: finalTest }}
        />
      ))}

      {canStopAll && (
        <div className="flex justify-end">
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => setStopping({ open: true, reason: "" })}>
            Stop all plans
          </Button>
        </div>
      )}
        </div>
      )}

      {details && shownDetails && (
        <PlanDetails
          key={details.key}
          group={shownDetails}
          catalog={catalog}
          loops={loops.filter((l) => l.code === shownDetails.code)}
          open={details.open}
          startOn={details.version}
          startTab={details.tab}
          canTest={ready?.can_test ?? false}
          busy={busy}
          rights={rights}
          onAct={(plan, action) => ask(plan, action)}
          onFinalTest={finalTest}
          onEdit={edit}
          onClose={() => setDetails({ ...details, open: false })}
        />
      )}

      <ConfirmDialog
        open={stopping.open}
        title="Stop all plans?"
        confirmLabel="Stop all plans"
        destructive
        confirmDisabled={!stopping.reason.trim()}
        onClose={() => {
          setRefused([]);
          setStopping({ ...stopping, open: false });
        }}
        onConfirm={() =>
          send(() => api.post("/api/rollout/runbook_auto/off", { reason: stopping.reason.trim() }), "All plans are stopped")
        }
      >
        <div className="flex flex-col gap-3">
          <p>No more automatic starts, until someone switches them back on in Rollout.</p>
          <Labeled label="Reason" required>
            <Textarea rows={2} value={stopping.reason} onChange={(e) => setStopping({ ...stopping, reason: e.target.value })} />
          </Labeled>
          <Refused reasons={refused} />
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        open={leaving}
        title="Discard your changes?"
        confirmLabel="Discard changes"
        destructive
        onClose={() => setLeaving(false)}
        onConfirm={() => {
          setRefused([]);
          closeEditing();
        }}
      >
        <p>Your conditions are not saved yet.</p>
      </ConfirmDialog>

      <ConfirmDialog
        open={asking?.open ?? false}
        title={text?.title ?? ""}
        confirmLabel={text?.confirm ?? ""}
        destructive={asking?.action === "retire"}
        confirmDisabled={!asking?.reason.trim() || rivals.length > 0}
        onClose={() => {
          setRefused([]);
          closeAsking();
        }}
        onConfirm={() =>
          asking && text
            ? send(
                () =>
                  api.post(`/api/plans/${asking.plan.code}/versions/${asking.plan.version}/${asking.action}`, {
                    reason: asking.reason.trim(),
                  }),
                text.done,
              )
            : undefined
        }
      >
        <div className="flex flex-col gap-3">
          <p>{text?.body}</p>
          {rivals.length > 0 && (
            <Finding tone="warn">
              <span>Stop this plan first:</span>{" "}
              {rivals.map((p) => planName(p.code)).join(", ")}
            </Finding>
          )}
          <Labeled label="Reason" required>
            <Textarea
              rows={2}
              value={asking?.reason ?? ""}
              onChange={(e) => asking && setAsking({ ...asking, reason: e.target.value })}
            />
          </Labeled>
          <Refused reasons={refused} />
        </div>
      </ConfirmDialog>

      <Modal
        open={editing?.open ?? false}
        size="2xl"
        title="Change conditions"
        subtitle="Saved as a draft. Nothing live changes yet."
        onClose={leaveEditing}
        footer={
          <>
            <Button
              variant="outline"
              onClick={leaveEditing}
              disabled={busy}
            >
              Cancel
            </Button>
            <Button type="submit" form="plan-conditions" disabled={busy || !editing?.reason.trim() || unfinished}>
              Save as draft
            </Button>
          </>
        }
      >
        {editing && catalog && (
          <form
            id="plan-conditions"
            className="grid gap-4 text-sm"
            onSubmit={(e) => {
              e.preventDefault();
              const { plan, context } = editing;
              const reason = editing.reason.trim();
              void send(
                () => api.post(`/api/plans/${plan.code}/versions`, { context, reason }),
                "Saved as a draft",
              ).then((ok) => {
                if (ok) closeEditing();
              });
            }}
          >
            <p className="flex flex-wrap items-center gap-2">
              <span className="font-medium">Start the server only when</span>
              <Badge variant="neutral">{`From version ${editing.plan.version}`}</Badge>
              {base && base.version !== editing.plan.version && (
                <Button
                  type="button"
                  variant="link"
                  size="inline"
                  onClick={() => setEditing({ ...editing, plan: base, context: base.context as Predicate[] })}
                >
                  Use the live version
                </Button>
              )}
            </p>
            <ContextBuilder
              value={editing.context}
              catalog={catalog}
              idle={idle}
              onChange={(context) => setEditing({ ...editing, context })}
            />
            {editing.open && <TryIt plan={editing.plan} context={editing.context} onIdle={setIdle} />}
            <Labeled label="Why this change?" required>
              <Textarea rows={2} value={editing.reason} onChange={(e) => setEditing({ ...editing, reason: e.target.value })} />
            </Labeled>
            <Refused reasons={refused} />
          </form>
        )}
      </Modal>
    </div>
  );
}
