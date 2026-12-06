"use client";

// A titled section the person can open and close.

import { type ReactNode, useState } from "react";
import { ChevronRight } from "lucide-react";
import { Collapse } from "@/components/ui/motion";
import { cn } from "@/lib/utils";

export default function Fold({
  title,
  note,
  open = false,
  tour,
  children,
}: {
  title: string;
  note?: ReactNode;
  open?: boolean;
  tour?: string;
  children: ReactNode;
}) {
  const [isOpen, setIsOpen] = useState(open);
  return (
    <section data-tour={tour} className="rounded-md border border-border bg-card">
      <button
        type="button"
        aria-expanded={isOpen}
        onClick={() => setIsOpen((was) => !was)}
        className="flex min-h-11 w-full cursor-pointer items-center gap-2 rounded-md px-4 py-2 text-left text-sm font-semibold transition-colors duration-150 hover:bg-muted/40"
      >
        <ChevronRight
          className={cn("size-4 shrink-0 text-muted-foreground transition-transform duration-200 ease-out", isOpen && "rotate-90")}
          aria-hidden
        />
        <span>{title}</span>
        {note && <span className="ml-auto min-w-0 truncate text-xs font-normal text-muted-foreground">{note}</span>}
      </button>
      <Collapse open={isOpen} mountOnOpen>
        <div className="px-4 pb-4">{children}</div>
      </Collapse>
    </section>
  );
}
