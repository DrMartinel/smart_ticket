"use client";

// How far something is through its stages, what to do now, and the buttons for it.

import { Check } from "lucide-react";
import { useId, type ReactNode } from "react";
import { cn } from "@/lib/utils";

export interface Stage<K extends string> {
  key: K;
  name: string;
  /** Shown on hover and focus. */
  about: string;
}

export default function StageBar<K extends string>({
  stages,
  stage,
  label,
  notes = {},
  title,
  detail,
  tour,
  className,
  children,
}: {
  stages: readonly Stage<K>[];
  stage: K | "done";
  label: string;
  /** Short status note under a finished stage, such as ticket counts. */
  notes?: Partial<Record<K, string>>;
  /** What to do now; left out where the page says it. */
  title?: string;
  detail?: string;
  /** Prefix of the guided tour's targets. */
  tour?: string;
  className?: string;
  children?: ReactNode;
}) {
  const id = useId();
  const at = stage === "done" ? stages.length : stages.findIndex((s) => s.key === stage);
  return (
    <section aria-label={label} className={cn("flex flex-col gap-3 border-y border-border py-3", className)}>
      <ol data-tour={tour && `${tour}-track`} aria-label="Progress" className={cn("grid grid-cols-2 gap-x-4 gap-y-3", stages.length === 5 ? "sm:grid-cols-5" : "sm:grid-cols-4")}>
        {stages.map((s, i) => {
          const done = i < at;
          const now = i === at;
          return (
            <li
              key={s.key}
              aria-current={now ? "step" : undefined}
              aria-describedby={`${id}-${s.key}`}
              tabIndex={0}
              className="group relative flex min-w-0 cursor-help flex-col gap-1.5 rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span
                id={`${id}-${s.key}`}
                role="tooltip"
                className={`pointer-events-none invisible absolute top-full ${i % 2 ? "right-0" : i === stages.length - 1 ? "left-0 sm:right-0 sm:left-auto" : "left-0"} z-20 mt-2 w-64 max-w-[80vw] rounded-md border border-border bg-popover px-3 py-2 text-xs leading-5 text-popover-foreground opacity-0 shadow-md transition-opacity duration-150 group-hover:visible group-hover:opacity-100 group-focus-visible:visible group-focus-visible:opacity-100`}
              >
                {s.about}
              </span>
              <span aria-hidden className={`h-1 rounded-full ${done ? "bg-primary" : now ? "bg-primary/45" : "bg-border"}`} />
              <span className="flex items-center gap-1.5 text-sm">
                <span
                  aria-hidden
                  className={`grid size-5 shrink-0 place-items-center rounded-full border text-[11px] font-semibold ${
                    done
                      ? "border-primary bg-primary text-primary-foreground"
                      : now
                        ? "border-primary text-primary"
                        : "border-border-strong border-dashed text-muted-foreground"
                  }`}
                >
                  {done ? <Check className="size-3" /> : i + 1}
                </span>
                <span className={now ? "font-semibold" : done ? "text-foreground" : "text-muted-foreground"}>{s.name}</span>
                <span className="sr-only">({done ? "done" : now ? "you are here" : "later"})</span>
                {now && <span className="rounded bg-primary/15 px-1.5 text-[11px] font-medium text-primary">Now</span>}
              </span>
              {done && notes[s.key] && <span className="truncate text-xs text-muted-foreground">{notes[s.key]}</span>}
            </li>
          );
        })}
      </ol>
      {title && <div data-tour={tour && `${tour}-next`} className="flex flex-wrap items-center justify-between gap-3">
        <p className="min-w-0 text-sm">
          <span className="font-semibold">{title}</span>
          {detail && <span className="text-muted-foreground"> · {detail}</span>}
        </p>
        {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
      </div>}
    </section>
  );
}
