// What happened to a ticket, newest first.

import { BRANCH_LABEL, reasonText } from "@/lib/explain";
import { dateTime, humanize, relativeTime } from "@/lib/format";
import type { TicketTransfer } from "@/lib/lifecycle";
import type { StaffTicketDetail } from "@/lib/types/generated";

export interface TicketEvent {
  at: string;
  title: string;
  detail?: string;
  failed?: boolean;
}

function by(t: TicketTransfer): string {
  if (t.state === "failed" && t.committed_at) return `Moved, but a step after it failed: ${t.failure_reason}`;
  if (t.state === "failed") return `Not moved: ${t.failure_reason}`;
  if (t.state === "cancelled") return `Cancelled: ${t.failure_reason}`;
  if (t.actor_username) return `by ${t.actor_username}`;
  if (t.trigger === "action") return "by a workflow action";
  if (t.trigger === "event") return "by a workflow rule";
  return "by the system";
}

export function ticketEvents(detail: StaffTicketDetail, transfers: TicketTransfer[]): TicketEvent[] {
  return [
    { at: detail.created_at, title: `Opened by ${detail.reporter_person.username}` },
    ...detail.routing.map((r) => ({
      at: r.decided_at,
      title: BRANCH_LABEL[r.branch] ?? humanize(r.branch),
      detail: reasonText(r.reason_code),
    })),
    ...transfers
      .filter((t) => t.before_status_name !== t.after_status_name)
      .map((t) => ({
        at: t.created_at,
        title: `${t.before_status_name ? `${t.before_status_name} → ` : ""}${t.after_status_name ?? "?"}`,
        detail: by(t),
        failed: t.state === "failed",
      })),
  ].sort((a, b) => b.at.localeCompare(a.at));
}

export function EventLine({ event }: { event: TicketEvent }) {
  return (
    <p className="text-sm">
      <span className="font-medium">{event.title}</span>
      <span className="num ml-2 text-xs text-muted-foreground" title={dateTime(event.at)}>
        {relativeTime(event.at)}
      </span>
      {event.detail && <span className={`block ${event.failed ? "text-danger" : "text-muted-foreground"}`}>{event.detail}</span>}
    </p>
  );
}

export default function Timeline({ events }: { events: TicketEvent[] }) {
  return (
    <ol className="relative ml-1.5 border-l border-border">
      {events.map((e, i) => (
        <li key={`${e.at}-${i}`} className="relative pb-4 pl-5 last:pb-0">
          <span className="absolute top-1.5 -left-[5px] size-2.5 rounded-full border-2 border-card bg-border-strong" aria-hidden />
          <EventLine event={e} />
        </li>
      ))}
    </ol>
  );
}
