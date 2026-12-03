"use client";

// One ticket: the problem, the one thing to do next and the replies, with everything else under Details.

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { ArrowLeft, Sparkles } from "lucide-react";
import AgentDrafts from "@/components/AgentDrafts";
import CuesPanel from "@/components/CuesPanel";
import PiiText from "@/components/PiiText";
import PriorityDialog from "@/components/PriorityDialog";
import ReassignDialog from "@/components/ReassignDialog";
import ReviewForm, { type ReviewDecisionPayload } from "@/components/ReviewForm";
import RunbookPanel, { ManualRunbooks, unfinishedRunbooks } from "@/components/RunbookPanel";
import Deadline from "@/components/Deadline";
import { PriorityChip } from "@/components/SlaBadge";
import { useTours } from "@/components/tour/TourProvider";
import { useVisibleTeams } from "@/components/TeamPicker";
import StatusChip from "@/components/StatusChip";
import TicketFieldsPanel from "@/components/TicketFieldsPanel";
import AgentChat from "@/components/ticket/AgentChat";
import Activity from "@/components/ticket/Activity";
import Fold from "@/components/ticket/Fold";
import MoveDialog from "@/components/ticket/MoveDialog";
import ResolvePanel from "@/components/ticket/ResolvePanel";
import ReviewDecision from "@/components/ticket/ReviewDecision";
import NextStepBar from "@/components/ticket/NextStepBar";
import { ticketEvents } from "@/components/ticket/Timeline";
import { moveRefusal } from "@/components/ticket/useMoveForm";
import WorkBar from "@/components/ticket/WorkBar";
import WorkflowMap from "@/components/ticket/WorkflowMap";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Facts, Panel } from "@/components/ui/panel";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import { agentApi } from "@/lib/agent";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { clearDrafts } from "@/lib/drafts";
import { customerTierTone } from "@/lib/badges";
import { useCategories } from "@/lib/categories";
import { BRANCH_LABEL, QUEUE_LABEL, reasonText } from "@/lib/explain";
import { dateTime, humanize, percent, relativeTime } from "@/lib/format";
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
import type { AgentActionOut, ReassignOptionsOut, RunbookExecutionOut, RunbookPanelOut, Stage, StaffTicketDetail, TicketRunbooksOut } from "@/lib/types/generated";

// Refusals after which a decision draft can no longer be applied.
const DRAFT_GONE = new Set(["agent_action_expired", "agent_action_not_pending", "not_pending"]);
// How often a running move is checked.
const MOVE_POLL_MS = 4000;
// Reviews whose decision is more than whether the type is right.
const FULL_FORM_QUEUES = new Set(["injection", "pii_verify", "runbook_approval"]);
const SECURITY_QUEUES = new Set(["injection", "pii_verify"]);
const FULL_FORM_ACTIONS = new Set(["reject", "escalate"]);

export default function TicketView({ id, back = false, onChanged }: { id: string; back?: boolean; onChanged?: () => void }) {
  const user = useRequireAuth();
  const toast = useToast();
  const { active: touring } = useTours();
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
  const [error, setError] = useState<"missing" | "failed" | null>(null);
  const [executions, setExecutions] = useState<RunbookExecutionOut[]>([]);
  const [proposedExecutions, setProposedExecutions] = useState<RunbookExecutionOut[]>([]);
  const [executionsFailed, setExecutionsFailed] = useState(false);
  // Who had the ticket when it was last read.
  const ownerSeen = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [priorityOpen, setPriorityOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  const [reassign, setReassign] = useState<ReassignOptionsOut | null>(null);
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
  const runsRunbooks = can(user, P.runbooksExecute);
  const reassigns = can(user, P.ticketsReassign);

  const load = useCallback(async () => {
    try {
      const d = await api.get<StaffTicketDetail>(`/api/tickets/${id}/detail`);
      if (ownerSeen.current === user?.username && d.assignee && d.assignee !== ownerSeen.current)
        toast.info(`${d.public_id} now belongs to ${d.assignee}.`);
      ownerSeen.current = d.assignee;
      setDetail(d);
      if (d.review?.may_decide) {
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
      if (reassigns)
        try {
          setReassign(await api.get<ReassignOptionsOut>(`/api/tickets/${id}/reassign-options`));
        } catch {
          setReassign(null);
        }
      if (runsRunbooks) {
        try {
          const proposal = d.reviews.find((r) => r.queue === "runbook_approval");
          const [manual, proposed] = await Promise.all([
            api.get<TicketRunbooksOut>(`/api/itsm/tickets/${id}/runbooks`),
            proposal ? api.get<RunbookPanelOut>(`/api/itsm/review-items/${proposal.id}/runbook`) : null,
          ]);
          setExecutions(manual.executions);
          setProposedExecutions(proposed?.executions ?? []);
          setExecutionsFailed(false);
        } catch {
          setExecutionsFailed(true);
        }
      }
    } catch (err) {
      setError(err instanceof ApiError && (err.status === 404 || err.status === 403) ? "missing" : "failed");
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
      else setError("failed");
    }
    // The toasts are not a reason to read the ticket again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, usesAgent, reviews, reassigns, runsRunbooks, user?.username]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  const moveRunning = lifecycle?.waiting_transform ?? false;
  useEffect(() => {
    if (!moveRunning) return;
    const timer = setInterval(() => {
      if (document.hidden) return;
      void api
        .get<TicketLifecycle>(`/api/lifecycle/tickets/${id}`)
        .then(async (now) => {
          if (now.waiting_transform) return;
          clearInterval(timer);
          await load();
          onChanged?.();
        })
        // The next check tries again.
        .catch(() => undefined);
    }, MOVE_POLL_MS);
    return () => clearInterval(timer);
  }, [moveRunning, id, load, onChanged]);

  if (!user) return null;
  if (error === "missing")
    return (
      <EmptyState
        title="No such ticket"
        action={
          <Button asChild variant="outline">
            <Link href="/tickets">Back to Work</Link>
          </Button>
        }
      >
        There is no ticket {id}, or your account can&apos;t see it.
      </EmptyState>
    );
  if (error)
    return (
      <ErrorState
        title="Couldn't load this ticket."
        onRetry={() => {
          setError(null);
          void load();
        }}
      >
        The ticket service didn&apos;t respond.
      </ErrorState>
    );
  if (!detail || (!lifecycle && !lifecycleRefused)) return <LoadingState rows={6} label="Loading ticket" />;

  const reload = async () => {
    await load();
    onChanged?.();
  };

  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try {
      await fn();
      toast.success(done);
      await reload();
    } catch (err) {
      toast.error(err instanceof ApiError ? `Not done: ${err.message}` : "Not done: something went wrong. Try again.");
      await reload();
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
  const givesAway = !!lifecycle && !!reassign && reassign.teams.length > 0;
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
  const decides = review?.may_decide ?? false;
  const otherDecider =
    review && SECURITY_QUEUES.has(review.queue)
      ? "Security decides this one."
      : reviews
        ? "Someone who may run this fix decides it."
        : "A reviewer decides this one.";
  const heldByOther = review?.state === "claimed" && claimedBy !== null && claimedBy !== user.id;
  const fullForm =
    review !== null &&
    (FULL_FORM_QUEUES.has(review.queue) || FULL_FORM_ACTIONS.has(String((formDraft?.arguments.payload as { action_taken?: string } | undefined)?.action_taken)));

  const reviewDraft = `${id}:review:${review?.id}:`;
  const formDraftKey = `${reviewDraft}${formDraft?.action_id ?? "own"}:`;
  const decision = detail.routing[0];
  const chat = detail.agent_conversation ?? [];
  const whyHere = review && (
    <Panel title="Why it's here" data-tour="ticket-why">
      <div className="flex flex-col gap-3 text-sm">
        <div>
          <p className="font-medium">{QUEUE_LABEL[review.queue] ?? humanize(review.queue)}</p>
          {decision && (
            <p className="mt-0.5 text-muted-foreground">
              {BRANCH_LABEL[decision.branch] ?? humanize(decision.branch)}: {reasonText(decision.reason_code)}
            </p>
          )}
        </div>
        {detail.ai?.category && (
          <p>
            The AI&apos;s choice: <strong>{categoryName(detail.ai.category)}</strong>
            {detail.ai.category_confidence !== null && ` · ${percent(detail.ai.category_confidence, 0)} sure`}
            {!guess && categories.length > 0 && " · no longer a type"}
          </p>
        )}
        {detail.ai?.degraded_reason && detail.ai.degraded_reason !== decision?.reason_code && (
          <p className="text-muted-foreground">{reasonText(detail.ai.degraded_reason)}</p>
        )}
        {chat.length > 0 && (
          <Fold title="The chat before this ticket" note={chat.length === 1 ? "1 message" : `${chat.length} messages`}>
            <AgentChat turns={chat} />
          </Fold>
        )}
      </div>
    </Panel>
  );

  const unfinished = unfinishedRunbooks(executions);
  const waitedOn = [...unfinished, ...unfinishedRunbooks(proposedExecutions)];
  const runbookWarning = executionsFailed
    ? "Couldn't check this ticket's runbooks. Check them before you resolve."
    : waitedOn.some((e) => e.state === "unknown")
      ? "A runbook's outcome is unknown. Confirm it before you resolve."
      : waitedOn.length > 0
        ? "A runbook is still running. Wait for it before you resolve."
        : null;
  const manualRunbooks = (
    <ManualRunbooks
      publicId={detail.public_id}
      reporter={detail.reporter}
      canRun={stage === "work" && owned}
      onChanged={() => void reload()}
    />
  );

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
      clearDrafts(reviewDraft);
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
    void reload();
  };

  const held = () => {
    setPopupTo(null);
    setResolvingTo(null);
    toast.error("Not sent: your message waits for a check for personal data, so the ticket didn't move.");
    void reload();
  };

  const startMove = (move: TicketMove) => {
    if (!lifecycle) return;
    if (move.status.kind === "completed" && !resolved) return setResolvingTo(move.status.id);
    const asks = canReply && !move.waits && move.status.key === WAITING_ON_REQUESTER;
    if (asks || move.effects?.length || fieldsOf(move, lifecycle.fields, "unmet").length > 0) return setPopupTo(move.status.id);
    setBusy(true);
    void api
      .post<{ waiting_transform: boolean }>(`/api/lifecycle/tickets/${id}/move`, {
        status_id: move.status.id,
        expected_version: lifecycle.version,
      })
      .then((res) => moved(move, res.waiting_transform))
      .catch((err: unknown) => {
        toast.error(moveRefusal(err));
        void reload();
      })
      .finally(() => setBusy(false));
  };

  const decisionPanel = review && (
    <Panel title="Your decision" className="border-primary/40" data-tour="ticket-review">
      {!decides ? (
        <p className="text-sm text-muted-foreground">{otherDecider}</p>
      ) : heldByOther && !decideAnyway ? (
        <div className="flex flex-col items-start gap-2 text-sm">
          <p>Someone else is reviewing this ticket.</p>
          <Button variant="link" size="inline" onClick={() => setDecideAnyway(true)}>
            Decide it anyway
          </Button>
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          {fullForm ? (
            <ReviewForm
              key={formDraft?.action_id ?? "own"}
              draftKey={formDraftKey}
              aiCategory={guess}
              hasProposal={Boolean(detail.ai?.proposed_intent)}
              submitting={busy}
              initial={(formDraft?.arguments.payload ?? {}) as Partial<ReviewDecisionPayload>}
              onSubmit={(payload) => void decide(payload)}
            />
          ) : (
            <ReviewDecision
              key={formDraft?.action_id ?? "own"}
              draftKey={formDraftKey}
              retired={!guess && categories.length > 0 ? (detail.ai?.category ?? null) : null}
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
      if (!decides) return <NextStepBar title="Waiting for a decision" detail={otherDecider} />;
      if (heldByOther && !decideAnyway) return <NextStepBar title="Being reviewed" detail="Someone else is reviewing this ticket" />;
      return (
        <NextStepBar title="Review this ticket" detail={QUEUE_LABEL[review.queue] ?? humanize(review.queue)} />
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
            givesAway && <Button onClick={() => setReassignOpen(true)}>Give it to someone</Button>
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
        {lifecycle && <WorkBar lifecycle={lifecycle} moves={moves} busy={busy} canReply={canReply} hideUsual={Boolean(usualOnTop)} onMove={startMove} />}
      </NextStepBar>
    );
  };

  const block = (title: string, children: ReactNode, tour?: string) => (
    <section className="flex flex-col gap-2" data-tour={tour}>
      <h3 className="text-sm font-semibold">{title}</h3>
      {children}
    </section>
  );

  return (
    <div className="flex min-w-0 flex-col gap-5">
      <header className="flex flex-col gap-2">
        {back && (
          <Link href="/tickets" className="inline-flex min-h-8 items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeft className="size-4" aria-hidden />
            Work
          </Link>
        )}
        <h1 className="font-display text-xl leading-7 font-semibold tracking-tight text-balance">{detail.subject_masked}</h1>
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
          <Deadline badge={detail.sla} />
          {detail.priority === "P1" && <span className="font-semibold text-foreground">Urgent</span>}
          <span>{ownerText(detail, user.username)}</span>
          <span className="num text-xs">{detail.public_id}</span>
        </p>
      </header>

      {nextStepBar()}

          {draftsFailed && <p className="text-sm text-muted-foreground">Couldn&apos;t load the assistant&apos;s drafts.</p>}
          <AgentDrafts
            drafts={drafts}
            busy={busy}
            version={detail.version}
            canDecide={(d) => decides && d.target_ref === review?.id && !heldByOther}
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

          <section className="flex flex-col gap-3" data-tour="ticket-request">
            <div>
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
                  {review?.state === "pending" && decides && (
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

      {!resolved && !resolving && can(user, P.infraRead) && (
        <Panel title="What we know" data-tour="ticket-cues">
          <CuesPanel publicId={detail.public_id} customer={detail.customer?.name ?? null} />
        </Panel>
      )}

      {whyHere}
      {decisionPanel}

          {resolving && lifecycle && (
            <ResolvePanel
              key={resolving.status.id}
              publicId={detail.public_id}
              lifecycle={lifecycle}
              move={resolving}
              canFill={canFill}
              canReply={canReply}
              warning={
                runbookWarning && (
                  <Alert variant="warn">
                    <AlertDescription>{runbookWarning}</AlertDescription>
                  </Alert>
                )
              }
              onBack={() => setResolvingTo(null)}
              onHeld={held}
              onResolved={(waiting) => moved(resolving, waiting)}
              onOutdated={() => void reload()}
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

      {runbookItem && can(user, P.runbooksExecute) && (
        <Panel title="Automatic fix" data-tour="ticket-runbook">
                {runbookItem && (
                  <RunbookPanel key={`${runbookItem.id}:${runbookItem.state}`} itemId={runbookItem.id} onChanged={() => void reload()} />
                )}
        </Panel>
      )}

      {runsRunbooks && unfinished.length > 0 && <Panel title="Runbooks not finished">{manualRunbooks}</Panel>}

          <Activity
            publicId={detail.public_id}
            version={detail.version}
            events={events}
            canWrite={canReply && stage === "work" && owned}
            hideWhenEmpty={detail.stage === "review"}
            onChanged={() => void reload()}
          />
      <Fold title="Details" tour="ticket-details" open={touring}>
        <div className="flex flex-col gap-6">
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
                  {givesAway && (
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
                <dt className="text-muted-foreground">Opened</dt>
                <dd title={dateTime(detail.created_at)}>{relativeTime(detail.created_at)}</dd>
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
          {!resolving && lifecycle && detail.stage !== "review" && lifecycle.fields.length > 0 && block("Fields", (
              <TicketFieldsPanel
                publicId={detail.public_id}
                fields={lifecycle.fields}
                values={lifecycle.field_values}
                canEdit={canFill}
                disabled={busy || lifecycle.waiting_transform}
                onSaved={() => {
                  toast.success("Fields saved.");
                  void reload();
                }}
              />
          ), "ticket-fields")}
          {runsRunbooks && unfinished.length === 0 && (executions.length > 0 || (stage === "work" && owned)) && block("Runbooks", manualRunbooks)}
          {lifecycle && block(lifecycle.workflow_name ?? "Workflow", (
            <WorkflowMap lifecycle={lifecycle} moves={moves} transfers={transfers} />
          ))}
          <Link href={`/tickets/${detail.public_id}/ai`} data-tour="ticket-what-the-ai-concluded" className="text-sm text-primary hover:underline">
            How the AI got here
          </Link>
        </div>
      </Fold>

      {popup && lifecycle && (
        <MoveDialog
          key={popup.status.id}
          publicId={detail.public_id}
          lifecycle={lifecycle}
          move={popup}
          canFill={canFill}
          canReply={canReply}
          onClose={() => setPopupTo(null)}
          onHeld={held}
          onMoved={(waiting) => moved(popup, waiting)}
          onOutdated={() => void reload()}
        />
      )}
      {reassign && (
      <ReassignDialog
        open={reassignOpen}
        options={reassign}
        onClose={() => setReassignOpen(false)}
        onDone={() => {
          setReassignOpen(false);
          void reload();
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
      )}
      <PriorityDialog
        open={priorityOpen}
        onClose={() => setPriorityOpen(false)}
        onDone={() => {
          setPriorityOpen(false);
          void reload();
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
    </div>
  );
}
