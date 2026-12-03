"use client";

// One ticket, shown by its stage: review it, work on it, or resolve it. The problem is read on the left
// and acted on at the right.

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowRight, Sparkles } from "lucide-react";
import AgentDrafts from "@/components/AgentDrafts";
import CuesPanel from "@/components/CuesPanel";
import PiiText from "@/components/PiiText";
import PriorityDialog from "@/components/PriorityDialog";
import ReassignDialog from "@/components/ReassignDialog";
import ReviewForm, { type ReviewDecisionPayload } from "@/components/ReviewForm";
import RunbookPanel, { ManualRunbooks } from "@/components/RunbookPanel";
import SlaBadge, { PriorityChip } from "@/components/SlaBadge";
import { useVisibleTeams } from "@/components/TeamPicker";
import StatusChip from "@/components/StatusChip";
import TicketFieldsPanel from "@/components/TicketFieldsPanel";
import Activity from "@/components/ticket/Activity";
import Fold from "@/components/ticket/Fold";
import MoveDialog from "@/components/ticket/MoveDialog";
import ResolvePanel from "@/components/ticket/ResolvePanel";
import ReviewDecision from "@/components/ticket/ReviewDecision";
import NextStepBar from "@/components/ticket/NextStepBar";
import StageBar from "@/components/ticket/StageBar";
import { ticketEvents } from "@/components/ticket/Timeline";
import { moveRefusal } from "@/components/ticket/useMoveForm";
import WorkBar from "@/components/ticket/WorkBar";
import WorkflowMap from "@/components/ticket/WorkflowMap";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Page, PageHeader } from "@/components/ui/page-header";
import { Facts, Panel } from "@/components/ui/panel";
import { ErrorState, LoadingState, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import { agentApi } from "@/lib/agent";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { customerTierTone } from "@/lib/badges";
import { useCategories } from "@/lib/categories";
import { QUEUE_LABEL, reasonText } from "@/lib/explain";
import { dateTime, humanize, relativeTime } from "@/lib/format";
import {
  type TicketLifecycle,
  type TicketMove,
  type TicketTransfer,
  WAITING_ON_REQUESTER,
  fieldsOf,
  moveName,
} from "@/lib/lifecycle";
import { ownerText, statusText, teamText } from "@/lib/next-step";
import { P, can, supervises } from "@/lib/permissions";
import type { AgentActionOut, Stage, StaffTicketDetail } from "@/lib/types/generated";

// Refusals after which a decision draft can no longer be applied.
const DRAFT_GONE = new Set(["agent_action_expired", "agent_action_not_pending", "not_pending"]);
// Reviews whose decision is more than whether the type is right.
const FULL_FORM_QUEUES = new Set(["injection", "pii_verify", "runbook_approval"]);
const FULL_FORM_ACTIONS = new Set(["reject", "escalate"]);

export default function TicketPage() {
  const user = useRequireAuth();
  const { id } = useParams<{ id: string }>();
  const toast = useToast();
  const { categories } = useCategories();
  const teams = useVisibleTeams(user);
  const [detail, setDetail] = useState<StaffTicketDetail | null>(null);
  const [lifecycle, setLifecycle] = useState<TicketLifecycle | null>(null);
  const [moves, setMoves] = useState<TicketMove[]>([]);
  const [transfers, setTransfers] = useState<TicketTransfer[]>([]);
  const [lifecycleRefused, setLifecycleRefused] = useState(false);
  // Who claimed the open review, if anyone.
  const [claimedBy, setClaimedBy] = useState<string | null>(null);
  const [decideAnyway, setDecideAnyway] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [priorityOpen, setPriorityOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  // The status a move popup or the last stage is open for.
  const [popupTo, setPopupTo] = useState<string | null>(null);
  const [resolvingTo, setResolvingTo] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<AgentActionOut[]>([]);
  const [draftsFailed, setDraftsFailed] = useState(false);
  // The decision draft open in the review form, and the one its answers apply (while pending).
  const [formDraft, setFormDraft] = useState<AgentActionOut | null>(null);
  const [usingDraft, setUsingDraft] = useState<AgentActionOut | null>(null);
  const usesAgent = can(user, P.agentUse);
  const reviews = can(user, P.reviewQueue);

  const load = useCallback(async () => {
    try {
      const d = await api.get<StaffTicketDetail>(`/api/tickets/${id}/detail`);
      setDetail(d);
      if (d.review && reviews) {
        try {
          setClaimedBy((await api.get<{ claimed_by: string | null }>(`/api/review/items/${d.review.id}`)).claimed_by);
        } catch (err) {
          if (!(err instanceof ApiError && err.status === 403)) throw err;
          setClaimedBy(null);
        }
      } else setClaimedBy(null);
      if (usesAgent) {
        const items = new Set(d.reviews.map((r) => r.id));
        try {
          const all = await agentApi.actions("state=pending&kind=draft");
          const mine = all.filter((a) =>
            a.target_kind === "ticket" ? a.target_ref === d.public_id : items.has(a.target_ref),
          );
          setDrafts(mine);
          setDraftsFailed(false);
          setUsingDraft((open) => (open && mine.some((a) => a.action_id === open.action_id) ? open : null));
        } catch {
          setDraftsFailed(true);
        }
      }
    } catch {
      setError("Couldn't load this ticket.");
      return;
    }
    try {
      const [l, m, t] = await Promise.all([
        api.get<TicketLifecycle>(`/api/lifecycle/tickets/${id}`),
        api.get<TicketMove[]>(`/api/lifecycle/tickets/${id}/transitions`),
        api.get<TicketTransfer[]>(`/api/lifecycle/tickets/${id}/transfers`),
      ]);
      setLifecycle(l);
      setMoves(m);
      setTransfers(t);
      setLifecycleRefused(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) setLifecycleRefused(true);
      else setError("Couldn't load this ticket.");
    }
  }, [id, usesAgent, reviews]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!user) return null;
  if (error)
    return (
      <Page width="record">
        <PageHeader eyebrow="Workspace / Ticket" title="Ticket" back={{ href: "/tickets?view=all", label: "All tickets" }} />
        <ErrorState
          title={error}
          onRetry={() => {
            setError(null);
            void load();
          }}
        >
          It may have been removed, or the ticket service didn&apos;t respond.
        </ErrorState>
      </Page>
    );
  if (!detail || (!lifecycle && !lifecycleRefused))
    return (
      <Page width="record">
        <div className="mb-6 border-b border-border pb-5">
          <Skeleton className="mb-3 h-4 w-24" />
          <Skeleton className="h-7 w-2/3" />
          <Skeleton className="mt-3 h-4 w-1/3" />
        </div>
        <Card className="p-5">
          <LoadingState rows={5} label="Loading ticket" />
        </Card>
      </Page>
    );

  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try {
      await fn();
      toast.success(done);
      await load();
    } catch (err) {
      toast.error(err instanceof ApiError ? `Not done: ${err.message}` : "Not done: something went wrong. Try again.");
      await load();
    } finally {
      setBusy(false);
    }
  };

  const dropIfGone = async (draft: AgentActionOut, call: () => Promise<unknown>) => {
    try {
      await call();
    } catch (err) {
      if (err instanceof ApiError && DRAFT_GONE.has(err.code ?? "")) {
        setDrafts((prev) => prev.filter((a) => a.action_id !== draft.action_id));
        if (formDraft?.action_id === draft.action_id) setFormDraft(null);
      }
      throw err;
    }
  };

  const review = detail.review;
  const categoryName = (slug: string | null | undefined) => categories.find((c) => c.slug === slug)?.name ?? slug ?? null;
  // The AI's guess counts only while it is still a category.
  const guess = categories.some((c) => c.slug === detail.ai?.category) ? (detail.ai?.category ?? null) : null;
  const category = detail.category ?? guess;
  const runbookItem = detail.reviews.find((r) => r.queue === "runbook_approval") ?? null;
  const mayReveal = can(user, P.piiReveal);
  const canReply = can(user, P.ticketsComment);
  const canFill = can(user, P.ticketsFieldsWrite);
  const owned = Boolean(detail.assignee);
  const canTake =
    !owned &&
    !!detail.assigned_team &&
    can(user, P.ticketsTake) &&
    (supervises(user, detail.assigned_team) || (user.teams ?? []).some((t) => t.team === detail.assigned_team));

  const resolving = detail.stage === "work" ? moves.find((m) => m.status.id === resolvingTo) : undefined;
  const popup = moves.find((m) => m.status.id === popupTo);
  const stage: Stage = resolving ? "resolve" : detail.stage;
  const resolved = detail.stage === "resolve";
  const events = ticketEvents(detail, transfers);

  // The review, when this person decides it.
  const heldByOther = review?.state === "claimed" && claimedBy !== null && claimedBy !== user.id;
  const fullForm =
    review !== null &&
    (FULL_FORM_QUEUES.has(review.queue) || FULL_FORM_ACTIONS.has(String((formDraft?.arguments.payload as { action_taken?: string } | undefined)?.action_taken)));

  const claim = async () => {
    if (!review || review.state !== "pending") return;
    try {
      await api.post(`/api/review/items/${review.id}/claim`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409)
        throw new ApiError(409, "someone else took this review just now", err.code);
      throw err;
    }
  };

  const decide = (payload: ReviewDecisionPayload) =>
    act(async () => {
      if (!review) return;
      const now = await api.get<{ claimed_by: string | null }>(`/api/review/items/${review.id}`);
      if (now.claimed_by !== null && now.claimed_by !== user.id && !decideAnyway)
        throw new ApiError(409, "someone else took this review just now");
      const path = `/api/review/items/${review.id}/decide`;
      if (usingDraft && usingDraft.path === path) {
        try {
          await agentApi.apply(usingDraft, payload);
        } catch (err) {
          if (err instanceof ApiError && DRAFT_GONE.has(err.code ?? "")) {
            const gone = usingDraft.action_id;
            setUsingDraft(null);
            setDrafts((prev) => prev.filter((a) => a.action_id !== gone));
            throw new ApiError(err.status, "this draft is gone. Check whether it was saved before you save again", err.code);
          }
          throw err;
        }
      } else await api.post(path, payload);
      setUsingDraft(null);
      setFormDraft(null);
      setDecideAnyway(false);
    }, "Review done.");

  const moved = (move: TicketMove, waiting: boolean) => {
    setPopupTo(null);
    setResolvingTo(null);
    toast.success(
      waiting
        ? `The move to ${move.status.name} has started. It finishes when its checks are done.`
        : move.status.kind === "completed"
          ? "Ticket resolved."
          : `Moved to ${move.status.name}.`,
    );
    void load();
  };

  const startMove = (move: TicketMove) => {
    if (!lifecycle) return;
    if (move.status.kind === "completed" && !resolved) return setResolvingTo(move.status.id);
    const asks = canReply && !move.waits && move.status.key === WAITING_ON_REQUESTER;
    if (asks || fieldsOf(move, lifecycle.fields, "unmet").length > 0) return setPopupTo(move.status.id);
    setBusy(true);
    void api
      .post<{ waiting_transform: boolean }>(`/api/lifecycle/tickets/${id}/move`, {
        status_id: move.status.id,
        expected_version: lifecycle.version,
      })
      .then((res) => moved(move, res.waiting_transform))
      .catch((err: unknown) => {
        toast.error(moveRefusal(err));
        void load();
      })
      .finally(() => setBusy(false));
  };

  const decisionPanel = review && (
    <Panel id="decision" title="Your decision" className="border-primary/40" data-tour="ticket-review">
      {!reviews ? (
        <p className="text-sm text-muted-foreground">A reviewer decides this one. Your account can&apos;t.</p>
      ) : heldByOther && !decideAnyway ? (
        <div className="flex flex-col items-start gap-2 text-sm">
          <p>Someone else is reviewing this ticket.</p>
          <Button variant="link" size="inline" onClick={() => setDecideAnyway(true)}>
            Decide it anyway
          </Button>
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <p className="text-xs text-muted-foreground">Why it needs a person: {QUEUE_LABEL[review.queue] ?? humanize(review.queue)}</p>
          {fullForm ? (
            <ReviewForm
              key={formDraft?.action_id ?? "own"}
              aiCategory={guess}
              hasProposal={Boolean(detail.ai?.proposed_intent)}
              submitting={busy}
              initial={(formDraft?.arguments.payload ?? {}) as Partial<ReviewDecisionPayload>}
              onSubmit={(payload) => void decide(payload)}
            />
          ) : (
            <ReviewDecision
              key={formDraft?.action_id ?? "own"}
              category={category}
              fromAi={category !== null && category === detail.ai?.category}
              submitting={busy}
              initial={(formDraft?.arguments.payload ?? {}) as Partial<ReviewDecisionPayload>}
              onSubmit={(payload) => void decide(payload)}
            />
          )}
        </div>
      )}
    </Panel>
  );

  const teamName = detail.assigned_team ? teamText(detail.assigned_team, teams) : null;
  const usual = moves.find((m) => m.is_usual);
  const mine = detail.assignee === user.username;
  const waitingForReply = detail.status.key === WAITING_ON_REQUESTER;
  const usualOnTop = stage === "work" && mine && !lifecycle?.waiting_transform ? usual : undefined;

  const nextStepBar = () => {
    if (resolved) return <NextStepBar title="Finished" detail="Nothing left to do" />;
    if (resolving) return <NextStepBar title="Last step" detail="Fill in the form below to resolve this ticket" />;
    if (stage === "review") {
      if (!review) return <NextStepBar title="Being sorted" detail="Nothing to do yet" />;
      if (!reviews) return <NextStepBar title="Waiting for a reviewer" detail="Your account can't review tickets" />;
      if (heldByOther && !decideAnyway) return <NextStepBar title="Being reviewed" detail="Someone else is reviewing this ticket" />;
      return (
        <NextStepBar title="Review this ticket" detail={QUEUE_LABEL[review.queue] ?? humanize(review.queue)}>
          <Button
            onClick={() => {
              const panel = document.getElementById("decision");
              panel?.scrollIntoView({ behavior: "smooth", block: "center" });
              panel?.querySelector<HTMLElement>("input, button, select, textarea")?.focus({ preventScroll: true });
            }}
          >
            Go to your decision
          </Button>
        </NextStepBar>
      );
    }
    if (!owned)
      return (
        <NextStepBar
          title="Nobody has this ticket yet"
          detail={canTake ? undefined : teamName ? `Someone in team ${teamName} can take it` : "It has no team"}
        >
          {canTake ? (
            <Button
              disabled={busy}
              onClick={() =>
                void act(() => api.post(`/api/tickets/${id}/take`, { expected_version: detail.version }), "This ticket is yours.")
              }
            >
              Take this ticket
            </Button>
          ) : (
            lifecycle && <Button onClick={() => setReassignOpen(true)}>Give it to someone</Button>
          )}
        </NextStepBar>
      );
    if (lifecycle?.waiting_transform) return <NextStepBar title="A move is running" detail="You can continue when it finishes" />;
    return (
      <NextStepBar
        title={waitingForReply ? "Waiting for their reply" : mine ? "Work on this ticket" : `${detail.assignee} is working on it`}
        detail={waitingForReply ? "You can continue when they answer" : undefined}
      >
        {usualOnTop && (
          <Button disabled={busy} title={`Moves to ${usualOnTop.status.name}`} onClick={() => startMove(usualOnTop)}>
            {moveName(usualOnTop)}
          </Button>
        )}
      </NextStepBar>
    );
  };

  return (
    <Page width="record">
      <PageHeader
        eyebrow="Workspace / Ticket"
        back={{ href: "/tickets?view=all", label: "All tickets" }}
        title={detail.subject_masked}
        meta={
          <>
            <span className="num rounded-sm bg-muted px-1.5 py-0.5 text-xs text-foreground">{detail.public_id}</span>
            <PriorityChip priority={detail.priority} />
            <SlaBadge badge={detail.sla} />
            <span>
              Owner: {ownerText(detail, user.username)}
              {detail.assigned_team && ` · Team ${teamText(detail.assigned_team, teams)}`}
            </span>
            <span className="num text-xs" title={dateTime(detail.created_at)}>
              Opened {relativeTime(detail.created_at)} by {detail.reporter_person.username}
            </span>
          </>
        }
      />

      {nextStepBar()}

      <StageBar
        stage={stage}
        done={resolved}
        notes={{
          review: detail.stage !== "review" ? "Done" : review ? reviews ? "You decide" : "A reviewer decides" : "The system is sorting it",
          work: resolved || resolving ? "Done" : detail.stage === "work" ? (owned ? statusText(detail.status.name) : "Nobody yet") : "",
          resolve: resolved ? statusText(detail.status.name) : resolving ? "Last step" : "",
        }}
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="flex min-w-0 flex-col gap-6">
          {draftsFailed && <p className="text-sm text-muted-foreground">Couldn&apos;t load the assistant&apos;s drafts.</p>}
          <AgentDrafts
            drafts={drafts}
            busy={busy}
            version={detail.version}
            canDecide={(d) => reviews && d.target_ref === review?.id && !heldByOther}
            openReview={(d) => d.target_ref === review?.id}
            onUse={(d) => {
              setFormDraft(d);
              setUsingDraft(d);
            }}
            onApply={(d) => void act(() => dropIfGone(d, () => agentApi.apply(d)), "Applied the assistant's draft.")}
            onDismiss={(d) => {
              if (usingDraft?.action_id === d.action_id) setUsingDraft(null);
              if (formDraft?.action_id === d.action_id) setFormDraft(null);
              void act(() => dropIfGone(d, () => agentApi.dismiss(d.action_id)), "Draft dismissed.");
            }}
          />

          {resolving && lifecycle && (
            <ResolvePanel
              key={resolving.status.id}
              publicId={detail.public_id}
              lifecycle={lifecycle}
              move={resolving}
              canFill={canFill}
              canReply={canReply}
              onBack={() => setResolvingTo(null)}
              onResolved={(waiting) => moved(resolving, waiting)}
              onOutdated={() => void load()}
            />
          )}

          {resolved && (
            <Panel title={statusText(detail.status.name)}>
              <div className="flex flex-col gap-4">
                <Facts termWidth="140px">
                  <dt className="text-muted-foreground">Finished</dt>
                  <dd>{dateTime(detail.resolved_at)}</dd>
                  <dt className="text-muted-foreground">Type</dt>
                  <dd>{categoryName(detail.category) ?? "Not set"}</dd>
                  <dt className="text-muted-foreground">Handled by</dt>
                  <dd>{ownerText(detail, user.username)}</dd>
                  {lifecycle?.field_values
                    .filter((v) => v.value !== null && v.value !== "" && v.value !== false)
                    .map((v) => (
                      <div key={v.field_id} className="contents">
                        <dt className="text-muted-foreground">{v.field_name}</dt>
                        <dd className="break-words whitespace-pre-wrap">{v.value === true ? "Yes" : String(v.value)}</dd>
                      </div>
                    ))}
                </Facts>
                {moves.length > 0 && !lifecycle?.waiting_transform && (
                  <div className="flex flex-wrap gap-2">
                    {moves.map((m) => (
                      <Button key={m.status.id} variant="outline" disabled={busy} onClick={() => startMove(m)}>
                        {moveName(m)}
                      </Button>
                    ))}
                  </div>
                )}
              </div>
            </Panel>
          )}

          <section className="flex flex-col gap-3" data-tour="ticket-request">
            <h2 className="text-base font-semibold">What&apos;s wrong</h2>
            <div className="rounded-md border border-border bg-card px-4 py-3">
              <p className="mb-1 text-xs text-muted-foreground">Requester, in their own words</p>
              <div className="text-[15px] leading-7 break-words whitespace-pre-wrap">
                <PiiText
                  publicId={detail.public_id}
                  text={detail.body_masked}
                  placeholders={detail.pii_placeholders ?? []}
                  canReveal={mayReveal}
                  isSecurity={can(user, P.piiRevealAny)}
                />
              </div>
              {mayReveal && (detail.pii_placeholders ?? []).length > 0 && (
                <p className="mt-2 text-xs text-muted-foreground">
                  Personal data is hidden. Click a label to see it; each look is logged.
                  {review?.state === "pending" && reviews && (
                    <>
                      {" "}
                      You need to{" "}
                      <Button variant="link" size="inline" className="text-xs" disabled={busy} onClick={() => void act(claim, "This review is yours.")}>
                        take this review
                      </Button>{" "}
                      first.
                    </>
                  )}
                </p>
              )}
            </div>
            {detail.proposed_handoff_summary && (
              <div className="rounded-md border border-dashed border-proposal/50 bg-proposal-soft/45 px-4 py-3">
                <p className="mb-1 flex items-center gap-1.5 text-sm font-semibold text-proposal">
                  <Sparkles className="size-4" aria-hidden />
                  What the assistant found
                </p>
                <p className="text-sm leading-6 break-words whitespace-pre-wrap">{detail.proposed_handoff_summary}</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  A suggestion. Please check it.
                  {detail.agent_handoff_reason && ` ${reasonText(detail.agent_handoff_reason)}`}
                </p>
              </div>
            )}
          </section>

          {!resolved && !resolving && (
            <section className="flex flex-col gap-3" data-tour="ticket-cues">
              <h2 className="text-base font-semibold">What we know</h2>
              {can(user, P.infraRead) ? (
                <CuesPanel publicId={detail.public_id} customer={detail.customer?.name ?? null} />
              ) : (
                <p className="rounded-md border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
                  Your account can&apos;t see cloud checks. People with access to the Cloud pages can.
                </p>
              )}
            </section>
          )}

          {can(user, P.runbooksExecute) && (runbookItem || (stage === "work" && owned)) && (
            <Fold title="Runbooks" tour="ticket-runbook" open={Boolean(runbookItem)} note="Ready-made fixes that run by themselves">
              <div className="flex flex-col gap-4">
                {runbookItem && (
                  <RunbookPanel key={`${runbookItem.id}:${runbookItem.state}`} itemId={runbookItem.id} onChanged={() => void load()} />
                )}
                {stage === "work" && owned && (
                  <ManualRunbooks
                    publicId={detail.public_id}
                    reporter={detail.reporter}
                    canRun
                    hasProposal={Boolean(runbookItem)}
                    onChanged={() => void load()}
                  />
                )}
              </div>
            </Fold>
          )}

          <Activity
            publicId={detail.public_id}
            version={detail.version}
            events={events}
            canWrite={canReply && stage === "work" && owned}
            hideWhenEmpty={detail.stage === "review"}
            onChanged={() => void load()}
          />
        </div>

        <aside
          className={`flex min-w-0 flex-col gap-4 lg:sticky lg:top-6 lg:max-h-[calc(100dvh-3rem)] lg:self-start lg:overflow-y-auto ${
            stage === "work" ? "order-first lg:order-none" : ""
          }`}
        >
          {decisionPanel}
          {stage === "work" && owned && (
            <Panel title="Move this ticket">
              {lifecycle ? (
                <WorkBar lifecycle={lifecycle} moves={moves} busy={busy} canReply={canReply} hideUsual={Boolean(usualOnTop)} onMove={startMove} />
              ) : (
                <p className="text-sm text-muted-foreground">Your account can&apos;t move this ticket.</p>
              )}
            </Panel>
          )}

          {stage === "work" && owned && lifecycle && (
            <Fold title="Workflow" note={lifecycle.workflow_name} open>
              <WorkflowMap lifecycle={lifecycle} moves={moves} transfers={transfers} />
            </Fold>
          )}

          {detail.stage !== "review" && (
            <Fold title="Details" note="Type, customer, priority, owner" tour="ticket-details">
              <Facts termWidth="92px">
                <dt className="text-muted-foreground">Status</dt>
                <dd>
                  <StatusChip name={detail.status.name} color={detail.status.color} />
                </dd>
                <dt className="text-muted-foreground">Type</dt>
                <dd>{categoryName(detail.category) ?? "Not set"}</dd>
                <dt className="text-muted-foreground">Priority</dt>
                <dd className="flex items-center gap-2">
                  <PriorityChip priority={detail.priority} />
                  {can(user, P.ticketsPriority) && (
                    <Button variant="link" size="inline" onClick={() => setPriorityOpen(true)}>
                      Change
                    </Button>
                  )}
                </dd>
                <dt className="text-muted-foreground">Owner</dt>
                <dd data-tour="ticket-owner">
                  {ownerText(detail, user.username)}
                  {detail.assigned_team && <span className="text-muted-foreground"> · team {teamName}</span>}
                  {lifecycle && !resolved && (
                    <Button variant="link" size="inline" className="ml-2" onClick={() => setReassignOpen(true)}>
                      Give to someone else
                    </Button>
                  )}
                </dd>
                <dt className="text-muted-foreground">Customer</dt>
                <dd>
                  {detail.customer ? (
                    <span className="flex flex-wrap items-center gap-1.5">
                      {detail.customer.name}
                      <Badge variant={customerTierTone(detail.customer.tier)}>{detail.customer.tier}</Badge>
                    </span>
                  ) : detail.customer_lookup === "unavailable" ? (
                    <span className="text-warn">Couldn&apos;t look it up</span>
                  ) : (
                    "None"
                  )}
                </dd>
                <dt className="text-muted-foreground">Requester</dt>
                <dd className="break-words">{detail.reporter_person.email || detail.reporter_person.username}</dd>
                {lifecycle?.workflow_name && (
                  <>
                    <dt className="text-muted-foreground">Workflow</dt>
                    <dd>{lifecycle.workflow_name}</dd>
                  </>
                )}
                {detail.reopened_count > 0 && (
                  <>
                    <dt className="text-muted-foreground">Reopened</dt>
                    <dd className="num">{detail.reopened_count}×</dd>
                  </>
                )}
              </Facts>
            </Fold>
          )}

          {detail.stage !== "review" && !resolving && lifecycle && lifecycle.fields.length > 0 && (
            <Fold title="Fields" tour="ticket-fields">
              <TicketFieldsPanel
                publicId={detail.public_id}
                fields={lifecycle.fields}
                values={lifecycle.field_values}
                canEdit={canFill}
                disabled={busy || lifecycle.waiting_transform}
                onSaved={() => {
                  toast.success("Fields saved.");
                  void load();
                }}
              />
            </Fold>
          )}

          <Link
            href={`/tickets/${detail.public_id}/ai`}
            data-tour="ticket-what-the-ai-concluded"
            className="flex min-h-11 items-center justify-between gap-2 rounded-md border border-border bg-card px-4 py-2 text-sm font-semibold hover:bg-muted/50"
          >
            How the AI got here
            <ArrowRight className="size-4 text-muted-foreground" aria-hidden />
          </Link>
        </aside>
      </div>

      {popup && lifecycle && (
        <MoveDialog
          key={popup.status.id}
          publicId={detail.public_id}
          lifecycle={lifecycle}
          move={popup}
          canFill={canFill}
          canReply={canReply}
          onClose={() => setPopupTo(null)}
          onMoved={(waiting) => moved(popup, waiting)}
          onOutdated={() => void load()}
        />
      )}
      <ReassignDialog
        open={reassignOpen}
        onClose={() => setReassignOpen(false)}
        onDone={() => {
          setReassignOpen(false);
          void load();
        }}
        ticket={{
          public_id: detail.public_id,
          subject: detail.subject_masked,
          team: detail.assigned_team,
          assignee: detail.assignee,
          category: detail.category,
          version: detail.version,
        }}
      />
      <PriorityDialog
        open={priorityOpen}
        onClose={() => setPriorityOpen(false)}
        onDone={() => {
          setPriorityOpen(false);
          void load();
        }}
        ticket={{
          public_id: detail.public_id,
          subject: detail.subject_masked,
          category: detail.category,
          priority: detail.priority ?? null,
          version: detail.version,
          sla: detail.sla,
        }}
      />
    </Page>
  );
}
