"use client";

// One ticket (F3 · Ticket thread 10-580, Rating 10-623): where it stands, the public thread, a
// reply box while it is open, and the rating and reopen once it is resolved.

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { SearchX } from "lucide-react";
import IncidentBanner from "@/components/IncidentBanner";
import Rating, { day } from "@/components/Rating";
import ReopenBox from "@/components/ReopenBox";
import { StatusChip } from "@/components/StatusChip";
import { ApiError, notificationsApi, requesterApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { RequesterTicketOut, ThreadCommentOut } from "@/lib/types/generated";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Page, PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";

// Until the first poll says otherwise (NOTIFICATION_POLL_SEC, FR-F3-014).
const FIRST_POLL_SEC = 15;

export default function TicketPage() {
  const { id } = useParams<{ id: string }>();
  const { user, loading } = useAuth();
  const router = useRouter();
  const [ticket, setTicket] = useState<RequesterTicketOut | null>(null);
  const [missing, setMissing] = useState(false);
  const [failed, setFailed] = useState(false);
  const toast = useToast();
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const pollSec = useRef(FIRST_POLL_SEC);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = useCallback(async () => {
    try {
      setTicket(await requesterApi.ticket(id));
      setFailed(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setMissing(true);
      else setFailed(true);
    }
  }, [id]);

  // Loads the thread now, then polls it while it is on screen (FR-F3-014).
  useEffect(() => {
    if (!user) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let alive = true;
    const schedule = () => {
      timer = setTimeout(async () => {
        if (!document.hidden) await load();
        if (alive) schedule();
      }, pollSec.current * 1000);
    };
    const onVisible = () => {
      if (!document.hidden) void load();
    };
    notificationsApi
      .unread()
      .then((inbox) => (pollSec.current = inbox.poll_sec))
      .catch(() => undefined);
    void load().then(() => alive && schedule());
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      alive = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [user, load]);

  if (!user) return null;

  const send = async () => {
    setSending(true);
    setNotice(null);
    try {
      const comment = await requesterApi.reply(id, text);
      setText("");
      if (comment.credential_masked)
        setNotice("Your reply was saved with personal details hidden. Please don't send passwords here.");
      else if (comment.state === "checking") toast.info("Received. It's being checked before the team sees it.");
      else toast.success("Reply sent.");
      await load();
    } catch (err) {
      setNotice(
        err instanceof ApiError && err.code === "ticket_closed"
          ? "This ticket is resolved. Reopen it below to keep going."
          : "Couldn't send your reply. Your text is still in the box; try again.",
      );
    } finally {
      setSending(false);
    }
  };

  const meta = ticket
    ? [
        ticket.team ? `${ticket.team} team` : null,
        `Opened ${day(ticket.created_at)}`,
        ticket.sla_paused
          ? ticket.incident?.status === "confirmed"
            ? "Clock paused while the incident is fixed"
            : "Clock paused while we wait for you"
          : null,
        ticket.resolution_due_at ? `Due ${day(ticket.resolution_due_at)}` : null,
        ticket.reopened_from ? `Related to ${ticket.reopened_from}` : null,
      ].filter(Boolean)
    : [];

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <main id="main" className="flex-1">
        <Page width="form" className="motion-page flex flex-col gap-5 px-4 py-6 sm:px-6">
          {missing && (
            <EmptyState
              icon={SearchX}
              title="No such ticket"
              action={
                <Button asChild variant="outline">
                  <Link href="/tickets">Back to My tickets</Link>
                </Button>
              }
            >
              It may belong to someone else, or the link has a typo.
            </EmptyState>
          )}
          {failed && !ticket && <ErrorState title="Couldn't load this ticket" onRetry={() => void load()} />}
          {!ticket && !missing && !failed && (
            <div role="status" className="flex flex-col gap-3">
              <span className="sr-only">Loading the ticket…</span>
              <Skeleton className="h-3 w-24" />
              <Skeleton className="h-7 w-3/4" />
              <Skeleton className="h-3 w-1/2" />
              <Skeleton className="mt-4 h-20" />
              <Skeleton className="h-20" />
            </div>
          )}
          {ticket && (
            <>
              <PageHeader
                back={{ href: "/tickets", label: "My tickets" }}
                eyebrow={ticket.public_id}
                title={ticket.subject_masked}
                meta={
                  <>
                    <StatusChip label={ticket.status_label} waiting={ticket.sla_paused} done={ticket.resolved_at !== null} />
                    {meta.map((m) => (
                      <span key={m}>{m}</span>
                    ))}
                  </>
                }
              />

              {ticket.incident && <IncidentBanner incident={ticket.incident} publicId={ticket.public_id} />}

              {ticket.body_masked.trim() && (
                <Panel title="Request" aria-label="Request">
                  <p className="whitespace-pre-wrap break-words text-[15px] leading-6">{ticket.body_masked}</p>
                </Panel>
              )}

              <section aria-label="Conversation" className="flex flex-col gap-2">
                <h2 className="eyebrow">Conversation</h2>
                {ticket.thread.length === 0 ? (
                  <p className="rounded-md border border-dashed border-border-strong px-4 py-3 text-sm text-muted-foreground">
                    No replies yet. The team will write here.
                  </p>
                ) : (
                  <ol className="flex flex-col gap-3">
                    {ticket.thread.map((c) => (
                      <li key={c.id}>
                        <Comment comment={c} />
                      </li>
                    ))}
                  </ol>
                )}
              </section>

              {notice && (
                <p role="status" className="rounded-md border border-warn/25 bg-warn-soft px-3 py-2 text-sm text-warn">
                  {notice}
                </p>
              )}

              {ticket.can_reply && (
                <Card asChild className="focus-within:border-ring">
                  <form
                    className="flex flex-col gap-2 px-4 py-3"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void send();
                    }}
                  >
                    <Textarea
                      value={text}
                      onChange={(e) => setText(e.target.value)}
                      maxLength={10_000}
                      placeholder="Write a reply…"
                      aria-label="Reply"
                      className="min-h-[72px] resize-none rounded-none border-0 bg-transparent p-0 text-[15px] leading-6 shadow-none focus-visible:ring-0 md:text-[15px]"
                    />
                    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-2">
                      <span className="text-xs text-muted-foreground">
                        {ticket.sla_paused ? "Replying moves the ticket back to the team." : "Personal details are hidden before saving."}
                      </span>
                      <Button type="submit" disabled={sending || !text.trim()}>
                        {sending ? "Sending…" : "Send reply"}
                      </Button>
                    </div>
                  </form>
                </Card>
              )}

              {ticket.resolved_at && (
                <>
                  {ticket.can_rate && (
                    <Panel title="How was the help?">
                      <Rating publicId={ticket.public_id} current={ticket.rating_detail} until={ticket.can_reopen_until} compact />
                    </Panel>
                  )}
                  <Panel title="Still not fixed?">
                    <ReopenBox publicId={ticket.public_id} until={ticket.can_reopen_until} onDone={() => void load()} />
                  </Panel>
                </>
              )}
            </>
          )}
        </Page>
      </main>
    </div>
  );
}

function Comment({ comment }: { comment: ThreadCommentOut }) {
  const who = comment.mine ? "You" : comment.author_kind === "system" ? "IT Help" : comment.author;
  const body =
    comment.state === "checking"
      ? "Received. It's being checked before the team sees it."
      : comment.state === "discarded"
        ? "This reply couldn't be delivered. Please send it again."
        : comment.body_masked;
  return (
    <article
      className={`rounded-md px-4 py-3 ${comment.mine ? "motion-msg-user ml-6 bg-muted" : "motion-msg-reply mr-6 border border-border border-l-2 border-l-primary bg-card"}`}
    >
      <p className="flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground">
        <span className="font-medium text-foreground">{who}</span>
        {new Date(comment.created_at).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
      </p>
      <p className={`mt-1 whitespace-pre-wrap break-words text-[15px] ${comment.state === "shown" ? "" : "italic text-muted-foreground"}`}>
        {body}
      </p>
    </article>
  );
}
