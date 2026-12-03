// The three stages a ticket goes through, with the one it is in marked.

import { Check } from "lucide-react";
import type { Stage } from "@/lib/types/generated";

const STAGES: { key: Stage; label: string }[] = [
  { key: "review", label: "Review" },
  { key: "work", label: "Work on it" },
  { key: "resolve", label: "Resolve" },
];

export default function StageBar({ stage, notes, done }: { stage: Stage; notes: Record<Stage, string>; done: boolean }) {
  const now = STAGES.findIndex((s) => s.key === stage);
  return (
    <ol aria-label="Stage" className="mb-6 grid grid-cols-3 gap-2" data-tour="ticket-stages">
      {STAGES.map((s, i) => {
        const past = i < now || (done && i === now);
        return (
          <li
            key={s.key}
            aria-current={i === now ? "step" : undefined}
            className={`flex min-w-0 flex-col gap-0.5 rounded-md border px-3 py-2 ${
              i === now ? "border-primary bg-primary-soft" : past ? "border-border bg-card" : "border-border bg-transparent"
            }`}
          >
            <span
              className={`flex items-center gap-1.5 text-sm font-semibold ${
                i === now ? "text-primary" : past ? "text-foreground" : "text-muted-foreground"
              }`}
            >
              {past ? <Check className="size-4 shrink-0 text-ok" aria-label="Done" /> : <span className="num">{i + 1}.</span>}
              {s.label}
            </span>
            <span className="truncate text-xs text-muted-foreground" title={notes[s.key]}>
              {notes[s.key]}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
