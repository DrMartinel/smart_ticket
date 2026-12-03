"use client";

// What to do with a ticket being worked on: the usual next move, and a menu of every allowed one.

import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { type TicketLifecycle, type TicketMove, WAITING_ON_REQUESTER, fieldsOf, moveName } from "@/lib/lifecycle";
import { statusText } from "@/lib/next-step";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

function what(move: TicketMove, lifecycle: TicketLifecycle, canReply: boolean): string {
  if (move.status.kind === "completed") return "opens the last stage";
  const fields = fieldsOf(move, lifecycle.fields, "unmet").length;
  const asks = canReply && move.status.key === WAITING_ON_REQUESTER;
  if (!fields) return asks ? "asks for your question" : "moves right away";
  return `${fields} ${fields > 1 ? "fields" : "field"} to fill${asks ? ", and your question" : ""}`;
}

export default function WorkBar({
  lifecycle,
  moves,
  busy,
  canReply,
  hideUsual = false,
  onMove,
}: {
  lifecycle: TicketLifecycle;
  moves: TicketMove[];
  busy: boolean;
  canReply: boolean;
  hideUsual?: boolean;
  onMove: (move: TicketMove) => void;
}) {
  const [open, setOpen] = useState(false);
  const usual = moves.find((m) => m.is_usual);
  const here = lifecycle.workflow_status;

  if (lifecycle.waiting_transform)
    return (
      <Alert variant="warn" className="text-sm" data-tour="ticket-status">
        <AlertDescription>A move is running. This ticket can move again when it finishes.</AlertDescription>
      </Alert>
    );

  return (
    <div className="flex flex-wrap items-center gap-2" data-tour="ticket-status">
      {usual && !hideUsual && (
        <Button disabled={busy} title={`Moves to ${usual.status.name}`} onClick={() => onMove(usual)}>
          {moveName(usual)}
        </Button>
      )}
      {moves.length > 0 ? (
        <Popover open={open} onOpenChange={setOpen}>
          <PopoverTrigger asChild>
            <Button variant="outline" disabled={busy}>
              {!here || here.is_pipeline ? "Not started" : statusText(here.name)}
              <ChevronDown aria-hidden />
            </Button>
          </PopoverTrigger>
          <PopoverContent align="end" className="w-72 p-1">
            <ul>
              {moves.map((m) => (
                <li key={`${m.status.id}:${m.transition_id ?? ""}`}>
                  <button
                    type="button"
                    className="flex w-full flex-col rounded-sm px-3 py-2 text-left hover:bg-muted focus-visible:bg-muted focus-visible:outline-none"
                    onClick={() => {
                      setOpen(false);
                      onMove(m);
                    }}
                  >
                    <span className="text-sm font-medium">{statusText(m.status.name)}</span>
                    <span className="text-xs text-muted-foreground">
                      {m.transition_name ? `${m.transition_name} · ` : ""}
                      {what(m, lifecycle, canReply)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </PopoverContent>
        </Popover>
      ) : (
        <p className="text-sm text-muted-foreground">This ticket has no moves you can make right now.</p>
      )}
    </div>
  );
}
