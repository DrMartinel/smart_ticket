// Where a ticket is between review and resolution, the one thing to do next, and its buttons.

import { Check } from "lucide-react";
import type { ReactNode } from "react";

export type Step = "review" | "take" | "work" | "resolve" | "done";

const STEPS: { key: Exclude<Step, "done">; name: string; about: string }[] = [
  {
    key: "review",
    name: "AI suggests",
    about: "The AI reads the request and suggests two things: its category, which decides the team it goes to, and a runbook that could fix it, which you'll find under Runbooks to use or ignore. A person checks first only when security has to look at the request.",
  },
  {
    key: "take",
    name: "Claim",
    about: "The ticket is routed to someone in the right team on its own. If it's you, claim it to start working on it: the replies and the deadline are then yours. If it isn't right for you, press Reassign and send it to the right department, and to a person there if you know who.",
  },
  {
    key: "work",
    name: "Work on it",
    about: "Reply to the customer, investigate, run a fix, and move the ticket through its workflow in Status on the right.",
  },
  {
    key: "resolve",
    name: "Resolve",
    about: "Fill in the closing form and tell the customer what was done. They can still reopen it if the problem comes back.",
  },
];

export default function NextStepBar({
  step,
  notes = {},
  title,
  detail,
  children,
}: {
  step: Step;
  /** A word under a finished step, such as who took the ticket. */
  notes?: Partial<Record<Exclude<Step, "done">, string>>;
  title: string;
  detail?: string;
  children?: ReactNode;
}) {
  const at = step === "done" ? STEPS.length : STEPS.findIndex((s) => s.key === step);
  return (
    <section aria-label="Next step" data-tour="ticket-stages" className="flex flex-col gap-3 border-y border-border py-3">
      <ol aria-label="Ticket progress" className="grid grid-cols-2 gap-x-4 gap-y-3 @[640px]:grid-cols-4">
        {STEPS.map((s, i) => {
          const done = i < at;
          const now = i === at;
          return (
            <li
              key={s.key}
              aria-current={now ? "step" : undefined}
              aria-describedby={`step-about-${s.key}`}
              tabIndex={0}
              className="group relative flex min-w-0 cursor-help flex-col gap-1.5 rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span
                id={`step-about-${s.key}`}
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
