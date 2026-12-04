// A ticket's workflow as a small graph: the main line left to right, side statuses under the step they branch from, and the next statuses as buttons.

import { Fragment } from "react";
import { type StatusBrief, type TicketLifecycle, type TicketMove, type TicketTransfer, moveName } from "@/lib/lifecycle";

type Place = "now" | "next" | "past" | "later";

const STYLE: Record<Place, string> = {
  now: "border-primary bg-primary text-primary-foreground font-semibold",
  next: "border-primary bg-card text-foreground",
  past: "border-border bg-muted text-muted-foreground",
  later: "border-dashed border-border-strong bg-transparent text-muted-foreground",
};

const WORD: Record<Place, string> = { now: "now", next: "next", past: "been there", later: "later" };

const NODE = "inline-flex min-h-8 items-center gap-1.5 whitespace-nowrap rounded-md border px-2.5 text-[13px]";

function hint(move: TicketMove): string {
  const parts = [moveName(move)];
  for (const e of move.effects ?? []) if (e.kind !== "customer") parts.push(e.text);
  if (move.effects?.some((e) => e.kind === "customer")) parts.push("Messages the customer");
  return parts.join(" · ");
}

export default function WorkflowMap({
  lifecycle,
  moves,
  transfers,
  onMove,
  busy = false,
}: {
  lifecycle: TicketLifecycle;
  moves: TicketMove[];
  transfers: TicketTransfer[];
  /** Given, a next status is a button that starts that move. */
  onMove?: (move: TicketMove) => void;
  busy?: boolean;
}) {
  const here = lifecycle.workflow_status;
  const byStatus = new Map(moves.map((m) => [m.status.id, m]));
  const been = new Set(transfers.map((t) => t.after_status_name));
  const onMap = new Set(lifecycle.map.flatMap((step) => [step.status.id, ...step.side.map((s) => s.id)]));
  const offMap = moves.filter((m) => !onMap.has(m.status.id));
  const place = (s: StatusBrief): Place =>
    s.id === here?.id ? "now" : byStatus.has(s.id) ? "next" : been.has(s.name) ? "past" : "later";

  const node = (s: StatusBrief) => {
    const p = place(s);
    const move = p === "next" ? byStatus.get(s.id) : undefined;
    if (move && onMove) {
      return (
        <button
          type="button"
          disabled={busy}
          title={hint(move)}
          onClick={() => onMove(move)}
          className={`${NODE} ${STYLE.next} cursor-pointer transition-colors hover:bg-primary/15 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:cursor-not-allowed disabled:opacity-60`}
        >
          {s.name}
        </button>
      );
    }
    return (
      <span aria-current={p === "now" ? "step" : undefined} title={move ? hint(move) : undefined} className={`${NODE} ${STYLE[p]}`}>
        {s.name}
        <span className="sr-only"> ({WORD[p]})</span>
      </span>
    );
  };

  const notStarted = !here || here.is_pipeline;

  return (
    <nav aria-label={`${lifecycle.workflow_name ?? "Workflow"} statuses`} data-tour="ticket-status" className="flex flex-wrap items-start gap-y-2">
      {notStarted && (
        <span className="flex items-center">
          <span aria-current="step" className={`${NODE} ${STYLE.now}`}>
            Not started
          </span>
          <span aria-hidden className="h-px w-5 bg-border-strong" />
        </span>
      )}
      {lifecycle.map.map((step, i) => (
        <span key={step.status.id} className="flex flex-col items-stretch">
          <span className="flex items-center">
            {node(step.status)}
            {i < lifecycle.map.length - 1 && <span aria-hidden className="h-px min-w-5 flex-1 bg-border-strong" />}
          </span>
            {step.side.length > 0 && (
              <span className="mr-5 ml-3 flex flex-col items-start gap-1.5 border-l border-dashed border-border-strong pt-1.5 pl-2.5">
                {step.side.map((s) => (
                  <Fragment key={s.id}>{node(s)}</Fragment>
                ))}
              </span>
            )}
        </span>
      ))}
      {offMap.length > 0 && (
        <span className="ml-4 flex flex-wrap items-center gap-1.5 border-l border-border pl-4">
          {offMap.map((m) => (
            <Fragment key={m.status.id}>{node(m.status)}</Fragment>
          ))}
        </span>
      )}
    </nav>
  );
}
