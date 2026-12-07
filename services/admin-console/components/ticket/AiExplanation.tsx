"use client";

// How the AI and the rules handled one ticket: the decision, the suggestion and its scores, the
// assistant's steps, and the chat before the ticket.

import { useCallback, useEffect, useState } from "react";
import AgentChat from "@/components/ticket/AgentChat";
import AgentTrace from "@/components/AgentTrace";
import TrustSignalsPanel, { type TrustSignalsPanelProps } from "@/components/TrustSignalsPanel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Disclosure } from "@/components/ui/motion";
import { Decision, Proposal } from "@/components/ui/panel";
import { ApiError, api } from "@/lib/api";
import { BRANCH_LABEL, INTENT_LABEL, reasonText } from "@/lib/explain";
import { humanize, percent } from "@/lib/format";
import type { StaffTicketDetail } from "@/lib/types/generated";

interface ReviewScores {
  trust_signals: TrustSignalsPanelProps["trustSignals"];
  routing_decisions: TrustSignalsPanelProps["routingDecision"][];
}

export default function AiExplanation({ detail, canSeeScores }: { detail: StaffTicketDetail; canSeeScores: boolean }) {
  const [reviewItem, setReviewItem] = useState<ReviewScores | null>(null);
  const [failed, setFailed] = useState(false);
  const itemId = (detail.review ?? detail.reviews[0])?.id;

  const load = useCallback(() => {
    if (!itemId || !canSeeScores) return;
    setFailed(false);
    api
      .get<ReviewScores>(`/api/review/items/${itemId}`)
      .then(setReviewItem)
      .catch((err) => setFailed(!(err instanceof ApiError && err.status === 403)));
  }, [itemId, canSeeScores]);

  useEffect(load, [load]);

  const latest = detail.routing[0];
  const steps = detail.agent_steps ?? [];
  const conversation = detail.review ? [] : (detail.agent_conversation ?? []);

  return (
    <div className="flex flex-col gap-5">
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
                        <dt className="text-muted-foreground">Automatic fix</dt>
                        <dd>
                          {detail.ai.proposed_intent
                            ? INTENT_LABEL[detail.ai.proposed_intent] ?? humanize(detail.ai.proposed_intent)
                            : "Not proposed"}
                        </dd>
                        <dt className="text-muted-foreground">Tags</dt>
                        <dd>
                          {detail.ai.tags && detail.ai.tags.length > 0 ? (
                            <span className="flex flex-wrap gap-1.5">
                              {detail.ai.tags.map((tag, idx) => (
                                <span key={tag.slug} className={idx === 0 ? "font-medium" : ""}>
                                  {idx === 0 ? "★ " : ""}
                                  {tag.slug}{" "}
                                  <span className="text-muted-foreground">({percent(tag.score, 0)})</span>
                                </span>
                              ))}
                            </span>
                          ) : (
                            <>
                              {detail.ai.category ?? "Not chosen"}
                              {detail.ai.category && detail.ai.category_confidence !== null && (
                                <span className="text-muted-foreground">
                                  {" "}
                                  · {percent(detail.ai.category_confidence, 0)} sure
                                </span>
                              )}
                            </>
                          )}
                        </dd>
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
                    <Disclosure
                      showChevron
                      summary="Show the scores"
                      summaryClassName="inline-flex min-h-8 items-center gap-1 text-sm font-medium text-primary hover:underline"
                      bodyClassName="pt-3"
                    >
                      <TrustSignalsPanel
                        trustSignals={reviewItem.trust_signals}
                        routingDecision={reviewItem.routing_decisions[0] ?? null}
                      />
                    </Disclosure>
                  )}
                </div>
              )}
      {failed && (
        <p className="text-sm text-muted-foreground">
          Couldn&apos;t load the scores.{" "}
          <Button variant="link" size="inline" onClick={load}>
            Try again
          </Button>
        </p>
      )}
      {(detail.agent_trace || steps.length > 0) && (
        <section className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold">What the chat assistant checked</h3>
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
        </section>
      )}
      {conversation.length > 0 && (
        <section className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold">The chat before this ticket</h3>
          <AgentChat turns={conversation} />
        </section>
      )}
    </div>
  );
}
