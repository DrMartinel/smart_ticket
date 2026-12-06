"use client";

import { useState } from "react";
import { ChevronRight, ExternalLink, ShieldAlert } from "lucide-react";
import { reasonText } from "@/lib/explain";
import type { AgentStepOutcome, AgentTraceOut } from "@/lib/types/generated";
import { Badge } from "@/components/ui/badge";
import { Collapse, Disclosure } from "@/components/ui/motion";
import { cn } from "@/lib/utils";

const STEP_BADGE: Record<
  AgentStepOutcome,
  { label: string; variant: "ok" | "info" | "warn" | "danger" | "neutral" }
> = {
  running: { label: "Running", variant: "info" },
  ok: { label: "OK", variant: "ok" },
  confirmation_required: { label: "Confirm", variant: "info" },
  drafted: { label: "Draft", variant: "info" },
  refused: { label: "Refused", variant: "warn" },
  failed: { label: "Failed", variant: "danger" },
  unknown: { label: "Unknown", variant: "warn" },
};

/** Folded-by-default staff trace for an agent turn (console panel and hand-off ticket page). */
export default function AgentTrace({ trace, running = false }: { trace: AgentTraceOut; running?: boolean }) {
  const [open, setOpen] = useState(false);
  const decisions = trace.decisions ?? [];
  const refusals = trace.guard_refusals ?? [];
  const hasUsage = (trace.tokens_in ?? 0) > 0 || (trace.tokens_out ?? 0) > 0 || (trace.cost_usd ?? 0) > 0;

  return (
    <div className="flex flex-col gap-2 text-xs">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((was) => !was)}
        className="inline-flex w-fit items-center gap-1.5 rounded-md py-0.5 text-left text-muted-foreground transition-colors hover:text-foreground"
      >
        <ChevronRight
          aria-hidden
          className={cn("size-3.5 shrink-0 transition-transform duration-150", open && "rotate-90")}
        />
        {running && <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-primary animate-pulse" />}
        <span className="num" role={running ? "status" : undefined} aria-live={running ? "polite" : undefined}>
          {trace.summary}
        </span>
      </button>
      <Collapse open={open} mountOnOpen>
        <div className="ml-2 flex flex-col gap-2.5 border-l border-border pl-3 pt-0.5">
          {trace.steps.length > 0 && (
            <ol aria-label="Assistant trace steps" className="flex flex-col gap-2">
              {trace.steps.map((step) => {
                const badge = STEP_BADGE[step.outcome];
                const args = step.arguments_masked ?? null;
                const hasArgs = args !== null && Object.keys(args).length > 0;
                const meta: string[] = [];
                if (step.status_code != null) meta.push(`HTTP ${step.status_code}`);
                if (step.rows != null) meta.push(`${step.rows} ${step.rows === 1 ? "row" : "rows"}`);
                if (step.duration_ms != null) meta.push(`${step.duration_ms} ms`);
                return (
                  <li key={step.seq} className="flex flex-col gap-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="num text-[11px] text-muted-foreground">{step.seq}.</span>
                      <Badge variant={badge.variant}>{badge.label}</Badge>
                      <span className="font-mono text-[11px] font-medium text-foreground">
                        {step.tool ?? step.label}
                      </span>
                      {step.resource && <span className="font-mono text-[11px] text-muted-foreground">{step.resource}</span>}
                      {step.finding && <span className="num text-muted-foreground">· {step.finding}</span>}
                      {step.injection_flagged && (
                        <Badge variant="danger">
                          <ShieldAlert aria-hidden className="mr-1 size-3" />
                          Flagged
                        </Badge>
                      )}
                    </div>
                    {(step.method || step.path || meta.length > 0) && (
                      <p className="num break-all text-[11px] text-muted-foreground">
                        {step.method && step.path ? (
                          <span className="font-mono">
                            {step.method} {step.path}
                          </span>
                        ) : null}
                        {step.method && step.path && meta.length > 0 ? " · " : null}
                        {meta.join(" · ")}
                      </p>
                    )}
                    {hasArgs && (
                      <Disclosure
                        showChevron
                        className="text-[11px]"
                        summaryClassName="inline-flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground"
                        bodyClassName="pt-1"
                        summary="Arguments"
                      >
                        <pre className="max-h-36 overflow-auto whitespace-pre-wrap break-all rounded-md bg-muted px-2 py-1 font-mono">
                          {JSON.stringify(args, null, 2)}
                        </pre>
                      </Disclosure>
                    )}
                    {(step.query_sent || step.query_link) && (
                      <Disclosure
                        showChevron
                        className="text-[11px]"
                        summaryClassName="inline-flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground"
                        bodyClassName="pt-1"
                        summary="Query sent"
                      >
                        {step.query_sent && (
                          <pre className="max-h-36 overflow-auto whitespace-pre-wrap break-all rounded-md bg-muted px-2 py-1 font-mono">
                            {step.query_sent}
                          </pre>
                        )}
                        {step.query_link && (
                          <a
                            href={step.query_link}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="mt-1 inline-flex items-center gap-1 text-primary hover:underline"
                          >
                            Open query
                            <ExternalLink aria-hidden className="size-3" />
                          </a>
                        )}
                      </Disclosure>
                    )}
                  </li>
                );
              })}
            </ol>
          )}
          {decisions.length > 0 && (
            <div className="flex flex-col gap-1 border-t border-border pt-2">
              <p className="font-medium text-muted-foreground">Decider choices</p>
              <ul className="flex flex-col gap-0.5 text-[11px] text-muted-foreground">
                {decisions.map((d, i) => (
                  <li key={i} className="num">
                    Step {d.step} · <span className="font-mono text-foreground">{d.option}</span> (
                    {Math.round(d.confidence * 100)}%)
                    {d.instead_of ? (
                      <>
                        {" "}
                        instead of <span className="font-mono">{d.instead_of}</span>
                      </>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {refusals.length > 0 && (
            <div className="flex flex-col gap-1 border-t border-border pt-2">
              <p className="font-medium text-warn">Guard refusals</p>
              <ul className="flex flex-col gap-0.5 text-[11px] text-muted-foreground">
                {refusals.map((r, i) => (
                  <li key={i} className="num">
                    Step {r.step} · <span className="font-mono">{r.rule}</span> · {r.subject}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {(trace.stop_reason || trace.rejection || hasUsage) && (
            <div className="flex flex-col gap-1 border-t border-border pt-2 text-[11px] text-muted-foreground">
              {trace.stop_reason && <p>Stop reason: {reasonText(trace.stop_reason)}</p>}
              {trace.rejection && (
                <p className="text-danger">
                  Rejected action: <span className="font-mono">{trace.rejection}</span>
                </p>
              )}
              {hasUsage && (
                <p className="num">
                  Tokens: {(trace.tokens_in ?? 0).toLocaleString()} in / {(trace.tokens_out ?? 0).toLocaleString()} out
                  {trace.cost_usd != null && trace.cost_usd > 0 ? ` · $${trace.cost_usd.toFixed(4)}` : ""}
                </p>
              )}
            </div>
          )}
        </div>
      </Collapse>
    </div>
  );
}
