"use client";

import { Page, PageHeader } from "@/components/ui/page-header";
import { LoadingState } from "@/components/ui/states";

// Runbook plans (F23, ADR-0079): a plan runs its runbook only when its whole context holds on
// verified beliefs. core-api decides every state; this page only shows them and sends presses.

import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { dateTime } from "@/lib/format";
import type { PlanCatalogOut, PlanIntentionOut, PlanLoopRunOut, PlanOut } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { ContextBuilder, type Predicate } from "@/components/plans/ContextBuilder";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { ConfirmDialog } from "@/components/ui/confirm";
import { P, can } from "@/lib/permissions";

const STATE_BADGE: Record<string, "neutral" | "info" | "warn" | "ok"> = {
  draft: "neutral",
  shadow: "info",
  live: "ok",
  retired: "neutral",
};

const INTENTION_BADGE: Record<string, "neutral" | "info" | "warn" | "ok" | "danger"> = {
  shadow: "info",
  pending: "neutral",
  sent: "neutral",
  succeeded: "ok",
  goal_not_reached: "danger",
  send_failed: "danger",
  outcome_unknown: "warn",
};

function phrase(p: Predicate): string {
  const value = p.value;
  if (value === undefined) return `${p.belief} ${p.op === "is_true" ? "is true" : "is false"}`;
  if (Array.isArray(value)) return `${p.belief} ${p.op === "in" ? "in" : "not in"} {${value.join(", ")}}`;
  if (typeof value === "object" && value !== null && "threshold" in value)
    return `${p.belief} ${p.op === "lte" ? "≤" : "≥"} bound ${(value as { threshold: string }).threshold}`;
  return `${p.belief} ${p.op === "eq" ? "=" : "≠"} ${String(value)}`;
}

function refusal(err: unknown): string {
  if (!(err instanceof ApiError)) return "Couldn't save. Try again.";
  return `${err.code ?? err.status}: ${err.message}`;
}

function Score({ label, score }: { label: string; score: Record<string, unknown> }) {
  const precision = score.precision as number | null | undefined;
  return (
    <span className="mr-3 inline-block font-mono text-xs">
      {label}: {score.true_fires as number}/{score.fires as number} right
      {precision != null && ` (${precision.toFixed(2)})`} · {score.false_fires as number} false · {score.misses as number}{" "}
      missed
    </span>
  );
}

function Version({
  plan,
  busy,
  approver,
  manager,
  onAct,
  onEdit,
}: {
  plan: PlanOut;
  busy: boolean;
  approver: boolean;
  manager: boolean;
  onAct: (path: string, label: string) => void;
  onEdit: (plan: PlanOut) => void;
}) {
  const base = `/api/plans/${plan.code}/versions/${plan.version}`;
  const shadowOver = plan.shadow_ends_at ? new Date(plan.shadow_ends_at) <= new Date() : false;
  return (
    <TableRow className="align-top">
      <TableCell className="py-3">
        <span className="font-mono text-xs">
          {plan.code} v{plan.version}
        </span>
        <p className="text-xs text-muted-foreground">
          {plan.goal} → {plan.runbook}
        </p>
        <p className="mt-1 text-xs">{plan.reason}</p>
      </TableCell>
      <TableCell className="py-3 text-xs">
        <p className="text-muted-foreground">server.status = SHUTOFF and its verdict is danger (the goal)</p>
        {(plan.context as Predicate[]).map((p, i) => (
          <p key={i} className="font-mono">
            and {phrase(p)}
          </p>
        ))}
      </TableCell>
      <TableCell className="py-3 text-xs">
        <Badge variant={STATE_BADGE[plan.state] ?? "neutral"}>{plan.state}</Badge>
        {plan.state === "shadow" && plan.shadow_ends_at && (
          <p className="mt-1 text-muted-foreground">Shadow until {dateTime(plan.shadow_ends_at)}</p>
        )}
        {plan.made_live_by && (
          <p className="mt-1 text-muted-foreground">
            Live by {plan.made_live_by} · {plan.made_live_at && dateTime(plan.made_live_at)}
          </p>
        )}
        {plan.evaluations.map((e) => (
          <div key={`${e.split}-${e.created_at}`} className="mt-1">
            <Badge variant={e.passed ? "ok" : "warn"}>{e.split}</Badge> <Score label="" score={e.score} />
            {e.problems.map((p) => (
              <p key={p} className="text-danger">
                {p}
              </p>
            ))}
          </div>
        ))}
      </TableCell>
      <TableCell className="py-3 text-right">
        <span className="inline-flex flex-wrap justify-end gap-2 text-xs">
          {manager && plan.state !== "retired" && (
            <Button variant="link" size="inline" onClick={() => onEdit(plan)}>
              New version
            </Button>
          )}
          {approver && plan.state === "draft" && (
            <Button variant="link" size="inline" disabled={busy} onClick={() => onAct(`${base}/approve`, "Approve")}>
              Approve
            </Button>
          )}
          {approver && plan.state === "shadow" && (
            <Button
              variant="link"
              size="inline"
              disabled={busy || !shadowOver}
              onClick={() => onAct(`${base}/live`, "Turn live")}
            >
              Turn live
            </Button>
          )}
          {approver && plan.state !== "retired" && (
            <Button variant="link" size="inline" disabled={busy} onClick={() => onAct(`${base}/retire`, "Retire")}>
              Retire
            </Button>
          )}
        </span>
      </TableCell>
    </TableRow>
  );
}

export default function PlansPage() {
  const user = useRequireAuth();
  const [plans, setPlans] = useState<PlanOut[] | null>(null);
  const [intentions, setIntentions] = useState<PlanIntentionOut[]>([]);
  const [loops, setLoops] = useState<PlanLoopRunOut[]>([]);
  const [catalog, setCatalog] = useState<PlanCatalogOut | null>(null);
  const [editing, setEditing] = useState<{ plan: PlanOut; context: Predicate[]; reason: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState<{ path: string; label: string; reason: string } | null>(null);

  const load = useCallback(() => {
    Promise.all([
      api.get<PlanOut[]>("/api/plans"),
      api.get<PlanIntentionOut[]>("/api/plans/intentions"),
      api.get<PlanLoopRunOut[]>("/api/plans/loops"),
      api.get<PlanCatalogOut>("/api/plans/catalog"),
    ])
      .then(([p, i, l, c]) => {
        setPlans(p);
        setIntentions(i);
        setLoops(l);
        setCatalog(c);
      })
      .catch((err) => setError(refusal(err)));
  }, []);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  if (!user) return null;
  const approver = can(user, P.runbooksExecute);
  const manager = can(user, P.runbooksManage);

  const run = async (call: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await call();
      setEditing(null);
      load();
    } catch (err) {
      setError(refusal(err));
      load();
    } finally {
      setBusy(false);
    }
  };

  const act = (path: string, label: string) => setAsking({ path, label, reason: "" });

  const latest = new Map<string, PlanOut>();
  for (const p of plans ?? []) if (!latest.has(p.code)) latest.set(p.code, p);

  return (
    <Page width="record" className="flex flex-col gap-4">
      <PageHeader
        className="mb-2"
        eyebrow="Admin / Settings"
        vi="Kế hoạch runbook"
        title="Runbook plans"
        description={
          <>
            A plan runs its runbook on its own only when its goal and every condition hold on what the cues verified.
            Approving replays a draft on resolved tickets and refuses it below the floors; an approved plan watches in
            shadow before a person turns it live.
          </>
        }
      />

      <ConfirmDialog
        open={asking !== null}
        title={asking ? `${asking.label} this version` : ""}
        confirmLabel={asking?.label ?? ""}
        onClose={() => setAsking(null)}
        onConfirm={() => {
          const reason = asking?.reason.trim();
          if (!asking || !reason) return;
          return run(() => api.post(asking.path, { reason }));
        }}
      >
        <Input
          aria-label="Reason"
          placeholder="Why"
          value={asking?.reason ?? ""}
          onChange={(e) => asking && setAsking({ ...asking, reason: e.target.value })}
          required
        />
      </ConfirmDialog>

      {error && (
        <Alert variant="danger" className="text-sm">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {editing && catalog && (
        <Card asChild>
          <form
            className="grid gap-3 p-4 text-sm"
            onSubmit={(e) => {
              e.preventDefault();
              void run(() =>
                api.post(`/api/plans/${editing.plan.code}/versions`, {
                  context: editing.context,
                  reason: editing.reason,
                }),
              );
            }}
          >
            <p className="font-medium">New version of {editing.plan.code}</p>
            <ContextBuilder
              value={editing.context}
              catalog={catalog}
              onChange={(context) => setEditing({ ...editing, context })}
            />
            <Input
              placeholder="Why this change"
              value={editing.reason}
              onChange={(e) => setEditing({ ...editing, reason: e.target.value })}
              required
            />
            <div className="flex gap-2">
              <Button type="submit" disabled={busy}>
                Save as draft
              </Button>
              <Button variant="outline" type="button" onClick={() => setEditing(null)}>
                Cancel
              </Button>
            </div>
          </form>
        </Card>
      )}

      {plans === null && !error && <LoadingState rows={4} label="Loading plans" />}
      {plans && (
        <Card asChild>
          <section className="overflow-x-auto">
            <Table className="min-w-[900px]">
              <TableHeader>
                <TableRow>
                  <TableHead>Plan</TableHead>
                  <TableHead>Runs when</TableHead>
                  <TableHead>State · replay</TableHead>
                  <TableHead className="w-44" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {plans.map((p) => (
                  <Version
                    key={`${p.code}-${p.version}`}
                    plan={p}
                    busy={busy}
                    approver={approver}
                    manager={manager}
                    onAct={act}
                    onEdit={(plan) =>
                      setEditing({ plan, context: plan.context as Predicate[], reason: "" })
                    }
                  />
                ))}
              </TableBody>
            </Table>
          </section>
        </Card>
      )}

      <Card className="p-4 text-sm">
        <div className="mb-2 flex items-center justify-between">
          <p className="font-medium">Offline loop</p>
          {manager &&
            [...latest.values()].map((p) => (
              <Button
                key={p.code}
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() =>
                  void run(() =>
                    api.post("/api/plans/loops", {
                      code: p.code,
                      goal: p.goal,
                      runbook: p.runbook,
                      base_context: p.context,
                    }),
                  )
                }
              >
                Revise {p.code} from history
              </Button>
            ))}
        </div>
        {loops.length === 0 && <p className="text-xs text-muted-foreground">No loop has run yet.</p>}
        {loops.map((l) => (
          <div key={l.id} className="border-t py-2 text-xs">
            <p>
              <Badge variant={l.state === "failed" ? "danger" : "neutral"}>{l.state}</Badge> {l.code} · {l.requested_by} ·{" "}
              {dateTime(l.created_at)} · stopped: {l.stop || "—"}
              {l.result_version != null && ` · drafted v${l.result_version}`}
            </p>
            <p className="text-muted-foreground">
              train {l.dataset_counts.train ?? 0} · validation {l.dataset_counts.validation ?? 0} · holdout{" "}
              {l.dataset_counts.holdout ?? 0} (read only at approval)
            </p>
            {l.rounds.map((r, i) => (
              <p key={i}>
                Round {r.round as number}
                {r.pruned ? " (weak conditions pruned)" : ""}:{" "}
                <span className="mr-3 font-mono text-xs">
                  {((r.context as Predicate[] | undefined) ?? []).map(phrase).join(" and ") || "no conditions"}
                </span>
                {"lint" in r ? (
                  <span className="text-danger">refused: {(r.lint as string[]).join("; ")}</span>
                ) : (
                  <>
                    <Score label="train" score={r.train as Record<string, unknown>} />
                    <Score label="validation" score={r.validation as Record<string, unknown>} />
                  </>
                )}
              </p>
            ))}
          </div>
        ))}
      </Card>

      <Card asChild>
        <section className="overflow-x-auto">
          <Table className="min-w-[820px]">
            <TableHeader>
              <TableRow>
                <TableHead>Intention</TableHead>
                <TableHead>Ticket · resource</TableHead>
                <TableHead>State</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {intentions.length === 0 && (
                <TableRow>
                  <TableCell colSpan={3} className="text-xs text-muted-foreground">
                    No plan has applied to a ticket yet.
                  </TableCell>
                </TableRow>
              )}
              {intentions.map((i) => (
                <TableRow key={i.id}>
                  <TableCell className="text-xs">
                    <span className="font-mono">
                      {i.plan} v{i.version}
                    </span>{" "}
                    · {i.mode} · {dateTime(i.created_at)}
                  </TableCell>
                  <TableCell className="text-xs">
                    <a className="underline" href={`/tickets/${i.ticket}`}>
                      {i.ticket}
                    </a>{" "}
                    · <span className="font-mono">{i.resource_id}</span>
                  </TableCell>
                  <TableCell className="text-xs">
                    <Badge variant={INTENTION_BADGE[i.state] ?? "neutral"}>{i.state}</Badge>
                    {i.reason_code && <span className="ml-2 font-mono">{i.reason_code}</span>}
                    {i.detail && <p className="text-muted-foreground">{i.detail}</p>}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      </Card>
    </Page>
  );
}
