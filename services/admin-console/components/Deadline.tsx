// The time a ticket has left, as plain text; red once it is late.

import { businessDuration } from "@/components/SlaBadge";
import type { SlaBadgeOut } from "@/lib/types/generated";

export default function Deadline({ badge }: { badge: SlaBadgeOut | null | undefined }) {
  if (!badge || badge.level === "paused" || badge.level === "met") return null;
  const late = badge.level === "breached";
  return (
    <span className={`num whitespace-nowrap ${late ? "font-semibold text-danger" : ""}`} title={badge.due_at ? new Date(badge.due_at).toLocaleString() : undefined}>
      {businessDuration(badge.remaining_minutes)} {late ? "late" : "left"}
    </span>
  );
}
