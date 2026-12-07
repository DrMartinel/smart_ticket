// Where a category sits between synthetic Day-0 QA and live auto-routing, modeled on NextStepBar.

import { Check } from "lucide-react";
import type { ReactNode } from "react";

export type CategoryStage = "synthetic" | "shadow" | "validate" | "live" | "done";

const STAGES: { key: Exclude<CategoryStage, "done">; name: string; about: string }[] = [
  {
    key: "synthetic",
    name: "Synthetic QA",
    about:
      "Generate QA-reviewed synthetic tickets (clear and borderline) and refine 'What it covers' before real traffic exists.",
  },
  {
    key: "shadow",
    name: "Shadow mode",
    about:
      "Apply the refined description with automatic routing off so real tickets accumulate safely under human review.",
  },
  {
    key: "validate",
    name: "Real-traffic eval",
    about:
      "Run Hybrid Eval & Improve on high-trust resolved/closed and reviewed DB tickets (>= 5 real tickets) to confirm F1 >= 0.85 with zero regressions.",
  },
  {
    key: "live",
    name: "Live & monitored",
    about:
      "Enable automatic routing; the review-drift loop watches human overrides and auto-fixes regressions safely.",
  },
];

export default function CategoryStageBar({
  stage,
  notes = {},
  title,
  detail,
  children,
}: {
  stage: CategoryStage;
  /** Short status note under a finished stage, such as ticket counts. */
  notes?: Partial<Record<Exclude<CategoryStage, "done">, string>>;
  title: string;
  detail?: string;
  children?: ReactNode;
}) {
  const at = stage === "done" ? STAGES.length : STAGES.findIndex((s) => s.key === stage);
  return (
    <section aria-label="Category readiness" className="flex flex-col gap-3 border-y border-border py-3">
      <ol aria-label="Category onboarding progress" className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
        {STAGES.map((s, i) => {
          const done = i < at;
          const now = i === at;
          return (
            <li
              key={s.key}
              aria-current={now ? "step" : undefined}
              aria-describedby={`cat-stage-about-${s.key}`}
              tabIndex={0}
              className="group relative flex min-w-0 cursor-help flex-col gap-1.5 rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span
                id={`cat-stage-about-${s.key}`}
                role="tooltip"
                className={`pointer-events-none invisible absolute top-full ${i % 2 ? "right-0" : "left-0"} z-20 mt-2 w-64 max-w-[80vw] rounded-md border border-border bg-popover px-3 py-2 text-xs leading-5 text-popover-foreground opacity-0 shadow-md transition-opacity duration-150 group-hover:visible group-hover:opacity-100 group-focus-visible:visible group-focus-visible:opacity-100`}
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="min-w-0 text-sm">
          <span className="font-semibold">{title}</span>
          {detail && <span className="text-muted-foreground"> · {detail}</span>}
        </p>
        {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
      </div>
    </section>
  );
}
