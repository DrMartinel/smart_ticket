"use client";

// How the AI and the rules handled one ticket: the decision, the suggestion and its scores, the
// assistant's steps, the chat before the ticket, and everything that happened since.

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import AgentTrace from "@/components/AgentTrace";
import Timeline, { ticketEvents } from "@/components/ticket/Timeline";
import TrustSignalsPanel, { type TrustSignalsPanelProps } from "@/components/TrustSignalsPanel";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Page, PageHeader } from "@/components/ui/page-header";
import { Decision, Panel, Proposal } from "@/components/ui/panel";
import { ErrorState, LoadingState } from "@/components/ui/states";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { BRANCH_LABEL, INTENT_LABEL, reasonText } from "@/lib/explain";
import { dateTime, humanize, percent } from "@/lib/format";
import type { TicketTransfer } from "@/lib/lifecycle";
import { P, can } from "@/lib/permissions";
import type { StaffTicketDetail } from "@/lib/types/generated";

interface ReviewScores {
  trust_signals: TrustSignalsPanelProps["trustSignals"];
  trust_score: number | null;
  trust_contributions: Record<string, number> | null;
  routing_decisions: TrustSignalsPanelProps["routingDecision"][];
}

/** What the call returns, or nothing when the person may not read it. */
async function allowed<T>(call: Promise<T>): Promise<T | null> {
  try {
    return await call;
  } catch (err) {
    if (err instanceof ApiError && err.status === 403) return null;
    throw err;
  }
}

export default function TicketAiPage() {
  const user = useRequireAuth();
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<StaffTicketDetail | null>(null);
  const [reviewItem, setReviewItem] = useState<ReviewScores | null>(null);
  const [transfers, setTransfers] = useState<TicketTransfer[] | null>(null);
  const [failed, setFailed] = useState(false);
  const reviews = can(user, P.reviewQueue);

  const load = useCallback(async () => {
    setFailed(false);
    try {
      const d = await api.get<StaffTicketDetail>(`/api/tickets/${id}/detail`);
      const item = d.review ?? d.reviews[0];
      setReviewItem(item && reviews ? await allowed(api.get<ReviewScores>(`/api/review/items/${item.id}`)) : null);
      setTransfers(await allowed(api.get<TicketTransfer[]>(`/api/lifecycle/tickets/${id}/transfers`)));
      setDetail(d);
    } catch {
      setFailed(true);
    }
  }, [id, reviews]);

  useEffect(() => {
    if (user) void load();
  }, [user, load]);

  if (!user) return null;
  const back = { href: `/tickets/${id}`, label: "Back to the ticket" };
  if (failed || !detail)
    return (
      <Page width="record">
        <PageHeader eyebrow="Workspace / Ticket" title="How the AI got here" back={back} />
        {failed ? (
          <ErrorState title="Couldn't load this ticket." onRetry={() => void load()} />
        ) : (
          <Card className="p-5">
            <LoadingState rows={5} label="Loading" />
          </Card>
        )}
      </Page>
    );

  const latest = detail.routing[0];
  const steps = detail.agent_steps ?? [];
  const conversation = detail.agent_conversation ?? [];

  return (
    <Page width="record">
      <PageHeader
        eyebrow={`Workspace / Ticket ${detail.public_id}`}
        title="How the AI got here"
        description={detail.subject_masked}
        back={back}
      />
      <div className="flex flex-col gap-5">
        <Panel title="The decision and the suggestion">
          {!latest && !detail.ai ? (
                    <p className="text-sm text-muted-foreground">
                      The system hasn&apos;t finished sorting this ticket yet.
                    </p>
                  ) : (
                    <div className="flex flex-col gap-3 text-sm">
                      {latest && (
                        <Decision label={latest.held_back ? "What the system would have done" : "What the system decided"}>
                          <p className="text-[15px] font-medium">
                            {BRANCH_LABEL[latest.branch] ?? humanize(latest.branch)}
                          </p>
                          <p className="mt-0.5 text-muted-foreground">{reasonText(latest.reason_code)}</p>
                          {latest.held_back && (
                            <p className="mt-1 text-xs text-muted-foreground">
                              Only recorded, because this step is switched off in Rollout. A person handles the ticket.
                            </p>
                          )}
                        </Decision>
                      )}
                      {detail.ai && (
                        <Proposal label="What the AI suggested">
                          <dl className="grid grid-cols-[120px_minmax(0,1fr)] gap-x-4 gap-y-2 sm:grid-cols-[140px_minmax(0,1fr)]">
                            <dt className="text-muted-foreground">Proposed action</dt>
                            <dd>
                              {detail.ai.proposed_intent
                                ? INTENT_LABEL[detail.ai.proposed_intent] ?? humanize(detail.ai.proposed_intent)
                                : "No automated action"}
                            </dd>
                            <dt className="text-muted-foreground">Type</dt>
                            <dd>
                              {detail.ai.category ?? "Not chosen"}
                              {detail.ai.category && detail.ai.category_confidence !== null && (
                                <span className="text-muted-foreground">
                                  {" "}
                                  · {percent(detail.ai.category_confidence, 0)} sure
                                </span>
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
                          <summary className="inline-flex min-h-8 cursor-pointer items-center text-sm font-medium text-primary hover:underline">
                            Show the scores
                          </summary>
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
        </Panel>

        {(detail.agent_trace || steps.length > 0) && (
          <Panel title="What the chat assistant checked">
            {detail.agent_trace ? (
              <AgentTrace trace={detail.agent_trace} />
            ) : (
              <ul className="flex flex-col gap-1.5 text-sm">
                          {steps.map((s, i) => (
                            <li key={i} className="flex flex-wrap items-center gap-2">
                              <span>{humanize(s.tool)}</span>
                              <span className="num text-xs text-muted-foreground">
                                {s.method} {s.path}
                              </span>
                              <Badge variant="neutral">{humanize(s.outcome)}</Badge>
                            </li>
                          ))}
                        </ul>
            )}
          </Panel>
        )}

        {conversation.length > 0 && (
          <Panel title="The chat before this ticket">
            <ol className="flex flex-col gap-3 border-l border-border pl-3.5 text-sm">
                          {conversation.map((t) => {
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
          </Panel>
        )}

        <Panel title="History">
          <Timeline events={ticketEvents(detail, transfers ?? [])} />
        </Panel>
      </div>
    </Page>
  );
}
