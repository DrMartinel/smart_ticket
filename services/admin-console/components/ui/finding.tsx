// One thing the figures show, marked by how serious it is.

import { CircleAlert, CircleCheck, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import type { FindingTone } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const TONE = {
  danger: { icon: CircleAlert, ink: "text-danger" },
  warn: { icon: TriangleAlert, ink: "text-warn" },
  ok: { icon: CircleCheck, ink: "text-ok" },
};

export function Finding({ tone, children }: { tone: FindingTone; children: ReactNode }) {
  const { icon: Icon, ink } = TONE[tone];
  return (
    <p className="flex items-start gap-2 text-base font-medium">
      <Icon aria-hidden className={cn("mt-1 size-4 shrink-0", ink)} />
      <span>{children}</span>
    </p>
  );
}
