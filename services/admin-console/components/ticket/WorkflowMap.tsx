// A ticket's workflow from top to bottom: the main line, and the statuses that branch off it.

import { type StatusBrief, type TicketLifecycle, type TicketMove, type TicketTransfer, moveName } from "@/lib/lifecycle";

type Place = "now" | "next" | "past" | "later";

const STYLE: Record<Place, string> = {
  now: "border-primary bg-primary text-primary-foreground font-semibold",
  next: "border-primary bg-card text-foreground",
  past: "border-border bg-muted text-foreground",
  later: "border-dashed border-border-strong bg-transparent text-muted-foreground",
};

const LEGEND: [Place, string][] = [
  ["past", "Been there"],
  ["now", "Now"],
  ["next", "Next"],
  ["later", "Later"],
];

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
  const next = new Set(moves.map((m) => m.status.id));
  const been = new Set(transfers.map((t) => t.after_status_name));
  const place = (s: StatusBrief): Place =>
    s.id === here?.id ? "now" : next.has(s.id) ? "next" : been.has(s.name) ? "past" : "later";
  const node = (s: StatusBrief) => {
    const p = place(s);
    const move = onMove && p === "next" ? moves.find((m) => m.status.id === s.id) : undefined;
    if (move) {
      return (
        <button
          type="button"
          disabled={busy}
          title={moveName(move)}
          onClick={() => onMove?.(move)}
          className={`inline-block cursor-pointer rounded-md border px-2.5 py-1 text-[13px] transition-colors hover:bg-primary/15 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:cursor-not-allowed disabled:opacity-60 ${STYLE.next}`}
        >
          {s.name}
          <span className="sr-only"> (Next: {moveName(move)})</span>
        </button>
      );
    }
    return (
      <span aria-current={p === "now" ? "step" : undefined} className={`inline-block rounded-md border px-2.5 py-1 text-[13px] ${STYLE[p]}`}>
        {s.name}
        <span className="sr-only"> ({LEGEND.find(([key]) => key === p)?.[1]})</span>
      </span>
    );
  };

  return (
    <div className="flex flex-col gap-3">
      <ol className="flex flex-col">
        {(!here || here.is_pipeline) && (
          <li className="border-l-2 border-border pb-3 pl-3">
            <span aria-current="step" className={`inline-block rounded-md border px-2.5 py-1 text-[13px] ${STYLE.now}`}>
              Not started
            </span>
          </li>
        )}
        {lifecycle.map.map((step) => (
          <li key={step.status.id} className="border-l-2 border-border pb-3 pl-3 last:pb-0">
            {node(step.status)}
            {step.side.length > 0 && (
              <ul className="mt-2 ml-4 flex flex-col items-start gap-1.5 border-l border-dashed border-border-strong pl-3">
                {step.side.map((s) => (
                  <li key={s.id}>{node(s)}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ol>
      <p className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground" aria-hidden>
        {LEGEND.map(([key, label]) => (
          <span key={key} className="inline-flex items-center gap-1.5">
            <span className={`size-3 rounded-sm border ${STYLE[key]}`} />
            {label}
          </span>
        ))}
      </p>
    </div>
  );
}
