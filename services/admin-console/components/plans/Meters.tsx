// How far each count is from what it needs.

import type { Progress } from "@/lib/plans";
import { cn } from "@/lib/utils";

export function Meters({ items }: { items: Progress[] }) {
  if (items.length === 0) return null;
  return (
    <dl className="grid gap-4 sm:grid-cols-2">
      {items.map((m) => {
        const full = m.done >= m.needed;
        return (
          <div key={m.label} className="flex flex-col gap-1.5">
            <div className="flex items-baseline justify-between gap-3">
              <dt className="text-sm text-muted-foreground">{m.label}</dt>
              <dd className={cn("num text-sm font-semibold whitespace-nowrap", full && "text-ok")}>{`${m.done} / ${m.needed}`}</dd>
            </div>
            <span aria-hidden className="h-1.5 overflow-hidden rounded-full bg-border">
              <span
                className={cn("block h-full rounded-full", full ? "bg-ok" : "bg-primary")}
                style={{ width: `${m.needed ? Math.min(100, (100 * m.done) / m.needed) : 100}%` }}
              />
            </span>
          </div>
        );
      })}
    </dl>
  );
}
