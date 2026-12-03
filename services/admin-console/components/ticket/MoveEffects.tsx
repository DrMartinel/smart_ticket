// What a move does besides changing the status.

import { Mail, MessageSquare, UserRound } from "lucide-react";
import type { TicketMove } from "@/lib/lifecycle";

const ICON = { owner: UserRound, customer: MessageSquare, email: Mail };

export default function MoveEffects({ move }: { move: TicketMove }) {
  const effects = move.effects ?? [];
  if (effects.length === 0) return null;
  return (
    <div className="rounded-md border border-warn/50 bg-warn-soft/30 px-3 py-2 text-sm">
      <p className="font-medium">This move also:</p>
      <ul className="mt-1.5 flex flex-col gap-2">
        {effects.map((e, i) => {
          const Icon = ICON[e.kind];
          return (
            <li key={i} className="flex gap-2">
              <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
              <span className="min-w-0 break-words whitespace-pre-wrap">
                {e.kind === "customer" && <span className="block text-muted-foreground">The customer will see:</span>}
                {e.text}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
