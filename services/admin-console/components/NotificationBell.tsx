"use client";

// The bell and its panel (F4 · Notification bell 11-480, Notification panel 11-531).

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { BellIcon } from "lucide-react";
import { notificationEventTone } from "@/lib/badges";
import { useI18n } from "@/lib/i18n";
import { badgeCount, notificationsApi, useUnreadCount, type Notice } from "@/lib/notifications";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

function noticeTime(iso: string): string {
  const at = new Date(iso);
  const zone = "Asia/Ho_Chi_Minh";
  const day = (d: Date) => d.toLocaleDateString("en-GB", { timeZone: zone });
  const time = at.toLocaleTimeString("en-GB", { timeZone: zone, hour: "2-digit", minute: "2-digit" });
  if (day(at) === day(new Date())) return time;
  return `${at.toLocaleDateString("en-GB", { timeZone: zone, weekday: "short" })} ${time}`;
}

export default function NotificationBell({
  onOpenChange,
  compact = false,
}: {
  onOpenChange?: (open: boolean) => void;
  compact?: boolean;
} = {}) {
  const router = useRouter();
  const { t } = useI18n();
  const { unread, refresh } = useUnreadCount(true);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Notice[] | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const count = badgeCount(unread);

  const handleOpenChange = (next: boolean) => {
    setOpen(next);
    onOpenChange?.(next);
  };

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setError(false);
    notificationsApi
      .recent()
      .then((inbox) => alive && setItems(inbox.items))
      .catch(() => alive && setError(true));
    return () => {
      alive = false;
    };
  }, [open, attempt]);

  const openNotice = async (notice: Notice) => {
    if (!notice.read_at) await notificationsApi.read(notice.id).catch(() => undefined);
    refresh();
    handleOpenChange(false);
    if (notice.link) router.push(notice.link);
  };

  const readAll = async () => {
    await notificationsApi.readAll().catch(() => undefined);
    setItems((list) => list?.map((n) => ({ ...n, read_at: n.read_at ?? new Date().toISOString() })) ?? null);
    refresh();
  };

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          aria-label={count ? t("notif.unreadAria", { count: unread }) : t("notif.label")}
          className="relative h-9 gap-1 px-2 text-muted-foreground hover:text-foreground"
        >
          <BellIcon className="size-[18px]" aria-hidden />
          {count && !compact && (
            <span className="min-w-5 rounded-full bg-danger-soft px-1.5 text-center font-mono text-xs font-medium tabular-nums text-danger">
              {count}
            </span>
          )}
          {count && compact && (
            <span className="absolute top-1.5 right-1.5 size-2 rounded-full bg-danger" aria-hidden />
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        side="bottom"
        align="start"
        collisionPadding={12}
        aria-label={t("notif.label")}
        className="flex max-h-[min(560px,calc(100dvh-24px))] w-[min(440px,calc(100vw-24px))] flex-col overflow-hidden p-0"
      >
        <header className="flex items-center justify-between border-b border-border px-4 py-3">
          <h2 className="text-sm font-semibold">{t("notif.label")}</h2>
          <Button variant="link" size="inline" className="text-xs disabled:opacity-50" disabled={!unread} onClick={() => void readAll()}>
            {t("notif.markAllRead")}
          </Button>
        </header>
        <ul className="flex-1 overflow-y-auto">
          {error && (
            <li className="p-3">
              <ErrorState compact title={t("notif.loadError")} onRetry={() => setAttempt((n) => n + 1)} />
            </li>
          )}
          {!error && !items && (
            <li className="px-4 py-3">
              <LoadingState rows={3} label={t("notif.loading")} />
            </li>
          )}
          {items?.length === 0 && (
            <li>
              <EmptyState compact icon={BellIcon} title={t("notif.emptyTitle")}>
                {t("notif.emptyDesc")}
              </EmptyState>
            </li>
          )}
          {items?.map((notice) => (
            <li key={notice.id} className="border-b border-border last:border-b-0">
              <button
                onClick={() => void openNotice(notice)}
                className={`flex w-full flex-col gap-1 px-4 py-3 text-left hover:bg-muted ${notice.read_at ? "" : "bg-primary-soft/50"}`}
              >
                <span className="flex items-center gap-2">
                  <Badge variant={notificationEventTone(notice.event)}>{notice.event}</Badge>
                  <span className="text-xs text-muted-foreground">{noticeTime(notice.created_at)}</span>
                  {!notice.read_at && <span className="sr-only">{t("notif.unreadSr")}</span>}
                </span>
                <span className="text-sm">{notice.subject}</span>
              </button>
            </li>
          ))}
        </ul>
        <footer className="border-t border-border px-4 py-2.5">
          <Link href="/me/notifications" onClick={() => setOpen(false)} className="text-xs text-primary hover:underline">
            {t("notif.settings")}
          </Link>
        </footer>
      </PopoverContent>
    </Popover>
  );
}
