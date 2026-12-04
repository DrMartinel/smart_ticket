"use client";

// A titled section the person can open and close.

import { type ReactNode, useState } from "react";
import { ChevronRight } from "lucide-react";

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
  const [opened, setOpened] = useState(open);
  return (
    <details open={open} onToggle={(e) => e.currentTarget.open && setOpened(true)} data-tour={tour} className="group rounded-md border border-border bg-card">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-4 py-2 text-sm font-semibold [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform duration-150 group-open:rotate-90" aria-hidden />
        {title}
        {note && <span className="ml-auto min-w-0 truncate text-xs font-normal text-muted-foreground">{note}</span>}
      </summary>
      {(open || opened) && <div className="px-4 pb-4">{children}</div>}
    </details>
  );
}
