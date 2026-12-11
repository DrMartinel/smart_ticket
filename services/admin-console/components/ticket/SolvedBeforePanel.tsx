"use client";

// The resolved tickets nearest this one, how each was resolved and whether it held (F20).

import Link from "next/link";
import { useState } from "react";
import { History, ThumbsUp } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { dateTime } from "@/lib/format";
import type { SolvedBefore } from "@/lib/useSolvedBefore";
import type { SolvedBeforeState, SolvedTicketOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const COLLAPSED = 3;

const UNAVAILABLE: Partial<Record<SolvedBeforeState, { title: string; body: string }>> = {
  no_embedding: {
    title: "Similar tickets aren't available for this one",
    body: "This ticket has no stored embedding, so it can't be compared. That doesn't mean nothing similar was solved.",
  },
  search_failed: {
    title: "The search for similar tickets failed",
    body: "That doesn't mean nothing similar was solved. Try again in a moment.",
  },
  off: {
    title: "Similar tickets are turned off",
    body: "A manager has turned the Solved before panel off in Admin → Rollout.",
  },
};

export default function SolvedBeforePanel({ solved }: { solved: SolvedBefore }) {
  const { result, failed, busy, refusal, load, toggleHelped } = solved;
  const [all, setAll] = useState(false);
  if (failed) return <ErrorState compact title="Similar tickets didn't load" onRetry={() => void load()} />;
  if (result === null) return <LoadingState rows={3} label="Looking for similar resolved tickets" />;

  const unavailable = UNAVAILABLE[result.state];
  if (unavailable) {
    return (
      <EmptyState compact icon={History} title={unavailable.title} action={result.state === "search_failed" && <Button variant="outline" size="sm" onClick={() => void load()}>Try again</Button>}>
        {unavailable.body}
      </EmptyState>
    );
  }
  if (result.items.length === 0) {
    return (
      <EmptyState compact icon={History} title="Nothing similar solved recently">
        No resolved ticket you can read is close enough to this one.
      </EmptyState>
    );
  }

  const shown = all ? result.items : result.items.slice(0, COLLAPSED);
  return (
    <section aria-label="Solved before" className="flex flex-col gap-3">
      <p className="text-sm text-muted-foreground">
        Resolved tickets that read like this one, closest first. Check that the fix fits before you reuse it.
      </p>
      <ol className="flex flex-col gap-3">
        {shown.map((item) => (
          <SolvedRow
            key={item.public_id}
            item={item}
            busy={busy === item.public_id}
            onHelped={() => void toggleHelped(item.public_id, item.helped_by_me)}
          />
        ))}
      </ol>
      {result.items.length > COLLAPSED && (
        <Button variant="ghost" size="sm" className="self-start" onClick={() => setAll((a) => !a)}>
          {all ? "Show fewer" : `Show all ${result.items.length}`}
        </Button>
      )}
      {refusal && <p className="text-xs text-danger">{refusal}</p>}
    </section>
  );
}

function SolvedRow({ item, busy, onHelped }: { item: SolvedTicketOut; busy: boolean; onHelped: () => void }) {
  const { resolution: r, outcome: o } = item;
  const fields = Object.entries(r.fields);
  const nothing =
    !r.reply && !r.note && fields.length === 0 && r.runbooks.length === 0 && r.cloud_changes.length === 0 && !r.incident;
  return (
    <li className="flex flex-col gap-2 rounded-lg border border-border px-3.5 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <Link
          href={`/tickets/${item.public_id}`}
          target="_blank"
          className="min-w-0 font-medium underline-offset-4 hover:underline"
        >
          <span className="num text-muted-foreground">{item.public_id}</span> {item.subject_masked}
        </Link>
        <span className="num text-xs text-muted-foreground">Resolved {dateTime(item.resolved_at)}</span>
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Badge variant={item.band === "very_close" ? "brand" : "neutral"}>
          {item.band === "very_close" ? "Very close" : "Related"}
        </Badge>
        {item.category && <Badge variant="outline">{item.category}</Badge>}
        {item.team && <Badge variant="outline">{item.team}</Badge>}
        {o.reopened && <Badge variant="warn">Reopened</Badge>}
        {o.rating !== null && <Badge variant={o.rated_low ? "danger" : "ok"}>Rated {o.rating}/5</Badge>}
      </div>
      <dl className="flex flex-col gap-1.5 text-sm">
        {r.reply && <Line label="Reply">{r.reply}</Line>}
        {r.note && <Line label="Internal note">{r.note}</Line>}
        {fields.map(([name, value]) => (
          <Line key={name} label={name}>
            {value}
          </Line>
        ))}
        {r.runbooks.length > 0 && <Line label="Runbooks run">{r.runbooks.join(", ")}</Line>}
        {r.cloud_changes.length > 0 && <Line label="Cloud changes">{r.cloud_changes.join(", ")}</Line>}
        {r.incident && <Line label="Closed with incident">{r.incident}</Line>}
        {nothing && <p className="text-muted-foreground">No resolution was written down.</p>}
      </dl>
      <Button
        variant={item.helped_by_me ? "secondary" : "outline"}
        size="sm"
        className="self-start"
        aria-pressed={item.helped_by_me}
        disabled={busy}
        onClick={onHelped}
      >
        <ThumbsUp aria-hidden className={cn(item.helped_by_me && "fill-current")} />
        {item.helped_by_me ? "Helped" : "This helped"}
      </Button>
    </li>
  );
}

function Line({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-0.5">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="whitespace-pre-wrap break-words">{children}</dd>
    </div>
  );
}
