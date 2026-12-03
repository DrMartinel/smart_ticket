"use client";

// What an SLA badge says in words, and the priority chip.

import { ticketPriorityTone } from "@/lib/badges";
import type { SlaBadgeOut } from "@/lib/types/generated";
import { Badge } from "@/components/ui/badge";

/** "35m", "3h 20m", "28h": business minutes in short units. */
function businessDuration(minutes: number): string {
  const m = Math.abs(Math.round(minutes));
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  const rest = m % 60;
  return h >= 24 || rest === 0 ? `${h}h` : `${h}h ${rest}m`;
}

export function slaLabel(badge: SlaBadgeOut): string {
  switch (badge.level) {
    case "breached":
      return `Late by ${businessDuration(-badge.remaining_minutes)}`;
    case "at_risk":
      return `${businessDuration(badge.remaining_minutes)} left, due soon`;
    case "paused":
      return "Clock paused";
    case "met":
      return "Done in time";
    default:
      return `${businessDuration(badge.remaining_minutes)} left`;
  }
}

const PRIORITY_WORD: Record<string, string> = { P1: "Urgent", P2: "High", P3: "Normal", P4: "Low" };

export function PriorityChip({ priority }: { priority: string | null | undefined }) {
  if (!priority) return <span className="text-muted-foreground">—</span>;
  return (
    <Badge variant={ticketPriorityTone(priority)} className="num">
      {priority}
      {PRIORITY_WORD[priority] && ` ${PRIORITY_WORD[priority]}`}
    </Badge>
  );
}
