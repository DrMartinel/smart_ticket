"use client";

// A move made from a list or the board, without opening the ticket unless the move asks for something.

import { useToast } from "@/components/ui/toast";
import { moveRefusal } from "@/components/ticket/useMoveForm";
import { api } from "@/lib/api";
import type { CurrentUser } from "@/lib/auth";
import { type TicketMove, needsForm } from "@/lib/lifecycle";
import { statusText } from "@/lib/next-step";
import { P, can } from "@/lib/permissions";
import type { StaffTicketRow } from "@/lib/types/generated";

/** Opens a ticket, on the form of a move when one is named. */
export type OpenTicket = (id: string, moveTo?: string) => void;

export function useQuickMove(user: CurrentUser, onOpen: OpenTicket) {
  const toast = useToast();

  /** Makes the move, or opens the ticket on it: whether a move was sent, and went through. */
  return async (ticket: StaffTicketRow, move: TicketMove): Promise<"moved" | "refused" | "opened"> => {
    const id = ticket.public_id;
    if (ticket.stage === "work" && !ticket.assignee) {
      toast.info("Take this ticket first, then move it.");
      onOpen(id);
      return "opened";
    }
    if (needsForm(move, can(user, P.ticketsComment))) {
      onOpen(id, move.status.id);
      return "opened";
    }
    try {
      const res = await api.post<{ waiting_transform: boolean }>(`/api/lifecycle/tickets/${id}/move`, {
        status_id: move.status.id,
        expected_version: ticket.version,
      });
      const name = statusText(move.status.name);
      toast.success(res.waiting_transform ? `${id} moves to ${name} when its checks are done.` : `${id} moved to ${name}.`);
      return "moved";
    } catch (err) {
      toast.error(moveRefusal(err));
      return "refused";
    }
  };
}
