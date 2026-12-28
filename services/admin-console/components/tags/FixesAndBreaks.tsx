"use client";

// The tickets a description fixes and breaks, against the one it is compared with.

import { CheckCircle2, XCircle } from "lucide-react";
import type { SampleMisclassificationOut } from "@/lib/types/generated";

const SHOWN = 5;

export function FixesAndBreaks({
  fixed,
  broken,
}: {
  fixed: SampleMisclassificationOut[];
  broken: SampleMisclassificationOut[];
}) {
  if (!fixed.length && !broken.length) return null;
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Tickets title="Now right" samples={fixed} good />
      <Tickets title="Now wrong" samples={broken} />
    </div>
  );
}

function Tickets({ title, samples, good }: { title: string; samples: SampleMisclassificationOut[]; good?: boolean }) {
  const Icon = good ? CheckCircle2 : XCircle;
  if (!samples.length) return null;
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="text-xs font-medium text-muted-foreground">
        {title} <span className="tabular-nums">{samples.length}</span>
      </div>
      <ul className="flex flex-col gap-1.5">
        {samples.slice(0, SHOWN).map((s) => (
          <li key={s.id} className="flex min-w-0 gap-2 rounded border bg-background px-2.5 py-1.5 text-xs">
            <Icon aria-hidden className={`mt-0.5 size-3.5 shrink-0 ${good ? "text-ok" : "text-danger"}`} />
            <span className="min-w-0">
              <span className="block truncate" title={s.subject_masked} data-no-translate>
                {s.subject_masked}
              </span>
              <span className="font-mono text-[11px] text-muted-foreground" data-no-translate>
                {good ? `${s.predicted} → ${s.truth}` : `${s.truth} → ${s.predicted}`}
              </span>
            </span>
          </li>
        ))}
      </ul>
      {samples.length > SHOWN && (
        <span className="text-xs text-muted-foreground">{`and ${samples.length - SHOWN} more`}</span>
      )}
    </div>
  );
}
