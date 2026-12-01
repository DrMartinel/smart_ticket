"use client";

import CommentsPanel from "@/components/CommentsPanel";
import CuesPanel from "@/components/CuesPanel";
import PriorityDialog from "@/components/PriorityDialog";
import SlaBadge, { PriorityChip } from "@/components/SlaBadge";
import ReassignDialog from "@/components/ReassignDialog";
import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { ChevronRight } from "lucide-react";
import { useRequireAuth } from "@/lib/auth";
import { api, ApiError } from "@/lib/api";
import { BRANCH_LABEL, INTENT_LABEL, QUEUE_LABEL, reasonText } from "@/lib/explain";
import { dateTime, humanize, percent, relativeTime } from "@/lib/format";
import { customerTierTone, piiLevelTone, priorityTone } from "@/lib/badges";
import PiiText from "@/components/PiiText";
import StatusChip from "@/components/StatusChip";
import ReviewForm, { type ReviewDecisionPayload } from "@/components/ReviewForm";
import RunbookPanel from "@/components/RunbookPanel";
import TicketFieldsPanel, { type TicketFieldDef, type TicketFieldValueItem } from "@/components/TicketFieldsPanel";
import TrustSignalsPanel, { type TrustSignalsPanelProps } from "@/components/TrustSignalsPanel";
import AgentDrafts from "@/components/AgentDrafts";
import AgentTrace from "@/components/AgentTrace";
import { agentApi } from "@/lib/agent";
import type { AgentActionOut, StaffTicketDetail } from "@/lib/types/generated";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Page, PageHeader } from "@/components/ui/page-header";
import { Decision, Panel, Proposal } from "@/components/ui/panel";
import { ErrorState, LoadingState, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import { KIND_LABEL, type StatusKind } from "@/lib/lifecycle";
import { P, can, supervises } from "@/lib/permissions";

type Detail = StaffTicketDetail;

interface Lifecycle {
  status: string;
  workflow_id: string | null;
  workflow_name: string | null;
  workflow_status: { id: string; key: string; name: string; is_pipeline: boolean } | null;
  version: number;
  waiting_transform: boolean;
  fields: TicketFieldDef[];
  field_values: TicketFieldValueItem[];
}

interface Move {
  status: { id: string; key: string; name: string; color: string };
  transition_id: string | null;
  transition_name: string | null;
  rule_count: number;
}

interface Transfer {
  id: string;
  trigger: string;
  state: string;
  failure_reason: string;
  before_status_name: string | null;
  after_status_name: string | null;
  actor_username: string | null;
  created_at: string;
}

interface ReviewItemDetail {
  claimed_by: string | null;
  trust_signals: TrustSignalsPanelProps["trustSignals"];
  trust_score: number | null;
  trust_contributions: Record<string, number> | null;
  routing_decisions: TrustSignalsPanelProps["routingDecision"][];
}

const TRIAGE = new Set(["new", "awaiting_requester"]);
// Refusals after which a decision draft can no longer be applied.
const DRAFT_GONE = new Set(["agent_action_expired", "agent_action_not_pending", "not_pending"]);

export default function TicketPage() {
  const user = useRequireAuth();
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [lifecycle, setLifecycle] = useState<Lifecycle | null>(null);
  const [moves, setMoves] = useState<Move[]>([]);
  const [transfers, setTransfers] = useState<Transfer[]>([]);
  const [lifecycleRefused, setLifecycleRefused] = useState(false);
  const [reviewItem, setReviewItem] = useState<ReviewItemDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [priorityOpen, setPriorityOpen] = useState(false);
  const [drafts, setDrafts] = useState<AgentActionOut[]>([]);
  const [draftsFailed, setDraftsFailed] = useState(false);
  // The decision draft open in the review form, and the one its answers apply (while pending).
  const [formDraft, setFormDraft] = useState<AgentActionOut | null>(null);
  const [usingDraft, setUsingDraft] = useState<AgentActionOut | null>(null);
  const usesAgent = can(user, P.agentUse);

  const load = useCallback(async () => {
    try {
      const d = await api.get<Detail>(`/api/tickets/${id}/detail`);
      setDetail(d);
      setReviewItem(d.review ? await api.get<ReviewItemDetail>(`/api/review/items/${d.review.id}`) : null);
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
        api.get<Lifecycle>(`/api/lifecycle/tickets/${id}`),
        api.get<Move[]>(`/api/lifecycle/tickets/${id}/transitions`),
        api.get<Transfer[]>(`/api/lifecycle/tickets/${id}/transfers`),
      ]);
      setLifecycle(l);
      setMoves(m);
      setTransfers(t);
      setLifecycleRefused(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) setLifecycleRefused(true);
      else setError("Couldn't load this ticket.");
    }
  }, [id, usesAgent]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!user) return null;
  if (error)
    return (
      <Page width="record">
        <PageHeader eyebrow="Workspace / Ticket" title="Ticket" back={{ href: "/tickets?view=all", label: "All tickets" }} />
        <ErrorState title={error} onRetry={() => { setError(null); void load(); }}>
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
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_320px]">
          <Card className="p-5"><LoadingState rows={5} label="Loading ticket" /></Card>
          <Card className="p-5"><LoadingState rows={3} /></Card>
        </div>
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

  const latest = detail.routing[0];
  const runbookItem = detail.reviews.find((r) => r.queue === "runbook_approval") ?? null;
  const mayReveal = can(user, P.piiReveal);

  return (
    <Page width="record">
      <PageHeader
        eyebrow="Workspace / Ticket"
        back={{ href: "/tickets?view=all", label: "All tickets" }}
        title={detail.subject_masked}
        meta={
          <>
            <span className="num rounded-sm bg-muted px-1.5 py-0.5 text-xs text-foreground">{detail.public_id}</span>
            <StatusChip name={detail.status.name} color={detail.status.color} />
            <span>
              from {detail.reporter_person.username} via {humanize(detail.source).toLowerCase()}
            </span>
            <span className="num text-xs" title={dateTime(detail.created_at)}>
              {relativeTime(detail.created_at)}
            </span>
          </>
        }
      />

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="flex min-w-0 flex-col gap-6">
          <Section title="Request">
            <div className="whitespace-pre-wrap text-[15px] leading-7">
              <PiiText
                publicId={detail.public_id}
                text={detail.body_masked}
                placeholders={detail.pii_placeholders ?? []}
                canReveal={mayReveal}
                isSecurity={can(user, P.piiRevealAny)}
              />
            </div>
            {mayReveal && (detail.pii_placeholders ?? []).length > 0 && (
              <p className="mt-2 text-[11px] text-muted-foreground">
                Chips are placeholders. Click one to reveal it; you need the claim on this ticket&apos;s review item or its
                assignment, and every reveal is logged.
              </p>
            )}
          </Section>

          <Section title="What the AI concluded">
            {!latest && !detail.ai ? (
              <p className="text-sm text-muted-foreground">The triage pipeline hasn&apos;t finished with this ticket yet.</p>
            ) : (
              <div className="flex flex-col gap-4 text-sm">
                {detail.agent_handoff_reason && (
                  <p className="text-muted-foreground">
                    The assistant handed this to a person: {reasonText(detail.agent_handoff_reason)}
                  </p>
                )}
                {detail.proposed_handoff_summary && (
                  <Proposal label="Assistant's summary">
                    <p className="whitespace-pre-wrap">{detail.proposed_handoff_summary}</p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      Written by the assistant for staff. The ticket above is what the requester sent.
                    </p>
                  </Proposal>
                )}
                {detail.agent_trace ? (
                  <div>
                    <p className="mb-1 text-xs font-medium text-muted-foreground">What the assistant checked</p>
                    <AgentTrace trace={detail.agent_trace} />
                  </div>
                ) : (
                  (detail.agent_steps ?? []).length > 0 && (
                    <div>
                      <p className="mb-1 text-xs font-medium text-muted-foreground">What the assistant checked</p>
                      <ul className="flex flex-col gap-1">
                        {(detail.agent_steps ?? []).map((s, i) => (
                          <li key={i} className="flex flex-wrap items-center gap-2">
                            <span>{humanize(s.tool)}</span>
                            <span className="num text-xs text-muted-foreground">
                              {s.method} {s.path}
                            </span>
                            <Badge variant="neutral">{humanize(s.outcome)}</Badge>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )
                )}
                {(detail.agent_conversation ?? []).length > 0 && (
                  <details className="group">
                    <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 py-0.5 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground [&::-webkit-details-marker]:hidden">
                      <ChevronRight
                        aria-hidden
                        className="size-3.5 shrink-0 transition-transform duration-150 group-open:rotate-90"
                      />
                      <span>
                        The conversation that led here ({(detail.agent_conversation ?? []).length}{" "}
                        {(detail.agent_conversation ?? []).length === 1 ? "message" : "messages"})
                      </span>
                    </summary>
                    <ol className="mt-3 flex flex-col gap-4 border-l border-border pl-3.5">
                      {(detail.agent_conversation ?? []).map((t) => {
                        const isFailureHandoff =
                          t.stop_reason !== null &&
                          t.stop_reason !== "agent_needs_staff" &&
                          t.stop_reason !== "agent_unresolved";
                        return (
                          <li key={t.seq} className="flex flex-col gap-2">
                            <article className="ml-6 rounded-md bg-muted/70 px-3.5 py-2.5">
                              <div className="flex flex-wrap items-baseline justify-between gap-2 text-xs text-muted-foreground">
                                <span className="font-medium text-foreground">Requester</span>
                                <span className="num text-[11px]">{dateTime(t.queued_at)}</span>
                              </div>
                              <p className="mt-1 whitespace-pre-wrap break-words leading-6">
                                {t.message_masked ?? (
                                  <span className="italic text-muted-foreground">
                                    Withheld: this message held personal data that couldn&apos;t be masked.
                                  </span>
                                )}
                              </p>
                            </article>
                            {t.reply && (
                              <article
                                className={`mr-6 rounded-md border border-border border-l-2 bg-card px-3.5 py-2.5 ${
                                  isFailureHandoff ? "border-l-warn" : "border-l-primary/70"
                                }`}
                              >
                                <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                                  <span className="font-medium text-foreground">Assistant</span>
                                  {t.state === "awaiting_confirmation" && (
                                    <Badge variant="info">Confirmation requested</Badge>
                                  )}
                                  {t.stop_reason && (
                                    <Badge variant={isFailureHandoff ? "warn" : "neutral"}>
                                      {isFailureHandoff ? humanize(t.stop_reason) : "Handed off"}
                                    </Badge>
                                  )}
                                </div>
                                <p className="mt-1 whitespace-pre-wrap break-words leading-6">{t.reply}</p>
                              </article>
                            )}
                          </li>
                        );
                      })}
                    </ol>
                  </details>
                )}
                {latest && (
                  <Decision label={latest.held_back ? "Routing decision · shadow" : "Routing decision"}>
                    <p className="text-[15px] font-medium">{BRANCH_LABEL[latest.branch] ?? humanize(latest.branch)}</p>
                    <p className="mt-0.5 text-muted-foreground">{reasonText(latest.reason_code)}</p>
                    {latest.held_back && (
                      <p className="mt-1 text-xs text-muted-foreground">
                        Shadow: this was recorded only, because the branch&apos;s rollout flag was off; a person handles the ticket.
                      </p>
                    )}
                  </Decision>
                )}
                {detail.ai && (
                  <Proposal>
                  <dl className="grid grid-cols-[110px_minmax(0,1fr)] gap-x-4 gap-y-2 sm:grid-cols-[140px_minmax(0,1fr)]">
                    <dt className="text-muted-foreground">Proposed</dt>
                    <dd>{detail.ai.proposed_intent ? INTENT_LABEL[detail.ai.proposed_intent] ?? humanize(detail.ai.proposed_intent) : "Nothing"}</dd>
                    <dt className="text-muted-foreground">Category</dt>
                    <dd>
                      {detail.ai.category ?? "Not chosen"}
                      {detail.ai.category && detail.ai.category_confidence !== null && (
                        <span className="text-muted-foreground"> · {percent(detail.ai.category_confidence, 0)} sure</span>
                      )}
                    </dd>
                    {detail.ai.trust_score !== null && (
                      <>
                        <dt className="text-muted-foreground">Trust score</dt>
                        <dd className="num">{detail.ai.trust_score.toFixed(2)}</dd>
                      </>
                    )}
                    {detail.ai.degraded_reason && (
                      <>
                        <dt className="text-muted-foreground">Problem</dt>
                        <dd>{reasonText(detail.ai.degraded_reason)}</dd>
                      </>
                    )}
                  </dl>
                  </Proposal>
                )}
                {reviewItem && (
                  <details className="group">
                    <summary className="inline-flex min-h-8 cursor-pointer items-center text-sm font-medium text-primary hover:underline">Show the scoring details</summary>
                    <div className="mt-3">
                      <TrustSignalsPanel
                        trustSignals={reviewItem.trust_signals}
                        trustScore={reviewItem.trust_score}
                        trustContributions={reviewItem.trust_contributions}
                        routingDecision={reviewItem.routing_decisions[0] ?? null}
                      />
                    </div>
                  </details>
                )}
              </div>
            )}
          </Section>

          {draftsFailed && <p className="text-sm text-muted-foreground">Couldn&apos;t load the assistant&apos;s drafts.</p>}
          <AgentDrafts
            drafts={drafts}
            busy={busy}
            version={detail.version}
            canDecide={(d) => d.target_ref === detail.review?.id && detail.review?.state !== "pending"}
            openReview={(d) => d.target_ref === detail.review?.id}
            onUse={(d) => {
              setFormDraft(d);
              setUsingDraft(d);
            }}
            onApply={(d) => act(() => dropIfGone(d, () => agentApi.apply(d)), "Applied the assistant's draft.")}
            onDismiss={(d) => {
              if (usingDraft?.action_id === d.action_id) setUsingDraft(null);
              if (formDraft?.action_id === d.action_id) setFormDraft(null);
              void act(() => dropIfGone(d, () => agentApi.dismiss(d.action_id)), "Draft dismissed.");
            }}
          />

          {detail.review && (
            <Section
              title="Review"
              aside={
                <span className="flex items-center gap-2 text-sm">
                  <Badge variant={priorityTone(detail.review.priority)}>P{detail.review.priority}</Badge>
                  {QUEUE_LABEL[detail.review.queue] ?? humanize(detail.review.queue)}
                </span>
              }
            >
              {detail.review.state === "pending" ? (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-dashed border-border-strong px-3 py-2.5 text-sm">
                  <span>Nobody is working on this review yet. Claim it to decide what happens.</span>
                  <Button variant="outline"
                    disabled={busy}
                    onClick={() =>
                      act(() => api.post(`/api/review/items/${detail.review!.id}/claim`), "You've claimed this review.")
                    }
                  >
                    Claim it
                  </Button>
                </div>
              ) : (
                <ReviewForm
                  key={formDraft?.action_id ?? "own"}
                  aiCategory={detail.ai?.category ?? null}
                  submitting={busy}
                  initial={(formDraft?.arguments.payload ?? {}) as Partial<ReviewDecisionPayload>}
                  onSubmit={(payload: ReviewDecisionPayload) =>
                    act(async () => {
                      const path = `/api/review/items/${detail.review!.id}/decide`;
                      if (usingDraft && usingDraft.path === path) {
                        try {
                          await agentApi.apply(usingDraft, payload);
                        } catch (err) {
                          if (err instanceof ApiError && DRAFT_GONE.has(err.code ?? "")) {
                            const gone = usingDraft.action_id;
                            setUsingDraft(null);
                            setDrafts((prev) => prev.filter((a) => a.action_id !== gone));
                            throw new ApiError(
                              err.status,
                              "the draft is no longer pending; reload to check whether it was saved before saving again",
                              err.code,
                            );
                          }
                          throw err;
                        }
                      } else await api.post(path, payload);
                      setUsingDraft(null);
                      setFormDraft(null);
                    }, "Review saved.")
                  }
                />
              )}
            </Section>
          )}

          {runbookItem && can(user, P.runbooksExecute) && (
            <Section title="Runbook">
              <RunbookPanel key={`${runbookItem.id}:${runbookItem.state}`} itemId={runbookItem.id} onChanged={() => void load()} />
            </Section>
          )}

          {can(user, P.infraRead) && (
            <Section title="Cues">
              <CuesPanel publicId={detail.public_id} customer={detail.customer?.name ?? null} />
            </Section>
          )}

          <Section title="Comments">
            <CommentsPanel
              publicId={detail.public_id}
              version={detail.version}
              canWrite={can(user, P.ticketsComment) && !TRIAGE.has(detail.status.key) && !detail.resolved_at}
              canWait={moves.some((m) => m.status.key === "waiting_on_requester")}
              onChanged={() => void load()}
            />
          </Section>

          <Section title="History">
            <Timeline detail={detail} transfers={transfers} />
          </Section>
        </div>

        <aside className="flex flex-col gap-6">
          <Section title="Status">
            <StatusChip name={detail.status.name} color={detail.status.color} />
            {detail.status.kind && <p className="mt-1 text-xs text-muted-foreground">Counts as: {KIND_LABEL[detail.status.kind as StatusKind]}</p>}
            {lifecycle?.waiting_transform && (
              <Alert variant="warn" className="mt-3 text-xs"><AlertDescription>A move is in progress: its actions are running.</AlertDescription></Alert>
            )}
            <div className="mt-4">
              {!lifecycle ? (
                <p className="text-xs text-muted-foreground">Moves and the ticket&apos;s history aren&apos;t available to your role.</p>
              ) : TRIAGE.has(detail.status.key) ? (
                <p className="text-xs text-muted-foreground">
                  Triage or the requester has this ticket. It can be moved once triage has finished.
                </p>
              ) : moves.length === 0 ? (
                <p className="text-xs text-muted-foreground">No moves from here.</p>
              ) : (
                <>
                  <p className="mb-2 text-xs font-medium text-muted-foreground">Move to</p>
                  <div className="flex flex-col gap-1.5">
                    {moves.map((m) => (
                      <Button variant="outline"
                        key={m.status.id}
                        disabled={busy || lifecycle.waiting_transform}
                        onClick={() =>
                          act(
                            () =>
                              api.post(`/api/lifecycle/tickets/${id}/move`, {
                                status_id: m.status.id,
                                expected_version: lifecycle.version,
                              }),
                            `Moved to ${m.status.name}.`,
                          )
                        }
                        className="justify-between text-left"
                        title={m.transition_name ?? undefined}
                      >
                        <StatusChip name={m.status.name} color={m.status.color} />
                        {m.rule_count > 0 && (
                          <span className="text-xs text-muted-foreground">
                            {m.rule_count} check{m.rule_count > 1 ? "s" : ""}
                          </span>
                        )}
                      </Button>
                    ))}
                  </div>
                </>
              )}
            </div>
          </Section>

          {lifecycle && (
            <OwnerCard
              ticket={{
                public_id: detail.public_id,
                subject: detail.subject_masked,
                team: detail.assigned_team,
                assignee: detail.assignee,
                category: detail.category,
                version: detail.version,
              }}
              canTake={!detail.assignee && !!detail.assigned_team && can(user, P.ticketsTake) && (supervises(user, detail.assigned_team) || (user.teams ?? []).some((t) => t.team === detail.assigned_team))}
              busy={busy}
              onTake={() =>
                act(
                  () => api.post(`/api/tickets/${id}/take`, { expected_version: detail.version }),
                  "You have the ticket.",
                )
              }
              onReassigned={() => void load()}
            />
          )}

          <Section title="Details">
            <dl className="grid grid-cols-[110px_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm">
              <dt className="text-muted-foreground">Category</dt>
              <dd>{detail.category ?? "—"}</dd>
              <dt className="text-muted-foreground">Requester</dt>
              <dd className="truncate">{detail.reporter_person.email || detail.reporter_person.username}</dd>
              <dt className="text-muted-foreground">Customer</dt>
              <dd>
                {detail.customer ? (
                  <span className="flex items-center gap-2">
                    {detail.customer.name}
                    <Badge variant={customerTierTone(detail.customer.tier)}>{detail.customer.tier}</Badge>
                  </span>
                ) : detail.customer_lookup === "unavailable" ? (
                  <span className="text-warn">Customer unknown: Keystone did not answer</span>
                ) : (
                  "—"
                )}
              </dd>
              <dt className="text-muted-foreground">Personal data</dt>
              <dd>
                <Badge variant={piiLevelTone(detail.pii_level)}>PII: {humanize(detail.pii_level).toLowerCase()}</Badge>
              </dd>
              <dt className="text-muted-foreground">Priority</dt>
              <dd className="flex items-center gap-2">
                <PriorityChip priority={detail.priority} />
                {can(user, P.ticketsPriority) && (
                  <Button variant="link" size="inline" className="text-xs" onClick={() => setPriorityOpen(true)}>
                    Change…
                  </Button>
                )}
              </dd>
              <dt className="text-muted-foreground">SLA</dt>
              <dd>
                <SlaBadge badge={detail.sla} />
              </dd>
              <dt className="text-muted-foreground">Resolved</dt>
              <dd>{dateTime(detail.resolved_at)}</dd>
              <dt className="text-muted-foreground">Reopened</dt>
              <dd className="num">{detail.reopened_count}×</dd>
            </dl>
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
          </Section>

          {lifecycle && lifecycle.fields.length > 0 && (
            <TicketFieldsPanel
              publicId={detail.public_id}
              fields={lifecycle.fields}
              values={lifecycle.field_values}
              canEdit={can(user, P.ticketsFieldsWrite)}
              disabled={busy || lifecycle.waiting_transform}
              onSaved={() => {
                toast.success("Fields saved");
                void load();
              }}
            />
          )}
        </aside>
      </div>
    </Page>
  );
}

function Section({ title, aside, children }: { title: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <Panel title={title} aside={aside} data-tour={`ticket-${title.toLowerCase().replace(/[^a-z]+/g, "-")}`}>
      {children}
    </Panel>
  );
}

function OwnerCard({
  ticket,
  canTake,
  busy,
  onTake,
  onReassigned,
}: {
  ticket: { public_id: string; subject: string; team: string | null; assignee: string | null; category: string | null; version: number };
  canTake: boolean;
  busy: boolean;
  onTake: () => void;
  onReassigned: () => void;
}) {
  const [open, setOpen] = useState(false);

  return (
    <Section
      title="Owner"
      aside={
        <Button variant="link" size="inline" className="text-xs" onClick={() => setOpen(true)}>
          Reassign…
        </Button>
      }
    >
      <div className="flex items-center justify-between gap-3 text-sm">
        <div>
          <p>{ticket.assignee ?? <span className="text-muted-foreground">Unassigned</span>}</p>
          <p className="text-muted-foreground">{ticket.team ? `Team ${ticket.team}` : "No team"}</p>
        </div>
        {canTake && (
          <Button disabled={busy} onClick={onTake}>
            Take
          </Button>
        )}
      </div>
      <ReassignDialog
        open={open}
        onClose={() => setOpen(false)}
        onDone={() => {
          setOpen(false);
          onReassigned();
        }}
        ticket={ticket}
      />
    </Section>
  );
}

type Event = { at: string; title: string; detail?: string; tone?: "danger" };

function Timeline({ detail, transfers }: { detail: Detail; transfers: Transfer[] }) {
  const events: Event[] = [
    { at: detail.created_at, title: `Submitted by ${detail.reporter_person.username}` },
    ...detail.routing.map((r) => ({
      at: r.decided_at,
      title: `Triage: ${(BRANCH_LABEL[r.branch] ?? humanize(r.branch)).toLowerCase()}`,
      detail: reasonText(r.reason_code),
    })),
    ...transfers
      .filter((t) => t.before_status_name !== t.after_status_name)
      .map((t) => ({
        at: t.created_at,
        title: `${t.before_status_name ? `${t.before_status_name} → ` : ""}${t.after_status_name ?? "?"}`,
        detail:
          t.state === "failed"
            ? `Failed: ${t.failure_reason}`
            : t.state === "cancelled"
              ? `Cancelled: ${t.failure_reason}`
              : t.actor_username
                ? `by ${t.actor_username}`
                : t.trigger === "action"
                  ? "by a workflow action"
                  : t.trigger === "event"
                    ? "by an auto-transition"
                    : "by the system",
        tone: t.state === "failed" ? ("danger" as const) : undefined,
      })),
  ].sort((a, b) => b.at.localeCompare(a.at));

  return (
    <ol className="relative ml-1.5 border-l border-border">
      {events.map((e, i) => (
        <li key={`${e.at}-${i}`} className="relative pb-4 pl-5 last:pb-0">
          <span className="absolute -left-[5px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-card bg-border-strong" />
          <p className="text-sm">
            <span className="font-medium">{e.title}</span>
            <span className="num ml-2 text-xs text-muted-foreground" title={dateTime(e.at)}>
              {relativeTime(e.at)}
            </span>
          </p>
          {e.detail && (
            <p className={`text-sm ${e.tone === "danger" ? "text-danger" : "text-muted-foreground"}`}>{e.detail}</p>
          )}
        </li>
      ))}
    </ol>
  );
}
