// The one thing to do next with a ticket, and its button.

import { ArrowRight } from "lucide-react";
import type { ReactNode } from "react";

export default function NextStepBar({ title, detail, children }: { title: string; detail?: string; children?: ReactNode }) {
  return (
    <section
      aria-label="Next step"
      className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-md border border-primary/40 bg-primary-soft px-4 py-3"
    >
      <div className="flex min-w-0 items-center gap-2">
        <ArrowRight className="size-4 shrink-0 text-primary" aria-hidden />
        <p className="text-sm">
          <span className="font-semibold">{title}</span>
          {detail && <span className="text-muted-foreground"> · {detail}</span>}
        </p>
      </div>
      {children}
    </section>
  );
}
