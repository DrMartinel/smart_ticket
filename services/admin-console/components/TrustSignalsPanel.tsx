"use client";

import { branchTone } from "@/lib/badges";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";

interface RoutingDecision {
  branch: string;
  reason_code: string;
  reason_detail: string;
  gate_failed: string | null;
  /** Recorded only: the branch's rollout flag was off (ADR-0051). */
  held_back: boolean;
}

interface TrustSignals {
  retrieval: {
    rerank_top1: number;
    rerank_margin: number;
    docs_above_floor: number;
  };
  policy: {
    pii_level: string;
    injection_detected: boolean;
    mass_incident: boolean;
  };
  /** Jev's category choice (ADR-0017); absent on signals stored before it. */
  classification?: {
    category_choice?: string | null;
    category_confidence?: number;
  };
}

export interface TrustSignalsPanelProps {
  trustSignals: TrustSignals | null;
  trustScore: number | null;
  trustContributions: Record<string, number> | null;
  routingDecision: RoutingDecision | null;
}

function Bar({ value, max = 1 }: { value: number; max?: number }) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className="h-1.5 w-full overflow-hidden bg-muted">
      <div className="h-full bg-primary" style={{ width: `${pct}%` }} />
    </div>
  );
}


/**
 * Shows WHY a ticket landed where it did — reason code, the specific
 * gate that failed (if any), retrieval and category signals, and the
 * trust-score contribution breakdown. A bare number teaches a reviewer
 * nothing (spec §4.4); this exists so "why did this only score 0.62" has
 * an answer on screen, not just in a database column.
 */
export default function TrustSignalsPanel({
  trustSignals,
  trustScore,
  trustContributions,
  routingDecision,
}: TrustSignalsPanelProps) {
  if (!trustSignals || !routingDecision) {
    return (
      <Card className="p-4 text-sm text-muted-foreground">
        No AI run associated with this ticket — routed to review directly (e.g. degraded / mass incident / mask
        failure path).
      </Card>
    );
  }

  const { retrieval, policy } = trustSignals;

  return (
    <Card className="flex flex-col gap-4 p-4">
      <div className="flex items-center justify-between">
        <div>
          <Badge variant={branchTone(routingDecision.branch)}>{routingDecision.branch}</Badge>
          {routingDecision.held_back && (
            <Badge variant="neutral" className="ml-2" title="Recorded only: this branch's rollout flag was off">
              shadow
            </Badge>
          )}
        </div>
        {trustScore !== null && (
          <div className="text-right">
            <div className="text-2xl font-semibold tabular-nums">{trustScore.toFixed(2)}</div>
            <div className="text-xs text-muted-foreground">trust score</div>
          </div>
        )}
      </div>

      <div>
        <div className="text-sm font-medium">{routingDecision.reason_code}</div>
        <div className="text-sm text-muted-foreground">{routingDecision.reason_detail}</div>
        {routingDecision.gate_failed && (
          <div className="mt-1 text-xs text-muted-foreground">
            gate failed: <code>{routingDecision.gate_failed}</code>
          </div>
        )}
      </div>

      {trustContributions && Object.keys(trustContributions).length > 0 && (
        <div>
          <div className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Trust score contributions
          </div>
          <div className="flex flex-col gap-1.5">
            {Object.entries(trustContributions)
              .sort((a, b) => b[1] - a[1])
              .map(([feature, contribution]) => (
                <div key={feature} className="flex items-center gap-2 text-xs">
                  <span className="w-44 shrink-0 truncate text-muted-foreground">{feature}</span>
                  <span className={`w-14 shrink-0 text-right tabular-nums ${contribution < 0 ? "text-danger" : ""}`}>
                    {contribution >= 0 ? "+" : ""}
                    {contribution.toFixed(3)}
                  </span>
                </div>
              ))}
          </div>
        </div>
      )}

      <div>
        <div className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Retrieval</div>
        <div className="flex flex-col gap-1.5 text-xs">
          <div className="flex items-center gap-2">
            <span className="w-28 shrink-0 text-muted-foreground">rerank top1</span>
            <Bar value={retrieval.rerank_top1} />
            <span className="w-10 shrink-0 text-right tabular-nums">{retrieval.rerank_top1.toFixed(2)}</span>
          </div>
          <div className="flex items-center gap-2">
            <span className="w-28 shrink-0 text-muted-foreground">margin (top1-top2)</span>
            <Bar value={retrieval.rerank_margin} />
            <span className="w-10 shrink-0 text-right tabular-nums">{retrieval.rerank_margin.toFixed(2)}</span>
          </div>
          <div className="mt-1 flex flex-wrap gap-1.5">
            <Badge variant="neutral">
              {retrieval.docs_above_floor} docs above floor
            </Badge>
          </div>
        </div>
      </div>

      <div>
        <div className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Category</div>
        {trustSignals.classification?.category_choice ? (
          // Jev's choice is the ticket's category (ADR-0017). Whether its
          // confidence is enough is core-api's decision, shown in the
          // reason code above, so no ✓/✗ here.
          <div className="flex items-center gap-2 text-xs">
            <span className="w-28 shrink-0 text-muted-foreground">
              {trustSignals.classification.category_choice}
            </span>
            <Bar value={trustSignals.classification.category_confidence ?? 0} />
            <span className="w-10 shrink-0 text-right tabular-nums">
              {(trustSignals.classification.category_confidence ?? 0).toFixed(2)}
            </span>
          </div>
        ) : (
          <div className="text-xs text-muted-foreground">No category was chosen for this ticket.</div>
        )}
      </div>

      <div>
        <div className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Policy</div>
        <div className="flex flex-wrap gap-1.5">
          <Badge variant="neutral">
            PII: {policy.pii_level}
          </Badge>
          {policy.injection_detected && <Badge variant="danger">injection detected</Badge>}
          {policy.mass_incident && <Badge variant="warn">mass incident</Badge>}
        </div>
      </div>
    </Card>
  );
}
