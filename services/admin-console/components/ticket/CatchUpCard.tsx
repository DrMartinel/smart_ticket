"use client";

// The catch-up brief above a ticket's conversation, written only when someone presses Brief me (F21).

import { NotebookText, ThumbsDown, ThumbsUp } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/states";
import { dateTime } from "@/lib/format";
import type { CatchUpBrief } from "@/lib/useCatchUpBrief";
import type { BriefLineOut, BriefRefOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const FAILURE: Record<string, string> = {
  brief_engine_unavailable: "The AI service couldn't be reached, so no brief was written.",
  brief_model_failed: "The model didn't write a brief that could be read.",
  brief_unsupported: "The brief couldn't be grounded in the thread: no line pointed at a real message or event.",
};

const SECTIONS: { key: "happened" | "tried" | "waiting"; title: string }[] = [
  { key: "happened", title: "What happened" },
  { key: "tried", title: "What's been tried" },
  { key: "waiting", title: "What we're waiting on" },
];

export default function CatchUpCard({ brief, onShowComment }: { brief: CatchUpBrief; onShowComment: (id: string) => void }) {
  const { card, failed, writing, refusal, load, press, mark } = brief;
  if (failed) return <ErrorState compact title="The catch-up brief didn't load" onRetry={() => void load()} />;
  if (card === null || card.state === "off") return null;

  const current = card.brief;
  const pressLabel = writing ? "Writing the brief…" : current ? (card.stale ? "Update brief" : "Brief me again") : "Brief me";
  return (
    <section
      aria-label="Catch-up brief"
      className={cn(
        "flex flex-col gap-3 rounded-md border bg-card p-3",
        card.highlighted && !current ? "border-primary/60" : "border-border",
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <NotebookText aria-hidden className="size-4 text-muted-foreground" />
        <h3 className="text-sm font-medium">Catch-up</h3>
        {current && (
          <span className="text-xs text-muted-foreground">
            as of {dateTime(current.created_at)}, asked by {current.requested_by}
          </span>
        )}
        {card.stale && <Badge variant="warn">New activity since</Badge>}
        {card.highlighted && <Badge variant="outline">Passed on or reopened</Badge>}
        <Button
          size="sm"
          variant={card.highlighted || card.stale || !current ? "default" : "outline"}
          className="ml-auto"
          disabled={writing || card.state === "too_few_items"}
          onClick={() => void press()}
        >
          {pressLabel}
        </Button>
      </div>

      {card.state === "too_few_items" && <p className="text-sm text-muted-foreground">Nothing to summarise yet.</p>}
      {card.state === "none" && !writing && (
        <p className="text-sm text-muted-foreground">
          An AI summary of this ticket&apos;s {card.items_available} messages and events. Every line links to what it comes from.
        </p>
      )}
      {card.state === "failed" && (
        <p className="text-sm text-danger">{FAILURE[card.failure_code] ?? "The brief failed."} Try again in a moment.</p>
      )}

      {current && (
        <>
          {SECTIONS.map(({ key, title }) => (
            <Section key={key} title={title} lines={current[key]} onShowComment={onShowComment} />
          ))}
          {(current.truncated || current.withheld_count > 0) && (
            <p className="text-xs text-muted-foreground">
              {current.truncated && "The middle of a long thread was skipped. "}
              {current.withheld_count > 0 &&
                `${current.withheld_count} ${current.withheld_count === 1 ? "item was" : "items were"} left out because ${current.withheld_count === 1 ? "it" : "they"} looked like instructions to the AI.`}
            </p>
          )}
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground">Was this right?</span>
            <Button size="sm" variant={card.my_feedback === true ? "secondary" : "ghost"} aria-pressed={card.my_feedback === true} onClick={() => void mark(true)}>
              <ThumbsUp aria-hidden className={cn(card.my_feedback === true && "fill-current")} />
              Accurate
            </Button>
            <Button size="sm" variant={card.my_feedback === false ? "secondary" : "ghost"} aria-pressed={card.my_feedback === false} onClick={() => void mark(false)}>
              <ThumbsDown aria-hidden className={cn(card.my_feedback === false && "fill-current")} />
              Wrong
            </Button>
          </div>
        </>
      )}
      {refusal && <p className="text-xs text-danger">{refusal}</p>}
    </section>
  );
}

function Section({ title, lines, onShowComment }: { title: string; lines: BriefLineOut[]; onShowComment: (id: string) => void }) {
  return (
    <div className="flex flex-col gap-1">
      <h4 className="text-xs font-medium text-muted-foreground">{title}</h4>
      {lines.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing in the thread.</p>
      ) : (
        <ul className="flex list-disc flex-col gap-1 pl-5 text-sm">
          {lines.map((line, i) => (
            <li key={i} className="break-words">
              {line.text}{" "}
              {line.refs.map((ref, j) => (
                <Ref key={`${ref.kind}:${ref.id}`} index={j + 1} at={ref} onShowComment={onShowComment} />
              ))}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Ref({ index, at, onShowComment }: { index: number; at: BriefRefOut; onShowComment: (id: string) => void }) {
  const label = at.kind === "comment" ? "message" : at.kind === "event" ? "event" : "the ticket";
  if (at.kind !== "comment") {
    return (
      <span className="ml-0.5 align-super text-[10px] text-muted-foreground" title={`From ${label}`}>
        [{at.kind === "ticket" ? "t" : index}]
      </span>
    );
  }
  return (
    <button
      type="button"
      className="ml-0.5 align-super text-[10px] text-primary underline-offset-2 hover:underline"
      title="Show the message this comes from"
      onClick={() => onShowComment(at.id)}
    >
      [{index}]
    </button>
  );
}
