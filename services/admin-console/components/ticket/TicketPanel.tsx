"use client";

// A ticket in a panel over the list.

import TicketView from "@/components/ticket/TicketView";
import { SidePanel } from "@/components/ui/side-panel";

export default function TicketPanel({
  id,
  moveTo,
  changes,
  onMoveShown,
  onClose,
  onChanged,
  onOpen,
}: {
  id: string | null;
  // The status to open the ticket's move form for.
  moveTo: string | null;
  // Changes when the ticket should be read again.
  changes: number;
  onMoveShown: () => void;
  onClose: () => void;
  onChanged: () => void;
  onOpen: (id: string) => void;
}) {
  return (
    <SidePanel
      id={id}
      title={(ticket) => `Ticket ${ticket}`}
      href={(ticket) => `/tickets/${ticket}`}
      row={(ticket) => `[data-ticket="${ticket}"]`}
      onClose={onClose}
    >
      {(ticket) => (
        <TicketView key={ticket} id={ticket} moveTo={moveTo} changes={changes} onMoveShown={onMoveShown} onChanged={onChanged} onOpen={onOpen} />
      )}
    </SidePanel>
  );
}
