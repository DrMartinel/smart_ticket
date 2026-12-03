// The one thing to do next with a ticket, and its buttons.

import type { ReactNode } from "react";

export default function NextStepBar({ title, detail, children }: { title: string; detail?: string; children?: ReactNode }) {
  return (
    <section aria-label="Next step" data-tour="ticket-stages" className="flex flex-wrap items-center justify-between gap-3 border-y border-border py-3">
      <p className="min-w-0 text-sm">
        <span className="font-semibold">{title}</span>
        {detail && <span className="text-muted-foreground"> · {detail}</span>}
      </p>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </section>
  );
}
