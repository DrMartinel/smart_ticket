"use client";

// What an SLA badge says in words, and the priority chip.

import { ticketPriorityTone } from "@/lib/badges";
import { useI18n, type MessageKey } from "@/lib/i18n";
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

export function slaLabel(badge: SlaBadgeOut, t?: (key: MessageKey, vars?: Record<string, string | number>) => string): string {
  if (t) {
    switch (badge.level) {
      case "breached":
        return t("sla.lateBy", { dur: businessDuration(-badge.remaining_minutes) });
      case "at_risk":
        return t("sla.leftSoon", { dur: businessDuration(badge.remaining_minutes) });
      case "paused":
        return t("sla.paused");
      case "met":
        return t("sla.met");
      default:
        return t("sla.left", { dur: businessDuration(badge.remaining_minutes) });
    }
  }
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

const PRIORITY_KEYS: Record<string, MessageKey> = {
  P1: "priority.P1",
  P2: "priority.P2",
  P3: "priority.P3",
  P4: "priority.P4",
};

export function PriorityChip({ priority }: { priority: string | null | undefined }) {
  const { t } = useI18n();
  if (!priority) return <span className="text-muted-foreground">—</span>;
  const key = PRIORITY_KEYS[priority];
  return (
    <Badge variant={ticketPriorityTone(priority)} className="num">
      {priority}
      {key && ` ${t(key)}`}
    </Badge>
  );
}
