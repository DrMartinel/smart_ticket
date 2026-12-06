"use client";

// A ticket's deadline as plain text: how long is left or how late, with the date; red once late.

import { slaLabel } from "@/components/SlaBadge";
import { dateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { SlaBadgeOut } from "@/lib/types/generated";

const shortDate = (iso: string, locale: "en" | "vi") =>
  new Date(iso).toLocaleString(locale === "vi" ? "vi-VN" : "en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export default function Deadline({ badge }: { badge: SlaBadgeOut | null | undefined }) {
  const { t, locale } = useI18n();
  if (!badge || badge.level === "paused" || badge.level === "met") return null;
  return (
    <span className="num whitespace-nowrap" title={badge.due_at ? `${t("deadline.due")} ${dateTime(badge.due_at)}` : undefined}>
      <span className={badge.level === "breached" ? "font-semibold text-danger" : ""}>{slaLabel(badge, t)}</span>
      {badge.due_at && <span className="text-muted-foreground"> · {t("deadline.due")} {shortDate(badge.due_at, locale)}</span>}
    </span>
  );
}
