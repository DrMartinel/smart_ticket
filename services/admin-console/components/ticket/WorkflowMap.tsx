// A ticket's workflow as a small graph, top to bottom: the main line, side statuses under the step they branch from, and the next statuses as buttons.

import { Fragment, type ReactNode } from "react";
import { type StatusBrief, type TicketLifecycle, type TicketMove, type TicketTransfer, moveName } from "@/lib/lifecycle";

type Place = "now" | "next" | "past" | "later";

const STYLE: Record<Place, string> = {
  now: "border-primary bg-primary text-primary-foreground font-semibold",
  next: "border-primary bg-card text-foreground",
  past: "border-border bg-muted text-muted-foreground",
  later: "border-dashed border-border-strong bg-transparent text-muted-foreground",
};

const WORD: Record<Place, string> = { now: "now", next: "next", past: "been there", later: "later" };

const NODE = "inline-flex min-h-8 max-w-full items-center rounded-md border px-2.5 text-left text-[13px]";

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
  actions,
}: {
  lifecycle: TicketLifecycle;
  moves: TicketMove[];
  transfers: TicketTransfer[];
  /** Given, a next status is a button that starts that move. */
  onMove?: (move: TicketMove) => void;
  busy?: boolean;
  /** Buttons under the graph. */
  actions?: ReactNode;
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
  const step = "border-l-2 border-border pb-2.5 pl-3 last:pb-0";

  return (
    <section aria-label="Status" data-tour="ticket-status" className="flex flex-col gap-2.5">
      <div>
        <h2 className="text-sm font-semibold">Status</h2>
        {lifecycle.workflow_name && <p className="text-xs text-muted-foreground">{lifecycle.workflow_name} workflow</p>}
      </div>
      <ol aria-label={`${lifecycle.workflow_name ?? "Workflow"} statuses`} className="flex flex-col">
        {notStarted && (
          <li className={step}>
            <span aria-current="step" className={`${NODE} ${STYLE.now}`}>
              Not started
            </span>
          </li>
        )}
        {lifecycle.map.map((s) => (
          <li key={s.status.id} className={step}>
            {node(s.status)}
            {s.side.length > 0 && (
              <ul className="mt-1.5 ml-3 flex flex-col items-start gap-1.5 border-l border-dashed border-border-strong pl-2.5">
                {s.side.map((x) => (
                  <li key={x.id}>{node(x)}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ol>
      {offMap.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {offMap.map((m) => (
            <Fragment key={m.status.id}>{node(m.status)}</Fragment>
          ))}
        </div>
      )}
      {onMove && moves.length > 0 && <p className="text-xs text-muted-foreground">Click an outlined step to move the ticket.</p>}
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </section>
  );
}
