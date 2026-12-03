// What a person does next with a ticket, and the words used for its status and owner.

import { WAITING_ON_REQUESTER } from "@/lib/lifecycle";
import type { Tone } from "@/components/ui/badge";
import type { StaffTicketRow } from "@/lib/types/generated";

type Ticket = Pick<StaffTicketRow, "stage" | "status" | "review" | "assignee" | "assigned_team">;

export interface NextStep {
  label: string;
  tone: Tone;
}

/** What happens next with a ticket, in a few words. */
export function nextStep(ticket: Ticket, me: string, reviews: boolean): NextStep {
  if (ticket.stage === "resolve") return { label: "Finished", tone: "neutral" };
  if (ticket.stage === "review") {
    if (!ticket.review) return { label: "Being sorted", tone: "neutral" };
    if (!reviews) return { label: "Waiting for a reviewer", tone: "neutral" };
    return ticket.review.state === "claimed"
      ? { label: "Being reviewed", tone: "neutral" }
      : { label: "Review it", tone: "warn" };
  }
  if (ticket.status.key === WAITING_ON_REQUESTER) return { label: "Waiting for their reply", tone: "neutral" };
  if (!ticket.assignee) return { label: "Needs an owner", tone: "warn" };
  if (ticket.assignee === me) return { label: "Work on it", tone: "info" };
  return { label: "Someone is on it", tone: "neutral" };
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

/** The deadline that counts now; none while its clock is paused or stopped. */
function deadline(ticket: StaffTicketRow): number {
  if (ticket.sla && ["paused", "met"].includes(ticket.sla.level)) return Infinity;
  const due = ticket.sla?.due_at ?? ticket.sla_due_at;
  return due ? new Date(due).getTime() : Infinity;
}

/** Orders tickets: waiting for a reply last, then earliest deadline, priority, oldest. */
export function byUrgency(a: StaffTicketRow, b: StaffTicketRow): number {
  const waits = (t: StaffTicketRow) => Number(t.stage === "work" && t.status.key === WAITING_ON_REQUESTER);
  const [dueA, dueB] = [deadline(a), deadline(b)];
  return (
    waits(a) - waits(b) ||
    (dueA === dueB ? 0 : dueA - dueB) ||
    (a.priority ?? "P9").localeCompare(b.priority ?? "P9") ||
    new Date(a.created_at).getTime() - new Date(b.created_at).getTime()
  );
}
