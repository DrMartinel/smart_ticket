"use client";

import { AlertTriangle, CheckCircle2, Info, MinusCircle } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import type { CategoryEvalRunOut, CategoryReadinessOut } from "@/lib/types/generated";

function fmtPct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

/** Compact, scannable verdict card for a completed or applied Tag EvalRun (including Border Overlap warnings). */
export function EvalConclusion({
  run,
  targetSlug,
  readiness,
}: {
  run: CategoryEvalRunOut;
  targetSlug: string;
  readiness: CategoryReadinessOut | null;
}) {
  const baseline = run.baseline_metrics;
  const suggested = run.suggested_metrics;
  if (!baseline || !suggested) return null;

  const baseTarget = baseline.target_f1 ?? 0;
  const sugTarget = suggested.target_f1 ?? 0;
  const baseMacro = baseline.macro_f1;
  const sugMacro = suggested.macro_f1;
  const baseMin = baseline.min_f1;
  const sugMin = suggested.min_f1;
  const targetSupport = suggested.per_category?.[targetSlug]?.support ?? 0;

  const borderOverlaps = suggested.border_overlap_count ?? 0;
  const borderPairs = Object.entries(suggested.border_overlap_pairs ?? {}).sort(
    (a, b) => b[1] - a[1],
  );

  const counts = (run.dataset_counts ?? {}) as Record<string, unknown>;
  const isSyntheticRun =
    counts.dataset_source === "synthetic_only" || Number(counts.synthetic_seeds ?? 0) > 0;
  const testCount = Number(counts.test ?? 0);

  const testImproved =
    (sugTarget > baseTarget + 1e-6 ||
      sugMacro > baseMacro + 1e-6 ||
      sugMin > baseMin + 1e-6) &&
    sugMin >= baseMin - 1e-6 &&
    suggested.stolen_count <= baseline.stolen_count;

  const testRegressed =
    sugTarget < baseTarget - 1e-6 ||
    sugMin < baseMin - 1e-6 ||
    suggested.stolen_count > baseline.stolen_count;

  const descChanged = Boolean(
    run.suggested_description && run.suggested_description !== run.initial_description,
  );

  let title = "Already optimal";
  let subtitle = "No candidate beat the current description.";
  let borderClass = "border-border bg-muted/20";
  let Icon = MinusCircle;
  let iconClass = "text-muted-foreground";

  if (testRegressed) {
    title = "Regressed";
    subtitle = "Held-out test regressed — keep the current description.";
    borderClass = "border-danger/40 bg-danger-soft/30";
    Icon = AlertTriangle;
    iconClass = "text-danger";
  } else if (testImproved) {
    title = "Improved";
    subtitle = "Held-out test F1 increased with zero regressions.";
    borderClass = "border-ok/40 bg-ok-soft/30";
    Icon = CheckCircle2;
    iconClass = "text-ok";
  } else if (run.improved && descChanged) {
    title = "Val improved · Test flat";
    subtitle = "Refined on validation; held-out test score stayed unchanged.";
    borderClass = "border-border bg-muted/30";
    Icon = Info;
    iconClass = "text-primary";
  }

  let actionLabel = "Review errors first";
  let actionVariant: "ok" | "info" | "warn" | "neutral" = "warn";
  if (run.status === "applied") {
    actionLabel = "Applied";
    actionVariant = "ok";
  } else if (testRegressed || !run.improved || !descChanged) {
    actionLabel = "Keep current";
    actionVariant = "neutral";
  } else if (isSyntheticRun && !readiness?.has_real_eval_passed) {
    actionLabel = "Apply in Shadow Mode";
    actionVariant = "info";
  } else if (
    !isSyntheticRun &&
    sugTarget >= 0.85 &&
    sugMin >= 0.85 &&
    suggested.stolen_count === 0
  ) {
    actionLabel = "Ready for Auto-Routing";
    actionVariant = "ok";
  }

  const targetDelta = sugTarget - baseTarget;
  const deltaText =
    Math.abs(targetDelta) < 1e-4
      ? "unchanged"
      : `${targetDelta > 0 ? "+" : ""}${(targetDelta * 100).toFixed(1)}%`;
  const deltaColor =
    targetDelta > 1e-4
      ? "text-ok"
      : targetDelta < -1e-4
        ? "text-danger"
        : "text-muted-foreground";

  const hasBoundaryErrors = suggested.stolen_count > 0 || suggested.missed_count > 0;
  const errorTileColor =
    suggested.stolen_count > 0
      ? "text-danger"
      : suggested.missed_count > 0
        ? "text-warn"
        : "text-ok";

  const remainingErrors = (suggested.sample_misclassifications ?? []).slice(0, 3);

  return (
    <div className={`rounded-md border p-3.5 flex flex-col gap-3 ${borderClass}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-start gap-2 min-w-0">
          <Icon className={`size-4 mt-0.5 shrink-0 ${iconClass}`} />
          <div className="min-w-0">
            <div className="text-sm font-semibold leading-tight">{title}</div>
            <p className="text-xs text-muted-foreground mt-0.5">{subtitle}</p>
          </div>
        </div>
        <Badge variant={actionVariant}>{actionLabel}</Badge>
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <div className="rounded border bg-background/80 px-2.5 py-2">
          <div className="text-[11px] font-medium text-muted-foreground">Target F1</div>
          <div className="mt-0.5 flex items-baseline gap-1.5">
            <span className="text-sm font-semibold tabular-nums">{fmtPct(sugTarget)}</span>
            <span className={`text-[11px] tabular-nums ${deltaColor}`}>{deltaText}</span>
          </div>
        </div>

        <div className="rounded border bg-background/80 px-2.5 py-2">
          <div className="text-[11px] font-medium text-muted-foreground">Stolen / Missed</div>
          <div className={`mt-0.5 text-sm font-semibold tabular-nums ${errorTileColor}`}>
            {suggested.stolen_count} / {suggested.missed_count}
          </div>
          <div className="text-[11px] text-muted-foreground">
            {hasBoundaryErrors ? "errors on test" : "0 boundary errors"}
          </div>
        </div>

        <div className="rounded border bg-background/80 px-2.5 py-2">
          <div className="text-[11px] font-medium text-muted-foreground">Border overlaps</div>
          <div className={`mt-0.5 text-sm font-semibold tabular-nums ${borderOverlaps > 0 ? "text-warn" : "text-ok"}`}>
            {borderOverlaps}
          </div>
          <div className="text-[11px] text-muted-foreground">
            {borderOverlaps > 0 ? "multi-fired single-tag" : "sharp borders"}
          </div>
        </div>

        <div className="rounded border bg-background/80 px-2.5 py-2">
          <div className="text-[11px] font-medium text-muted-foreground">Test sample</div>
          <div className="mt-0.5 flex items-center gap-1.5">
            <span className="text-sm font-semibold tabular-nums">
              {targetSupport} {targetSlug}
            </span>
            {targetSupport < 3 && <Badge variant="warn">Low</Badge>}
          </div>
          {targetSupport >= 3 && testCount > 0 && (
            <div className="text-[11px] text-muted-foreground tabular-nums">{testCount} total</div>
          )}
        </div>
      </div>

      {borderOverlaps > 0 && (
        <Alert variant="warn">
          <AlertDescription>
            <strong>Border overlap detected:</strong> {borderOverlaps} single-tag ticket(s) fired 2+ tags (≥ 65%).
            {borderPairs.length > 0 && (
              <> Overlapping pairs: {borderPairs.map(([pair, cnt]) => `${pair} (${cnt})`).join(", ")}.</>
            )}
          </AlertDescription>
        </Alert>
      )}

      {remainingErrors.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <div className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Remaining test errors ({remainingErrors.length})
          </div>
          {remainingErrors.map((err, idx) => (
            <div
              key={`${err.id}-${idx}`}
              className="flex flex-wrap items-center justify-between gap-2 rounded border bg-background/80 px-2.5 py-1.5 text-xs"
            >
              <div className="min-w-0 flex items-center gap-2">
                <code className="shrink-0 font-semibold">{err.id}</code>
                <span className="truncate text-muted-foreground">{err.subject_masked}</span>
              </div>
              <div className="shrink-0 flex items-center gap-1 font-mono text-[11px]">
                <span>{err.truth} →</span>
                <span className="font-semibold text-danger">{err.predicted}</span>
                <span className="text-muted-foreground">({Math.round(err.confidence * 100)}%)</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
