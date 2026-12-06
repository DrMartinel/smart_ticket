"use client";

import { useI18n, type MessageKey } from "@/lib/i18n";
import { statusText } from "@/lib/next-step";

// A ticket's lifecycle status: a coloured dot and its name.

const STATUS_KEYS: Record<string, MessageKey> = {
  "Auto-routed": "status.Auto-routed",
  "Auto-replied": "status.Auto-replied",
  "Pending review": "status.Pending review",
  "Awaiting requester": "status.Awaiting requester",
  "Waiting on requester": "status.Waiting on requester",
  Blocked: "status.Blocked",
};

export default function StatusChip({ name, color }: { name: string; color?: string }) {
  const { t } = useI18n();
  const label = STATUS_KEYS[name] ? t(STATUS_KEYS[name]) : statusText(name);
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-[13px]">
      <span
        aria-hidden
        className="h-2 w-2 shrink-0 rounded-full"
        style={{ background: color || "var(--border-strong)" }}
      />
      {label}
    </span>
  );
}
