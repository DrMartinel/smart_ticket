"use client";

import { ErrorState } from "@/components/ui/states";

// A ticket's comments and the box to add one (F3 · Comment box 10-665): a public reply the
// requester sees, or an internal note; masked before saving. A comment whose masking failed is
// held until a reviewer shows or discards it (UC-F3-03 3y).

import { useCallback, useEffect, useState } from "react";
import { Bot, Globe, Lock, User as UserIcon } from "lucide-react";
import { ApiError, api } from "@/lib/api";
import { dateTime, relativeTime } from "@/lib/format";
import type { CommentIn, CommentOut } from "@/lib/types/generated";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Card } from "@/components/ui/card";

type Visibility = "public" | "internal";
type Filter = "all" | "public" | "internal";

interface HeldItem {
  id: string;
  comment: { body_masked: string } | null;
}

export default function CommentsPanel({
  publicId,
  version,
  canWrite,
  canWait,
  onChanged,
}: {
  publicId: string;
  version: number;
  canWrite: boolean;
  canWait: boolean;
  onChanged: () => void;
}) {
  const [comments, setComments] = useState<CommentOut[]>([]);
  const [filter, setFilter] = useState<Filter>("all");
  const [showSystem, setShowSystem] = useState(true);
  const [visibility, setVisibility] = useState<Visibility>("public");
  const [body, setBody] = useState("");
  const [wait, setWait] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setComments(await api.get<CommentOut[]>(`/api/tickets/${encodeURIComponent(publicId)}/comments`));
    } catch {
      setError("Couldn't load the comments.");
    }
  }, [publicId]);

  useEffect(() => {
    void load();
  }, [load]);

  const send = async () => {
    setBusy(true);
    setError(null);
    const payload: CommentIn = {
      body,
      visibility,
      move_to_waiting: visibility === "public" && wait,
      expected_version: version,
    };
    try {
      await api.post<CommentOut>(`/api/tickets/${encodeURIComponent(publicId)}/comments`, payload);
      setBody("");
      setWait(false);
      await load();
      onChanged();
    } catch (err) {
      if (err instanceof ApiError && err.code === "version_conflict")
        setError("The ticket changed meanwhile. Reload and try again.");
      else if (err instanceof ApiError && err.code === "ticket_in_triage") setError("The ticket is still with triage.");
      else setError(err instanceof ApiError ? err.message : "Couldn't save the comment.");
    } finally {
      setBusy(false);
    }
  };

  const isSystemLog = (c: CommentOut) => c.author_kind === "system" && c.visibility === "internal" && !c.hidden_for_review;
  const publicCount = comments.filter((c) => c.visibility === "public").length;
  const staffInternalCount = comments.filter((c) => c.visibility === "internal" && !isSystemLog(c)).length;
  const systemCount = comments.filter(isSystemLog).length;

  const visible = comments.filter((c) => {
    if (!showSystem && isSystemLog(c)) return false;
    if (filter === "public") return c.visibility === "public";
    if (filter === "internal") return c.visibility === "internal";
    return true;
  });

  return (
    <div className="flex flex-col gap-4">
      {comments.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                { id: "all", label: `All (${comments.length})` },
                { id: "public", label: `Public (${publicCount})` },
                { id: "internal", label: `Internal (${staffInternalCount + systemCount})` },
              ] as const
            ).map((f) => (
              <Button
                key={f.id}
                type="button"
                size="xs"
                variant={filter === f.id ? "default" : "outline"}
                onClick={() => setFilter(f.id)}
              >
                {f.label}
              </Button>
            ))}
          </div>
          {systemCount > 0 && (
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-muted-foreground">
              <Checkbox checked={showSystem} onCheckedChange={(checked) => setShowSystem(checked === true)} />
              Show system notes ({systemCount})
            </label>
          )}
        </div>
      )}

      {comments.length === 0 ? (
        <p className="text-sm text-muted-foreground">No messages yet.</p>
      ) : visible.length === 0 ? (
        <p className="text-sm text-muted-foreground">No messages match this filter.</p>
      ) : (
        <ol className="flex flex-col gap-2.5">
          {visible.map((c) => (
            <li key={c.id}>
              <Comment comment={c} isSystem={isSystemLog(c)} onDecided={() => void load().then(onChanged)} />
            </li>
          ))}
        </ol>
      )}

      {canWrite && (
        <Card
          className={`p-4 transition-colors ${
            visibility === "internal"
              ? "border-dashed border-warn/60 bg-warn-soft/25"
              : "border-border bg-card"
          }`}
        >
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <Tabs value={visibility} onValueChange={(next) => setVisibility(next as typeof visibility)}>
              <TabsList>
                <TabsTrigger value="public" className="gap-1.5">
                  <Globe className="size-3.5" aria-hidden />
                  Public reply
                </TabsTrigger>
                <TabsTrigger value="internal" className="gap-1.5">
                  <Lock className="size-3.5" aria-hidden />
                  Internal note
                </TabsTrigger>
              </TabsList>
            </Tabs>
            {visibility === "internal" ? (
              <Badge variant="warn">Staff only — hidden from requester</Badge>
            ) : (
              <Badge variant="info">Visible to requester</Badge>
            )}
          </div>
          <Textarea
            className="min-h-[84px] w-full bg-background/60"
            value={body}
            maxLength={10_000}
            onChange={(e) => setBody(e.target.value)}
            placeholder={
              visibility === "public"
                ? "Write a public reply to the requester…"
                : "Write an internal note (only staff will see this)…"
            }
          />
          {visibility === "public" && canWait && (
            <label className="mt-2.5 flex items-center gap-2 text-sm">
              <Checkbox checked={wait} onCheckedChange={(checked) => setWait(checked === true)} />
              Also move to Waiting on requester (pauses SLA)
            </label>
          )}
          {visibility === "public" && body.trim() && (
            <p className="mt-2 rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">
              Requester sees: &ldquo;{body.trim()}&rdquo;. Masked before saving; placeholders show as [EMAIL_1].
            </p>
          )}
          <div className="mt-3 flex items-center justify-between gap-3">
            <span className="text-xs text-muted-foreground">
              {visibility === "public"
                ? "First public reply meets the response clock (BR-F1-06)."
                : "Saved as an internal staff note — never emailed or shown to the requester."}
            </span>
            <Button
              variant={visibility === "internal" ? "outline" : "default"}
              disabled={busy || !body.trim()}
              onClick={() => void send()}
            >
              {visibility === "public" ? "Send public reply" : "Add internal note"}
            </Button>
          </div>
          {error && <ErrorState compact className="mt-2" title={error} />}
        </Card>
      )}
    </div>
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
      <div className="flex items-start gap-2 rounded-md border border-border/50 bg-muted/25 px-3 py-2 text-xs text-muted-foreground">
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
              Internal note · Staff only
            </Badge>
          ) : isRequester ? (
            <Badge variant="info" className="px-1.5 py-0 text-[10px]">
              Requester
            </Badge>
          ) : (
            <Badge variant="neutral" className="px-1.5 py-0 text-[10px]">
              Public reply
            </Badge>
          )}
        </div>
        <span className="num text-[11px] text-muted-foreground" title={dateTime(comment.created_at)}>
          {dateTime(comment.created_at)}
        </span>
      </div>

      {comment.discarded ? (
        <p className="mt-2 text-sm italic text-muted-foreground">Discarded after a masking check.</p>
      ) : comment.hidden_for_review ? (
        <div className="mt-2 flex flex-col gap-2 text-sm">
          <p className="italic text-muted-foreground">
            Held: masking failed, so a reviewer checks it before anyone reads it.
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
