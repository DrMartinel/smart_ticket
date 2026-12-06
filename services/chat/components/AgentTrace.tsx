"use client";

import { useState } from "react";
import { ChevronRight } from "lucide-react";
import type { AgentStepOutcome, AgentTraceOut } from "@/lib/types/generated";
import { Collapse } from "@/components/ui/motion";
import { useOptionalLocale } from "@/lib/i18n";
import { translateText } from "@/lib/phrases";
import { cn } from "@/lib/utils";

const DOT: Record<AgentStepOutcome, string> = {
  running: "bg-primary animate-pulse",
  ok: "bg-ok",
  confirmation_required: "bg-info",
  drafted: "bg-info",
  refused: "bg-warn",
  failed: "bg-danger",
  unknown: "bg-warn",
};

/** Folded-by-default live trace of what the assistant checked for one turn. */
export default function AgentTrace({ trace, running = false }: { trace: AgentTraceOut; running?: boolean }) {
  const locale = useOptionalLocale();
  const [open, setOpen] = useState(false);

  return (
    <div className="flex flex-col gap-1.5 text-xs">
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
          {translateText(trace.summary, locale)}
        </span>
      </button>
      <Collapse open={open && trace.steps.length > 0} mountOnOpen>
        <ol
          aria-label={translateText("Assistant steps", locale)}
          className="ml-2 flex flex-col gap-1 border-l border-border pl-3 pt-0.5 text-xs text-muted-foreground"
        >
          {trace.steps.map((step) => (
            <li key={step.seq} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
              <span aria-hidden className={cn("mt-1 size-1.5 shrink-0 rounded-full", DOT[step.outcome])} />
              <span className="num text-[11px] opacity-70">{step.seq}.</span>
              <span className="text-foreground">{translateText(step.label, locale)}</span>
              {step.resource && <span className="font-mono text-[11px] text-muted-foreground">{step.resource}</span>}
              {step.finding && <span className="num text-muted-foreground">· {translateText(step.finding, locale)}</span>}
            </li>
          ))}
        </ol>
      </Collapse>
    </div>
  );
}
