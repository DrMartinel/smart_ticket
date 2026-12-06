"use client";

// My tickets (F3 · My tickets 10-517): form and chat tickets, open first, then the last 30 days.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type CSSProperties } from "react";
import { ChevronRight, Inbox, MessageSquare } from "lucide-react";
import { day } from "@/components/Rating";
import { StatusChip } from "@/components/StatusChip";
import { requesterApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import type { RequesterTicketRow } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";

export default function MyTicketsPage() {
  const { user, loading } = useAuth();
  const { t } = useI18n();
  const router = useRouter();
  const toast = useToast();
  const [open, setOpen] = useState<RequesterTicketRow[] | null>(null);
  const [recent, setRecent] = useState<RequesterTicketRow[] | null>(null);
  const [more, setMore] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = useCallback(() => {
    setError(false);
    requesterApi
      .list()
      .then((list) => {
        setOpen(list.open);
        setRecent(list.recent);
        setMore(list.more_before);
      })
      .catch(() => setError(true));
  }, []);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  const loadMore = async () => {
    if (!more) return;
    setLoadingMore(true);
    const page = await requesterApi.list(more).catch(() => null);
    setLoadingMore(false);
    if (!page) {
      toast.error(t("tickets.loadOlderError"));
      return;
    }
    setRecent((rows) => [...(rows ?? []), ...page.recent]);
    setMore(page.more_before);
  };

  if (!user) return null;
  const nothing = open?.length === 0 && recent?.length === 0;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <main id="main" className="flex-1">
        <Page width="form" className="motion-page flex flex-col gap-6 px-4 py-6 sm:px-6">
          <PageHeader
            eyebrow={t("tickets.eyebrow")}
            vi="Đơn của tôi"
            title={t("tickets.title")}
            description={t("tickets.desc")}
          />
          {error && <ErrorState title={t("tickets.loadError")} onRetry={load} />}
          {!error && open === null && <LoadingState rows={4} label={t("tickets.loading")} />}
          {nothing ? (
            <EmptyState
              icon={Inbox}
              title={t("tickets.emptyTitle")}
              action={
                <Button asChild>
                  <Link href="/">
                    <MessageSquare aria-hidden /> {t("tickets.askBtn")}
                  </Link>
                </Button>
              }
            >
              {t("tickets.emptyDesc")}
            </EmptyState>
          ) : (
            open !== null && (
              <>
                <Section title={t("tickets.openSection")} rows={open} empty={t("tickets.openEmpty")} />
                <Section title={t("tickets.recentSection")} rows={recent ?? []} empty={t("tickets.recentEmpty")} />
                {more && (
                  <Button variant="outline" onClick={() => void loadMore()} disabled={loadingMore} className="self-center">
                    {loadingMore ? t("tickets.loadingMore") : t("tickets.showOlder")}
                  </Button>
                )}
              </>
            )
          )}
        </Page>
      </main>
    </div>
  );
}

function Section({ title, rows, empty }: { title: string; rows: RequesterTicketRow[]; empty: string }) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="eyebrow flex items-center gap-2">
        {title}
        <span className="num normal-case">{rows.length}</span>
      </h2>
      {rows.length === 0 ? (
        <p className="rounded-md border border-dashed border-border-strong px-4 py-3 text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="divide-y divide-border overflow-hidden rounded-md border border-border bg-card">
          {rows.map((row, idx) => (
            <li key={row.public_id} className="motion-stagger" style={{ "--stagger-i": idx } as CSSProperties}>
              <TicketRow row={row} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function TicketRow({ row }: { row: RequesterTicketRow }) {
  const { t, locale } = useI18n();
  const facts = [row.team ?? (row.source === "chat" ? t("tickets.sourceChat") : t("tickets.sourceForm"))];
  if (row.sla_paused) facts.push(t("tickets.waitingForYou"));
  else if (row.resolution_due_at) facts.push(t("tickets.due", { day: day(row.resolution_due_at, locale) }));
  if (row.can_reopen_until && Date.parse(row.can_reopen_until) > Date.now()) facts.push(t("tickets.reopenUntil", { day: day(row.can_reopen_until, locale) }));
  if (row.rating) facts.push(t("tickets.rated", { score: row.rating }));
  const done = row.resolved_at !== null;
  return (
    <Link href={`/tickets/${row.public_id}`} className="group flex items-center gap-3 px-4 py-3 transition-colors hover:bg-muted/60">
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-2">
          <span className="num text-2xs text-muted-foreground">{row.public_id}</span>
          <StatusChip label={row.status_label} waiting={row.sla_paused} done={done} />
          {row.unread_comments > 0 && (
            <span className="rounded-full bg-danger-soft px-2 py-0.5 text-2xs font-medium text-danger">
              {row.unread_comments === 1 ? t("tickets.newReply", { count: row.unread_comments }) : t("tickets.newReplies", { count: row.unread_comments })}
            </span>
          )}
          {done && !row.rating && row.can_reopen_until && Date.parse(row.can_reopen_until) > Date.now() && (
            <span className="text-2xs font-medium text-primary">{t("tickets.rateHelp")}</span>
          )}
        </span>
        <span className="mt-1 line-clamp-2 text-[15px] leading-6">{row.subject_masked}</span>
        <span className="mt-0.5 block text-xs text-muted-foreground">{facts.join(" · ")}</span>
      </span>
      <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform duration-150 group-hover:translate-x-1 group-hover:text-primary" aria-hidden />
    </Link>
  );
}
