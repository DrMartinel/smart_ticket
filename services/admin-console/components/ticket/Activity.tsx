"use client";

// What was said and done on a ticket, and the box to reply or leave a staff note (F3). Text is masked
// before saving; a comment whose masking failed is held until a reviewer decides (UC-F3-03 3y).

import { useCallback, useEffect, useState } from "react";
import { Bot, Globe, Lock, User as UserIcon } from "lucide-react";
import { ApiError, api } from "@/lib/api";
import { useDraft } from "@/lib/drafts";
import { dateTime, relativeTime } from "@/lib/format";
import type { CommentIn, CommentOut } from "@/lib/types/generated";
import ReplyDraftControls from "@/components/ticket/ReplyDraftControls";
import { EventLine, type TicketEvent } from "@/components/ticket/Timeline";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Disclosure } from "@/components/ui/motion";
import { ErrorState } from "@/components/ui/states";
import { Textarea } from "@/components/ui/textarea";

type Filter = "all" | "replies" | "notes" | "history";

const FILTERS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "replies", label: "Replies" },
  { key: "notes", label: "Staff notes" },
  { key: "history", label: "History" },
];

const REFUSAL: Record<string, string> = {
  version_conflict: "Someone changed this ticket just now. Check the newest version and send again.",
  ticket_in_triage: "The system is still sorting this ticket. Try again in a moment.",
  ticket_in_review: "This ticket is in review. Replies open after the review.",
};

interface HeldItem {
  id: string;
  comment: { body_masked: string } | null;
}

type Entry = { at: string; kind: Filter; comment?: CommentOut; event?: TicketEvent };

const isSystemLog = (c: CommentOut) => c.author_kind === "system" && c.visibility === "internal" && !c.hidden_for_review;

/** Whether an old system note reports a server started or rebooted by itself (until ADR-0086). */
const isAutomaticFix = (c: CommentOut) => isSystemLog(c) && c.body_masked.startsWith("Automatic fix:");

const entryKey = (e: Entry) => e.comment?.id ?? `${e.at}-${e.event?.title}`;

/** The entries in order, each run of history lines together when `folded`; a failure and the comment
 * `pointedAt` stay on their own. */
function groups(entries: Entry[], folded: boolean, pointedAt: string | null): Entry[][] {
  const quiet = (e: Entry) =>
    folded &&
    e.kind === "history" &&
    !e.event?.failed &&
    !(e.comment && (e.comment.id === pointedAt || isAutomaticFix(e.comment)));
  const out: Entry[][] = [];
  for (const e of entries) {
    const last = out.at(-1);
    if (last && quiet(e) && quiet(last[0])) last.push(e);
    else out.push([e]);
  }
  return out;
}

export default function Activity({
  publicId,
  version,
  events,
  canWrite,
  pointedAt = null,
  hideWhenEmpty = false,
  title = true,
  onChanged,
}: {
  publicId: string;
  version: number;
  // The ticket's history, shown among the messages.
  events: TicketEvent[];
  canWrite: boolean;
  /** The comment a link points at, shown on its own whatever the filter. */
  pointedAt?: string | null;
  // Messages only, and nothing at all when there are none.
  hideWhenEmpty?: boolean;
  /** Shows the section heading. */
  title?: boolean;
  onChanged: () => void;
}) {
  const [comments, setComments] = useState<CommentOut[]>([]);
  const [filter, setFilter] = useState<Filter>("all");
  const [staffOnly, setStaffOnly] = useDraft(`${publicId}:reply:staff`, false);
  const [body, setBody] = useDraft(`${publicId}:reply:body`, "");
  // The reply draft the box was last filled from (F22), sent with the reply.
  const [drafted, setDrafted] = useDraft<{ id: string; text: string } | null>(`${publicId}:reply:drafted`, null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setComments(await api.get<CommentOut[]>(`/api/tickets/${encodeURIComponent(publicId)}/comments`));
      setLoadFailed(false);
    } catch {
      setLoadFailed(true);
    }
  }, [publicId]);

  // A move can add a reply, so the messages are read again with each version of the ticket.
  useEffect(() => {
    void load();
  }, [load, version]);

  const send = async () => {
    setBusy(true);
    setError(null);
    const payload: CommentIn = {
      body,
      visibility: staffOnly ? "internal" : "public",
      move_to_waiting: false,
      expected_version: version,
      reply_draft_id: staffOnly ? null : (drafted?.id ?? null),
    };
    try {
      await api.post<CommentOut>(`/api/tickets/${encodeURIComponent(publicId)}/comments`, payload);
      setBody("");
      setDrafted(null);
      setStaffOnly(false);
      await load();
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? (err.code && REFUSAL[err.code]) || err.message : "Couldn't save it. Try again.");
      if (err instanceof ApiError && err.code === "version_conflict") onChanged();
    } finally {
      setBusy(false);
    }
  };

  const entries: Entry[] = [
    ...comments.map((c): Entry => ({
      at: c.created_at,
      kind: isSystemLog(c) ? "history" : c.visibility === "internal" ? "notes" : "replies",
      comment: c,
    })),
    ...events.map((event): Entry => ({ at: event.at, kind: "history", event })),
  ].sort((a, b) => a.at.localeCompare(b.at));
  const shown = entries.filter((e) =>
    hideWhenEmpty ? e.kind !== "history" : filter === "all" || e.kind === filter || (pointedAt !== null && e.comment?.id === pointedAt),
  );

  const line = (e: Entry) =>
    e.comment ? (
      <Comment comment={e.comment} isSystem={isSystemLog(e.comment)} onDecided={() => void load().then(onChanged)} />
    ) : (
      e.event && (
        <div className="border-l-2 border-border px-3 py-0.5">
          <EventLine event={e.event} />
        </div>
      )
    );

  if (hideWhenEmpty && shown.length === 0 && !loadFailed) return null;

  return (
    <section className="flex flex-col gap-3" data-tour="ticket-comments">
      {title && <h2 className="text-base font-semibold">{hideWhenEmpty ? "Messages so far" : "Activity"}</h2>}
      {!hideWhenEmpty && (
        <div className="flex flex-wrap gap-1.5" data-tour="ticket-history">
          {FILTERS.map((f) => (
            <Button
              key={f.key}
              type="button"
              size="sm"
              variant={filter === f.key ? "secondary" : "ghost"}
              aria-pressed={filter === f.key}
              onClick={() => setFilter(f.key)}
            >
              {f.label}
            </Button>
          ))}
        </div>
      )}

      {loadFailed && <ErrorState compact title="Couldn't load the messages" onRetry={() => void load()} />}
      {shown.length === 0 && !loadFailed ? (
        <p className="text-sm text-muted-foreground">Nothing here yet.</p>
      ) : (
        <ol className="flex flex-col gap-2.5">
          {groups(shown, filter === "all", pointedAt).map((group) => (
            <li
              key={entryKey(group[0])}
              id={group.length === 1 && group[0].comment ? `comment-${group[0].comment.id}` : undefined}
              className="scroll-mt-24"
            >
              {group.length > 1 ? (
                <Disclosure
                  showChevron
                  className="rounded-md border border-border/50 px-3 py-1.5"
                  summaryClassName="inline-flex w-full items-center gap-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
                  bodyClassName="pt-2"
                  summary={`${group.length} automatic updates`}
                >
                  <ol className="flex flex-col gap-2">
                    {group.map((e) => (
                      <li key={entryKey(e)}>{line(e)}</li>
                    ))}
                  </ol>
                </Disclosure>
              ) : (
                line(group[0])
              )}
            </li>
          ))}
        </ol>
      )}

      {canWrite && (
        <div className={`flex flex-col gap-2 rounded-md border p-3 ${staffOnly ? "border-dashed border-warn/60 bg-warn-soft/25" : "border-border bg-card"}`}>
          <label htmlFor="reply" className="text-sm font-medium">
            {staffOnly ? "Note for staff" : "Reply to the requester"}
          </label>
          <Textarea id="reply" rows={3} value={body} maxLength={10_000} onChange={(e) => setBody(e.target.value)} />
          {!staffOnly && (
            <ReplyDraftControls
              publicId={publicId}
              target="reply"
              text={body}
              offered={drafted?.text ?? ""}
              disabled={busy}
              onDraft={(text, id) => {
                setBody(text);
                setDrafted({ id, text });
              }}
            />
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant={staffOnly ? "outline" : "default"} disabled={busy || !body.trim()} onClick={() => void send()}>
              {busy ? "Saving…" : staffOnly ? "Save note" : "Send reply"}
            </Button>
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={staffOnly} onCheckedChange={(on) => setStaffOnly(on === true)} />
              Staff only
            </label>
            <span className="text-xs text-muted-foreground">Personal data is hidden before it is saved.</span>
          </div>
          {error && <ErrorState compact title={error} />}
        </div>
      )}
    </section>
  );
}

function Comment({
  comment,
  isSystem,
  onDecided,
}: {
  comment: CommentOut;
  isSystem: boolean;
  onDecided: () => void;
}) {
  const [held, setHeld] = useState<HeldItem | null>(null);
  const [busy, setBusy] = useState(false);
  const who = comment.author_kind === "system" ? "System" : comment.author ?? "—";

  const decide = async (choice: "show" | "discard") => {
    if (!comment.review_item) return;
    setBusy(true);
    try {
      await api.post(`/api/review/items/${comment.review_item}/comment-decision`, { choice });
      onDecided();
    } finally {
      setBusy(false);
    }
  };

  // Compact muted row for automated system workflow logs so they don't drown out human messages.
  if (isSystem && !comment.discarded) {
    return (
      <div
        className={
          isAutomaticFix(comment)
            ? "flex items-start gap-2 rounded-md border border-l-4 border-border border-l-primary bg-card px-3 py-2 text-sm text-foreground"
            : "flex items-start gap-2 rounded-md border border-border/50 bg-muted/25 px-3 py-2 text-xs text-muted-foreground"
        }
      >
        <Bot className="mt-0.5 size-3.5 shrink-0 opacity-75" aria-hidden />
        <p className="min-w-0 flex-1 whitespace-pre-wrap break-words leading-5">{comment.body_masked}</p>
        <span className="num shrink-0 text-[11px] opacity-80" title={dateTime(comment.created_at)}>
          {relativeTime(comment.created_at)}
        </span>
      </div>
    );
  }

  const isInternal = comment.visibility === "internal";
  const isRequester = comment.author_kind === "requester";

  const cardStyle = isInternal
    ? "border border-dashed border-warn/60 border-l-4 border-l-warn bg-warn-soft/35"
    : isRequester
      ? "border border-border border-l-4 border-l-primary bg-primary-soft/25"
      : "border border-border border-l-4 border-l-muted-foreground/40 bg-card";

  return (
    <article className={`rounded-md px-3.5 py-3 ${cardStyle}`}>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-semibold text-foreground">
            {isInternal ? (
              <Lock className="size-3.5 text-warn" aria-hidden />
            ) : isRequester ? (
              <UserIcon className="size-3.5 text-primary" aria-hidden />
            ) : (
              <Globe className="size-3.5 text-muted-foreground" aria-hidden />
            )}
            {who}
          </span>
          {isInternal ? (
            <Badge variant="warn" className="px-1.5 py-0 text-[10px]">
              Staff only
            </Badge>
          ) : isRequester ? (
            <Badge variant="info" className="px-1.5 py-0 text-[10px]">
              Requester
            </Badge>
          ) : (
            <Badge variant="neutral" className="px-1.5 py-0 text-[10px]">
              Reply
            </Badge>
          )}
        </div>
        <span className="num text-[11px] text-muted-foreground" title={dateTime(comment.created_at)}>
          {dateTime(comment.created_at)}
        </span>
      </div>

      {comment.discarded ? (
        <p className="mt-2 text-sm italic text-muted-foreground">Removed after a check for personal data.</p>
      ) : comment.hidden_for_review ? (
        <div className="mt-2 flex flex-col gap-2 text-sm">
          <p className="italic text-muted-foreground">
            On hold: personal data could not be hidden, so a reviewer checks it before anyone reads it.
          </p>
          {comment.review_item && !held && (
            <Button
              variant="outline"
              size="sm"
              className="self-start"
              onClick={() => void api.get<HeldItem>(`/api/review/items/${comment.review_item}`).then(setHeld)}
            >
              Review it
            </Button>
          )}
          {held && (
            <>
              <p className="whitespace-pre-wrap rounded-md border border-border bg-card px-3 py-2">
                {held.comment?.body_masked}
              </p>
              <div className="flex gap-2">
                <Button size="sm" disabled={busy} onClick={() => void decide("show")}>
                  Show to staff
                </Button>
                <Button size="sm" variant="outline" disabled={busy} onClick={() => void decide("discard")}>
                  Discard
                </Button>
              </div>
            </>
          )}
        </div>
      ) : (
        <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-6">{comment.body_masked}</p>
      )}
    </article>
  );
}
