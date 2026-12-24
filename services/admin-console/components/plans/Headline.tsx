"use client";

// What a plan is doing now, why, and the presses that move it on.

import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

const INK = { neutral: "text-muted-foreground", info: "text-primary", ok: "text-ok", warn: "text-warn", danger: "text-danger" };

export interface Now {
  icon: LucideIcon;
  tone: keyof typeof INK;
  title: string;
  detail?: string;
  action?: ReactNode;
}

export function Headline({ now, tour }: { now: Now; tour?: string }) {
  const Icon = now.icon;
  return (
    <div data-tour={tour} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
      <div role="status" className="flex min-w-0 flex-1 basis-72 items-start gap-3">
        <Icon aria-hidden className={cn("mt-0.5 size-6 shrink-0", INK[now.tone])} />
        <div className="min-w-0">
          <p className="text-lg leading-7 font-semibold">{now.title}</p>
          {now.detail && <p className="mt-0.5 max-w-prose text-sm text-muted-foreground">{now.detail}</p>}
        </div>
      </div>
      {now.action && <div className="flex flex-wrap items-center gap-2 max-sm:w-full max-sm:[&_button]:h-11">{now.action}</div>}
    </div>
  );
}
