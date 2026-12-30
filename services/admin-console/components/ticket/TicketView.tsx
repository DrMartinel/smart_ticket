"use client";

// One ticket: the problem, the one thing to do next and the replies, with its facts beside them.

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Columns2, X } from "lucide-react";
import AgentDrafts from "@/components/AgentDrafts";
import ActionBar from "@/components/ticket/ActionBar";
import CuesPanel from "@/components/CuesPanel";
import CuesStrip from "@/components/ticket/CuesStrip";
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
import AgentChat from "@/components/ticket/AgentChat";
import AiExplanation from "@/components/ticket/AiExplanation";
import Activity from "@/components/ticket/Activity";
import Fold from "@/components/ticket/Fold";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import IncidentSummary from "@/components/ticket/IncidentSummary";
import LinkIncidentDialog from "@/components/ticket/LinkIncidentDialog";
import MoveDialog from "@/components/ticket/MoveDialog";
import Reopened from "@/components/ticket/Reopened";
import ResolvePanel from "@/components/ticket/ResolvePanel";
import CatchUpCard from "@/components/ticket/CatchUpCard";
import SolvedBeforePanel from "@/components/ticket/SolvedBeforePanel";
import ReviewDecision from "@/components/ticket/ReviewDecision";
import NextStepBar from "@/components/ticket/NextStepBar";
import { ticketEvents } from "@/components/ticket/Timeline";
import { moveRefusal } from "@/components/ticket/useMoveForm";
import WorkflowMap from "@/components/ticket/WorkflowMap";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Facts, Panel } from "@/components/ui/panel";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import { agentApi } from "@/lib/agent";
import { ApiError, api } from "@/lib/api";
import { useCues } from "@/lib/useCues";
import { useCatchUpBrief } from "@/lib/useCatchUpBrief";
import { useSolvedBefore } from "@/lib/useSolvedBefore";
import { useSplitTab } from "@/lib/useSplitTab";
import { cn } from "@/lib/utils";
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
  moveName,
  needsForm,
} from "@/lib/lifecycle";
import { ownerText, statusText, teamText } from "@/lib/next-step";
import { useRegisterPageContext } from "@/lib/page-context";
import { P, can } from "@/lib/permissions";
import type { AgentActionOut, ReassignOptionsOut, RunbookExecutionOut, RunbookPanelOut, Stage, StaffTicketDetail, StaffTicketPage, TicketRunbooksOut } from "@/lib/types/generated";

// Refusals after which a decision draft can no longer be applied.
const DRAFT_GONE = new Set(["agent_action_expired", "agent_action_not_pending", "not_pending"]);
// How often a running move is checked.
const MOVE_POLL_MS = 4000;
// Reviews whose decision is more than whether the type is right.
const FULL_FORM_QUEUES = new Set(["injection", "pii_verify", "runbook_approval"]);
const SECURITY_QUEUES = new Set(["injection", "pii_verify"]);
const FULL_FORM_ACTIONS = new Set(["reject", "escalate"]);

const TAB_LABEL: Record<string, string> = {
  activity: "Activity",
  cues: "Cues",
  runbooks: "Runbooks",
  solved: "Solved before",
  details: "Details",
  ai: "How the AI got here",
};

export default function TicketView({
  id,
  back = false,
  moveTo = null,
  changes = 0,
  onMoveShown,
  onChanged,
  onOpen,
}: {
  id: string;
  back?: boolean;
  // The status to open the move form for.
  moveTo?: string | null;
  // Changes when the ticket should be read again.
  changes?: number;
  onMoveShown?: () => void;
  onChanged?: () => void;
  // Opens another ticket in place of this one.
  onOpen?: (id: string) => void;
}) {
  const router = useRouter();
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
  const [error, setError] = useState<"missing" | "failed" | null>(null);
  const [executions, setExecutions] = useState<RunbookExecutionOut[]>([]);
  const [proposedExecutions, setProposedExecutions] = useState<RunbookExecutionOut[]>([]);
  const [executionsFailed, setExecutionsFailed] = useState(false);
  // Who had the ticket when it was last read.
  const ownerSeen = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [priorityOpen, setPriorityOpen] = useState(false);
  const [linkOpen, setLinkOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  const [reassign, setReassign] = useState<ReassignOptionsOut | null>(null);
  // The status a move popup or the last stage is open for.
  const [popupTo, setPopupTo] = useState<string | null>(null);
  const [tab, setTab] = useState("activity");
  const [resolvingTo, setResolvingTo] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<AgentActionOut[]>([]);
  const [draftsFailed, setDraftsFailed] = useState(false);
  // The decision draft open in the review form, and the one its answers apply (while pending).
  const [formDraft, setFormDraft] = useState<AgentActionOut | null>(null);
  const [usingDraft, setUsingDraft] = useState<AgentActionOut | null>(null);
  const readOnly = detail?.read_only ?? false;
  const works = detail !== null && !readOnly;
  const usesAgent = can(user, P.agentUse);
  const reviews = can(user, P.reviewQueue);
  const runsRunbooks = can(user, P.runbooksExecute);
  const reassigns = can(user, P.ticketsReassign);
  const cues = useCues(id, works && can(user, P.infraRead));
  const solved = useSolvedBefore(id, works && can(user, P.ticketsRead));
  const brief = useCatchUpBrief(id, works && can(user, P.ticketsRead), detail);
  // The comment a brief's link last pointed at.
  const [pointedAt, setPointedAt] = useState<string | null>(null);
  const pane = useSplitTab();

  const load = useCallback(async () => {
    let d: StaffTicketDetail;
    try {
      d = await api.get<StaffTicketDetail>(`/api/tickets/${id}/detail`);
      if (ownerSeen.current === user?.username && d.assignee && d.assignee !== ownerSeen.current)
        toast.info(`${d.public_id} now belongs to ${d.assignee}.`);
      ownerSeen.current = d.assignee;
      setDetail(d);
      if (usesAgent && !d.read_only) {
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
      if (d.read_only) {
        setReassign(null);
        setMoves([]);
        setDrafts([]);
      }
      if (reassigns && !d.read_only)
        try {
          setReassign(await api.get<ReassignOptionsOut>(`/api/tickets/${id}/reassign-options`));
        } catch {
          setReassign(null);
        }
      if (runsRunbooks && !d.read_only) {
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
        d.read_only ? [] : api.get<TicketMove[]>(`/api/lifecycle/tickets/${id}/transitions`),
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
  }, [user, load, changes]);

  useEffect(() => {
    if (!moveTo || !detail || !lifecycle) return;
    onMoveShown?.();
    const move = moves.find((m) => m.status.id === moveTo);
    if (!move) toast.error("This ticket can't make that move any more.");
    else if (move.status.kind === "completed" && detail.stage === "work") setResolvingTo(moveTo);
    else setPopupTo(moveTo);
  }, [moveTo, detail, lifecycle, moves, onMoveShown, toast]);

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

  useRegisterPageContext(
    detail
      ? {
          summary: {
            tab,
            status: detail.status.name,
            ...(detail.priority ? { priority: detail.priority } : {}),
            ...(detail.category ? { category: detail.category } : {}),
            ...(detail.assigned_team ? { team: detail.assigned_team } : {}),
            owner: !detail.assignee ? "unassigned" : detail.assignee === user?.username ? "you" : "assigned",
            ...(drafts.length > 0 ? { drafts: String(drafts.length) } : {}),
          },
        }
      : null,
  );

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

  const act = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await fn();
      if (done) toast.success(done);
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
  const ticketTags =
    detail.tags && detail.tags.length > 0
      ? detail.tags
      : detail.category
        ? [detail.category]
        : [];
  const aiTags =
    detail.ai?.tags && detail.ai.tags.length > 0
      ? detail.ai.tags
      : detail.ai?.category
        ? [{ slug: detail.ai.category, score: detail.ai.category_confidence ?? 0 }]
        : [];
  const renderTagChips = (slugs: string[]) =>
    slugs.length > 0 ? (
      <div className="flex flex-wrap gap-1.5">
        {slugs.map((slug, idx) => (
          <Badge key={slug} variant={idx === 0 ? "info" : "neutral"}>
            {idx === 0 ? `★ ${categoryName(slug) ?? slug}` : categoryName(slug) ?? slug}
          </Badge>
        ))}
      </div>
    ) : (
      "Not set"
    );
  const mayReveal = !readOnly && can(user, P.piiReveal);
  const canReply = !readOnly && can(user, P.ticketsComment);
  const canFill = !readOnly && can(user, P.ticketsFieldsWrite);
  const owned = Boolean(detail.assignee);
  const givesAway = !!lifecycle && !!reassign && reassign.teams.length > 0;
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
  const holder = detail.review_holder ?? null;
  const heldByOther = holder !== null && holder !== user.username;
  const fullForm =
    review !== null &&
    (FULL_FORM_QUEUES.has(review.queue) || FULL_FORM_ACTIONS.has(String((formDraft?.arguments.payload as { action_taken?: string } | undefined)?.action_taken)));

  const reviewDraft = `${id}:review:${review?.id}:`;
  const formDraftKey = `${reviewDraft}${formDraft?.action_id ?? "own"}:`;
  const decision = detail.routing[0];
  const chat = detail.agent_conversation ?? [];
  const titleRepeatsBody = detail.body_masked.startsWith(detail.subject_masked.replace(/[\s.…]+$/, ""));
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
        {aiTags.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span>The AI&apos;s tags:</span>
            {aiTags.map((t, idx) => (
              <Badge key={t.slug} variant={idx === 0 ? "info" : "neutral"}>
                {idx === 0 ? "★ " : ""}
                {categoryName(t.slug) ?? t.slug} ({percent(t.score, 0)})
              </Badge>
            ))}
            {!guess && categories.length > 0 && <span className="text-muted-foreground">· no longer active</span>}
          </div>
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
  const accepted = Boolean(detail.accepted_at);
  const deciding = stage === "work" && (!owned || !accepted);
  const manualRunbooks = (
    <ManualRunbooks
      publicId={detail.public_id}
      reporter={detail.reporter}
      canRun={!resolved && !deciding && runsRunbooks && (stage !== "work" || owned)}
      suggestion={resolved ? null : detail.ai?.proposed_runbook}
      onChanged={() => void reload()}
    />
  );

  const post = (path: string) => api.post(`/api/tickets/${id}/${path}`, { expected_version: detail.version });
  const takeIt = () => void act(() => post("take"), "This ticket is yours.");
  const acceptIt = () => void act(() => post("accept"), "Claimed. It's yours to work on.");
  const putBack = () => void act(() => post("put-back"), "Put back. Nobody has it now.");

  const openNext = async (view: "work" | "review") => {
    try {
      const { items } = await api.get<StaffTicketPage>(`/api/tickets?view=${view}`);
      const next = items.find(
        (t) =>
          t.public_id !== id &&
          t.status.key !== WAITING_ON_REQUESTER &&
          (!t.assignee || t.assignee === user.username) &&
          (t.stage !== "review" || t.review?.may_decide),
      );
      if (!next) toast.info(view === "review" ? "No more reviews for you." : "No more work for you right now.");
      else if (onOpen) onOpen(next.public_id);
      else router.push(`/tickets/${next.public_id}`);
    } catch {
      toast.error("Couldn't find the next ticket. Try again.");
    }
  };

  const decide = (payload: ReviewDecisionPayload) =>
    act(async () => {
      if (!review) return;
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
      const after = await api.get<StaffTicketDetail>(`/api/tickets/${id}/detail`);
      const team = after.assigned_team ? ` · team ${teamText(after.assigned_team, teams)}` : "";
      toast.success(`Review done. ${after.assignee ? `${ownerText(after, user.username)} now has it` : "Nobody has it yet"}${team}.`, {
        label: "Next review",
        onClick: () => void openNext("review"),
      });
    });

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
    if (needsForm(move, canReply)) return setPopupTo(move.status.id);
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
      ) : heldByOther ? (
        <p className="text-sm">{holder} has this ticket and decides it.</p>
      ) : (
        <div className="flex flex-col gap-4">
          {fullForm ? (
            <ReviewForm
              key={formDraft?.action_id ?? "own"}
              draftKey={formDraftKey}
              aiCategory={guess}
              aiTags={aiTags.map((t) => t.slug)}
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
              tags={ticketTags.length > 0 ? ticketTags : aiTags.map((t) => t.slug)}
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
  const mine = detail.assignee === user.username;
  const waitingForReply = detail.status.key === WAITING_ON_REQUESTER;

  const putBackButton = mine && can(user, P.ticketsTake) && !resolved && (
    <Button variant="ghost" disabled={busy} title="Nobody has it then, and others can take it" onClick={putBack}>
      Put back
    </Button>
  );
  const takeOrPutBack = detail.may_take ? (
    <Button disabled={busy} onClick={takeIt}>
      Take this ticket
    </Button>
  ) : (
    putBackButton
  );

  const showsGraph = Boolean(lifecycle && lifecycle.map.length > 0 && !resolving);
  // Step 2: nobody has it yet, so only what helps decide to take it or reassign it.
  const showsCues = !readOnly && !resolved && !resolving && !deciding && can(user, P.infraRead);
  const showsRunbooks =
    !readOnly &&
    (deciding
      ? unfinished.length > 0
      : Boolean(runbookItem && runsRunbooks) ||
        Boolean(runsRunbooks && !resolved && !resolving) ||
        Boolean(runsRunbooks && (unfinished.length > 0 || executions.length > 0)));
  const showsSolved = !readOnly && stage !== "review" && can(user, P.ticketsRead);
  const solvedCount = solved.result?.state === "ok" ? solved.result.items.length : 0;
  const available = [
    "activity",
    ...(showsCues ? ["cues"] : []),
    ...(showsRunbooks ? ["runbooks"] : []),
    ...(showsSolved ? ["solved"] : []),
    "details",
    "ai",
  ];
  const splitTab = pane.wide && pane.split && available.includes(pane.split) ? pane.split : null;
  const inStrip = available.filter((t) => t !== splitTab);
  const shownTab = inStrip.includes(tab) ? tab : inStrip[0];
  const showTab = (name: string) => {
    if (name !== splitTab) setTab(name);
  };
  const showComment = (commentId: string) => {
    showTab("activity");
    setPointedAt(commentId);
    requestAnimationFrame(() => document.getElementById(`comment-${commentId}`)?.scrollIntoView({ behavior: "smooth", block: "center" }));
  };
  const runbookCount =
    unfinished.length + (runbookItem && can(user, P.runbooksExecute) ? 1 : 0) + (detail.ai?.proposed_runbook && !resolved ? 1 : 0);

  const notes = {
    review:
      decision?.branch !== "auto_route"
        ? "Checked by a person"
        : decision.reason_code === "all_checks_passed"
          ? "Routed automatically"
          : "Routed, but the AI was unsure",
    take: mine ? "By you" : detail.assignee ? `By ${detail.assignee}` : undefined,
  };

  const bodies = {
    activity: (
      <>
          {!readOnly && stage !== "review" && can(user, P.ticketsRead) && <CatchUpCard brief={brief} onShowComment={showComment} />}
          <Activity
            publicId={detail.public_id}
            version={detail.version}
            events={events}
            canWrite={canReply && stage === "work" && owned}
            pointedAt={pointedAt}
            hideWhenEmpty={detail.stage === "review"}
            title={false}
            onChanged={() => void reload()}
          />
      </>
    ),
    cues: (
      <>
            <CuesPanel cues={cues} customer={detail.customer?.name ?? null} />
      </>
    ),
    solved: <SolvedBeforePanel solved={solved} />,
    runbooks: (
      <>
            {runbookItem && can(user, P.runbooksExecute) && (
              <Panel title="Automatic fix" data-tour="ticket-runbook">
                <RunbookPanel key={`${runbookItem.id}:${runbookItem.state}`} itemId={runbookItem.id} onChanged={() => void reload()} />
              </Panel>
            )}
            {runsRunbooks && manualRunbooks}
      </>
    ),
    details: (
      <>
          <Facts termWidth="120px" className="[&_*]:whitespace-normal">
            <dt className="text-muted-foreground">Status</dt>
            <dd>
              <StatusChip name={detail.status.name} color={detail.status.color} />
            </dd>
            <dt className="text-muted-foreground">Tags</dt>
            <dd>{renderTagChips(ticketTags)}</dd>
            <dt className="text-muted-foreground">Team</dt>
            <dd>{teamName ?? "None"}</dd>
            {(detail.incident || (can(user, P.incidentsManage) && !resolved && !readOnly)) && (
              <>
                <dt className="text-muted-foreground">Incident</dt>
                <dd>
                  {detail.incident ? (
                    detail.incident.title
                  ) : (
                    <Button variant="link" size="inline" onClick={() => setLinkOpen(true)}>
                      Link to an incident
                    </Button>
                  )}
                </dd>
              </>
            )}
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
            {lifecycle?.field_values
              .filter((v) => v.value !== null && v.value !== "" && v.value !== false)
              .map((v) => (
                <div key={v.field_id} className="contents">
                  <dt className="text-muted-foreground">{v.field_name}</dt>
                  <dd className="break-words whitespace-pre-wrap">{v.value === true ? "Yes" : String(v.value)}</dd>
                </div>
              ))}
          </Facts>
      </>
    ),
    ai: (
      <>
          <AiExplanation detail={detail} canSeeScores={reviews} />
      </>
    ),
  };

  const nextStepBar = () => {
    if (readOnly)
      return (
        <NextStepBar
          step={resolved ? "done" : stage === "review" ? "review" : owned && accepted ? "work" : "take"}
          notes={notes}
          title="You passed this ticket on"
          detail="You can still read it, but not change it"
        />
      );
    if (resolved) return (
        <NextStepBar step="done" notes={notes} title="Finished" detail="Nothing left to do">
          <Button variant="outline" onClick={() => void openNext("work")}>
            Next ticket
          </Button>
        </NextStepBar>
      );
    if (resolving)
      return <NextStepBar step="resolve" notes={notes} title="Last step" detail="Fill in the form below to resolve this ticket" />;
    if (stage === "review") {
      if (!review) return <NextStepBar step="review" title="Being sorted" detail="Nothing to do yet" />;
      if (!decides) return <NextStepBar step="review" title="Waiting for a decision" detail={otherDecider} />;
      if (heldByOther)
        return (
          <NextStepBar step="review" title={`${holder} is reviewing this ticket`}>
            {reassign?.may_take_over && (
              <Button variant="outline" onClick={() => setReassignOpen(true)}>
                Take over
              </Button>
            )}
          </NextStepBar>
        );
      return (
        <NextStepBar step="review" title="Review this ticket" detail={QUEUE_LABEL[review.queue] ?? humanize(review.queue)}>
          {takeOrPutBack}
        </NextStepBar>
      );
    }
    if (!owned)
      return (
        <NextStepBar
          step="take"
          notes={notes}
          title="Nobody has this ticket yet"
          detail={detail.may_take ? undefined : teamName ? `Someone in team ${teamName} can take it` : "It has no team"}
        >
          {detail.may_take
            ? takeOrPutBack
            : givesAway && <Button onClick={() => setReassignOpen(true)}>Give it to someone</Button>}
        </NextStepBar>
      );
    if (!accepted)
      return mine ? (
        <NextStepBar step="take" notes={notes} title="This ticket was routed to you" detail="Claim it to start working, or reassign it if it isn't yours">
          <Button disabled={busy} onClick={acceptIt}>
            Claim this ticket
          </Button>
          {givesAway && (
            <Button variant="outline" disabled={busy} onClick={() => setReassignOpen(true)}>
              Reassign
            </Button>
          )}
        </NextStepBar>
      ) : (
        <NextStepBar step="take" notes={notes} title={`Waiting for ${detail.assignee} to claim it`} detail="You can still reply or add a note" />
      );
    if (lifecycle?.waiting_transform)
      return <NextStepBar step="work" notes={notes} title="A move is running" detail="You can continue when it finishes" />;
    return (
      <NextStepBar
        step="work"
        notes={notes}
        title={waitingForReply ? "Waiting for their reply" : mine ? "Work on this ticket" : `${detail.assignee} is working on it`}
        detail={
          waitingForReply
            ? "You can continue when they answer"
            : mine && showsGraph
              ? "Reply below, and move it on in Status when you're done"
              : !mine && !detail.may_take
                ? "You can still reply or add a note"
                : undefined
        }
      >
        {detail.may_take && takeOrPutBack}
      </NextStepBar>
    );
  };


  return (
    <div ref={pane.ref} className="@container flex min-w-0 flex-col gap-5">
      <header className="flex flex-col gap-2 motion-safe:animate-in motion-safe:fade-in-0 duration-300 fill-mode-backwards motion-safe:slide-in-from-top-1">
        {back && (
          <Link href="/tickets" className="inline-flex min-h-8 items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeft className="size-4" aria-hidden />
            Work
          </Link>
        )}
        <h1 className={`font-display font-semibold tracking-tight text-balance ${titleRepeatsBody ? "num text-lg" : "text-xl leading-7"}`}>
          {titleRepeatsBody ? detail.public_id : detail.subject_masked}
        </h1>
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
          <span className="contents @[640px]:hidden">
            <Deadline badge={detail.sla} />
            {detail.priority === "P1" && <span className="font-semibold text-foreground">Urgent</span>}
            <span>{ownerText(detail, user.username)}</span>
          </span>
          {!titleRepeatsBody && <span className="num text-xs">{detail.public_id}</span>}
        </p>
      </header>

      <div className="motion-safe:animate-in motion-safe:fade-in-0 duration-300 fill-mode-backwards [animation-delay:60ms]">{nextStepBar()}</div>

      <div
        className={cn(
          "grid min-w-0 gap-x-6 gap-y-5 @[640px]:grid-cols-[minmax(0,1fr)_236px] @[840px]:grid-cols-[minmax(0,1fr)_270px] @[1240px]:grid-cols-[minmax(0,1fr)_320px]",
        )}
      >
      <div className="flex min-w-0 flex-col gap-5 motion-safe:animate-in motion-safe:fade-in-0 duration-300 fill-mode-backwards motion-safe:slide-in-from-bottom-2 [animation-delay:120ms]">

      {detail.incident &&
        (can(user, P.incidentsRead) ? (
          <Fold title={`Part of incident: ${detail.incident.title}`} note={detail.incident.status}>
            <IncidentSummary publicId={detail.incident.public_id} />
          </Fold>
        ) : (
          !resolved && (
            <Alert>
              <AlertDescription>
                <p>
                  Part of incident <strong>{detail.incident.title}</strong> ({detail.incident.status})
                </p>
              </AlertDescription>
            </Alert>
          )
        ))}

      {detail.reopened_count > 0 && !resolved && (
        <Reopened publicId={detail.public_id} times={detail.reopened_count} version={detail.version} />
      )}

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
                  {!mine && detail.may_take && (
                    <>
                      {" "}
                      You need to{" "}
                      <Button variant="link" size="inline" className="text-xs" disabled={busy} onClick={takeIt}>
                        take this ticket
                      </Button>{" "}
                      first.
                    </>
                  )}
                </p>
              )}
            </div>
          </section>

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
                <>
                  {runbookWarning && (
                    <Alert variant="warn">
                      <AlertDescription>{runbookWarning}</AlertDescription>
                    </Alert>
                  )}
                  {cues.summary && cues.summary.needing > 0 && (
                    <Alert variant="warn">
                      <AlertDescription>
                        {cues.summary.needing} {cues.summary.needing === 1 ? "check still needs" : "checks still need"} a look. Re-check
                        before resolving.
                      </AlertDescription>
                    </Alert>
                  )}
                </>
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
                  <dt className="text-muted-foreground">Tags</dt>
                  <dd>{renderTagChips(ticketTags)}</dd>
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

      {showsCues && <CuesStrip cues={cues} onOpen={() => showTab("cues")} />}

      <div className={cn("grid min-w-0 items-start gap-6", splitTab && "grid-cols-2")}>
      <Tabs value={shownTab} onValueChange={setTab} className="gap-4">
        <TabsList variant="line" className="h-10 w-full justify-start gap-1 overflow-x-auto rounded-none border-b border-border p-0 [&>button]:flex-none [&>button]:px-3 [&>button]:rounded-none [&>button]:after:!bottom-0 [&>button]:after:bg-primary [&>button[data-state=active]]:font-semibold">
          {inStrip.includes("activity") && <TabsTrigger value="activity">Activity</TabsTrigger>}
          {inStrip.includes("cues") && <TabsTrigger value="cues">Cues</TabsTrigger>}
          {inStrip.includes("runbooks") && (
            <TabsTrigger value="runbooks">
              Runbooks
              {runbookCount > 0 && <span className="num rounded-sm bg-warn/25 px-1 text-[11px] leading-4 text-warn">{runbookCount}</span>}
            </TabsTrigger>
          )}
          {inStrip.includes("solved") && (
            <TabsTrigger value="solved">
              Solved before
              {solvedCount > 0 && <span className="num rounded-sm bg-primary-soft px-1 text-[11px] leading-4 text-primary">{solvedCount}</span>}
            </TabsTrigger>
          )}
          {inStrip.includes("details") && <TabsTrigger value="details">Details</TabsTrigger>}
          {inStrip.includes("ai") && <TabsTrigger value="ai">How the AI got here</TabsTrigger>}
          {pane.wide && (
            <Button
              type="button"
              variant="ghost"
              size="xs"
              className="ml-auto shrink-0"
              title="Show this tab in a second pane beside the others"
              onClick={() => pane.setSplit(shownTab)}
            >
              <Columns2 aria-hidden /> Split
            </Button>
          )}
        </TabsList>
        <TabsContent value="activity" className="motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 duration-200">
          {bodies.activity}
        </TabsContent>
        {showsCues && (
          <TabsContent value="cues" data-tour="ticket-cues" className="motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 duration-200">
          {bodies.cues}
        </TabsContent>
        )}
        {showsRunbooks && (
          <TabsContent value="runbooks" className="flex flex-col gap-5 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 duration-200">
          {bodies.runbooks}
        </TabsContent>
        )}
        {showsSolved && (
          <TabsContent value="solved" data-tour="ticket-solved-before" className="motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 duration-200">
            {bodies.solved}
          </TabsContent>
        )}
        <TabsContent value="details" className="motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 duration-200">
          {bodies.details}
        </TabsContent>
        <TabsContent value="ai" data-tour="ticket-what-the-ai-concluded" className="motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 duration-200">
          {bodies.ai}
        </TabsContent>
      </Tabs>
      {splitTab && (
        <section
          aria-label="Split pane"
          className="flex min-w-0 border-l border-border pl-6 flex-col gap-3 motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-right-2 duration-300 @[640px]:sticky @[640px]:top-0 @[640px]:max-h-[calc(100dvh-5rem)] @[640px]:self-start @[640px]:overflow-y-auto"
        >
          <header className="flex items-center justify-between gap-2 border-b border-border pb-2">
            <h2 className="text-sm font-semibold">{TAB_LABEL[splitTab]}</h2>
            <Button type="button" variant="ghost" size="xs" onClick={() => pane.setSplit(null)}>
              <X aria-hidden /> Close split
            </Button>
          </header>
          {bodies[splitTab as keyof typeof bodies]}
        </section>
      )}

      </div>

      {!readOnly && stage === "work" && owned && accepted && !resolving && (
        <ActionBar
          cues={showsCues ? cues : null}
          deadline={<Deadline badge={detail.sla} />}
          busy={busy}
          onReply={
            canReply
              ? () => {
                  showTab("activity");
                  window.setTimeout(() => document.getElementById("reply")?.focus(), 50);
                }
              : undefined
          }
          onChecks={showsCues ? () => showTab("cues") : undefined}
          onResolve={(() => {
            const done = moves.find((m) => m.status.kind === "completed");
            return done && !lifecycle?.waiting_transform ? () => startMove(done) : undefined;
          })()}
        />
      )}
      </div>

      <aside
        aria-label="Details"
        data-tour="ticket-details"
        className="motion-safe:animate-in motion-safe:fade-in-0 duration-300 fill-mode-backwards motion-safe:slide-in-from-right-2 [animation-delay:180ms] order-first flex min-w-0 flex-col gap-6 border-b border-border pb-5 @[640px]:order-none @[640px]:border-b-0 @[640px]:pb-0 @[640px]:sticky @[640px]:top-0 @[640px]:max-h-[calc(100dvh-5rem)] @[640px]:self-start @[640px]:overflow-y-auto @[640px]:border-t-0 @[640px]:border-l @[640px]:pt-3 @[640px]:pl-5"
      >
          {lifecycle && showsGraph && !deciding && (
            <WorkflowMap
              lifecycle={lifecycle}
              moves={moves}
              transfers={transfers}
              busy={busy}
              onMove={owned && !resolved && stage !== "review" && !lifecycle.waiting_transform ? startMove : undefined}
            />
          )}
              <Facts termWidth="76px" className="[&_*]:whitespace-normal">
                <dt className="text-muted-foreground">Priority</dt>
                <dd className="flex flex-wrap items-center gap-x-2">
                  <PriorityChip priority={detail.priority} />
                  {!readOnly && can(user, P.ticketsPriority) && (
                    <Button variant="link" size="inline" onClick={() => setPriorityOpen(true)}>
                      Change
                    </Button>
                  )}
                </dd>
                <dt className="text-muted-foreground">Deadline</dt>
                <dd>
                  {!detail.sla ? "None" : detail.sla.level === "paused" ? "Paused" : detail.sla.level === "met" ? "Met" : <Deadline badge={detail.sla} />}
                </dd>
                <dt className="text-muted-foreground">Owner</dt>
                <dd data-tour="ticket-owner">
                  {ownerText(detail, user.username)}
                  {givesAway && !resolved && (
                    <Button variant="outline" size="xs" className="ml-2" disabled={busy} onClick={() => setReassignOpen(true)}>
                      Reassign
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
              </Facts>
      </aside>
      </div>

      <LinkIncidentDialog
        publicId={detail.public_id}
        open={linkOpen}
        onClose={() => setLinkOpen(false)}
        onLinked={(incident) => {
          setLinkOpen(false);
          toast.success(`Linked to ${incident.public_id}.`);
          void reload();
        }}
      />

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
        takesOver={heldByOther && reassign.may_take_over ? user.username : null}
        onClose={() => {
          setReassignOpen(false);
        }}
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
          tags: ticketTags,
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
