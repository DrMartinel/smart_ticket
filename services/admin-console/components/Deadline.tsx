// A ticket's deadline as plain text: how long is left or how late, with the date; red once late.

import { slaLabel } from "@/components/SlaBadge";
import { dateTime } from "@/lib/format";
import type { SlaBadgeOut } from "@/lib/types/generated";

const shortDate = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export default function Deadline({ badge }: { badge: SlaBadgeOut | null | undefined }) {
  if (!badge || badge.level === "paused" || badge.level === "met") return null;
  return (
    <span className="num whitespace-nowrap" title={badge.due_at ? `Due ${dateTime(badge.due_at)}` : undefined}>
      <span className={badge.level === "breached" ? "font-semibold text-danger" : ""}>{slaLabel(badge)}</span>
      {badge.due_at && <span className="text-muted-foreground"> · due {shortDate(badge.due_at)}</span>}
    </span>
  );
}
