// What a person does next with a ticket, and the words used for its status and owner.

import { WAITING_ON_REQUESTER } from "@/lib/lifecycle";
import type { StaffTicketRow } from "@/lib/types/generated";

type Ticket = Pick<StaffTicketRow, "stage" | "status" | "review" | "assignee" | "assigned_team">;

/** What happens next with a ticket, in a few words. */
export function nextStep(ticket: Ticket, me: string): string {
  if (ticket.stage === "resolve") return "Done";
  if (ticket.stage === "review") {
    if (!ticket.review) return "Sorting";
    if (!ticket.review.may_decide) return "Waiting";
    return ticket.assignee && ticket.assignee !== me
      ? "In review"
      : "Review";
  }
  if (ticket.status.key === WAITING_ON_REQUESTER) return "Waiting";
  if (!ticket.assignee) return "Take";
  if (ticket.assignee === me) return "Work on it";
  return "In progress";
}

/** Who has a ticket. */
export function ownerText(ticket: Pick<Ticket, "assignee">, me: string): string {
  if (!ticket.assignee) return "Nobody yet";
  return ticket.assignee === me ? "You" : ticket.assignee;
}

// Plainer words for the seeded status names.
const PLAIN_STATUS: Record<string, string> = {
  "Auto-routed": "Sent to a team",
  "Auto-replied": "Answered automatically",
  "Pending review": "Waiting for review",
  "Awaiting requester": "Waiting for their reply",
  "Waiting on requester": "Waiting for their reply",
  Blocked: "Blocked for safety",
};

/** A status's name on screen. */
export function statusText(name: string): string {
  return PLAIN_STATUS[name] ?? name;
}

/** A team's name from its slug. */
export function teamText(slug: string, teams: { slug: string; name: string }[]): string {
  const known = teams.find((t) => t.slug === slug)?.name;
  return known ?? slug.charAt(0).toUpperCase() + slug.slice(1).replaceAll(/[-_]/g, " ");
}
