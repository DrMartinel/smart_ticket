"use client";

// What plans did on tickets: automatic starts and, while watching, what they would have started.

import Link from "next/link";
import { useState } from "react";
import type { PlanIntentionOut } from "@/lib/types/generated";
import { dateTime } from "@/lib/format";
import { RESULT, TODO, needsPerson, planName } from "@/lib/plans";
import { Tabs } from "@/components/Modal";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";

const PAGE = 8;
// core-api sends at most this many of each kind.
const SENT = 200;

export type ActivityFilter = "person" | "live" | "watching";

const KEEP: Record<ActivityFilter, (i: PlanIntentionOut) => boolean> = {
  person: needsPerson,
  live: (i) => i.mode === "live",
  watching: (i) => i.mode === "shadow",
};

const EMPTY: Record<ActivityFilter, string> = {
  person: "Nothing needs a person.",
  live: "No plan has started a server yet.",
  watching: "No watching plan has matched a ticket yet.",
};

export function PlanActivity({
  intentions,
  filter,
  onFilter,
}: {
  intentions: PlanIntentionOut[];
  filter: ActivityFilter;
  onFilter: (f: ActivityFilter) => void;
}) {
  const [shown, setShown] = useState(PAGE);
  const rows = intentions.filter(KEEP[filter]);
  const count = (f: ActivityFilter) => intentions.filter(KEEP[f]).length;
  return (
    <Panel title="Activity" className="mt-2">
      <div className="-mx-1 overflow-x-auto px-1">
        <Tabs
          tabs={[
            { key: "person", label: "Needs a person", count: count("person") },
            { key: "live", label: "Automatic starts", count: count("live") },
            { key: "watching", label: "Watching only", count: count("watching") },
          ]}
          value={filter}
          onChange={(f) => {
            setShown(PAGE);
            onFilter(f);
          }}
        />
      </div>
      {rows.length === 0 && <p className="text-sm text-muted-foreground">{EMPTY[filter]}</p>}
      <ul className="divide-y divide-border">
        {rows.slice(0, shown).map((i) => {
          const result = RESULT[i.state] ?? { label: i.state, tone: "neutral" as const };
          return (
            <li key={i.id} className="flex flex-col gap-1 py-3 text-sm sm:flex-row sm:items-start sm:justify-between sm:gap-4">
              <div className="min-w-0">
                <p className="flex flex-wrap items-center gap-x-2">
                  <span className="font-medium" title={i.resource_id} data-no-translate>
                    {i.resource_name || i.resource_id}
                  </span>
                  <Link href={`/tickets/${i.ticket}`} className="font-mono text-xs underline underline-offset-4">
                    {i.ticket}
                  </Link>
                </p>
                <p className="text-xs text-muted-foreground">
                  {`${planName(i.plan)} v${i.version} · ${dateTime(i.created_at)}`}
                </p>
              </div>
              <div className="sm:max-w-[50%] sm:text-right">
                <Badge variant={result.tone}>{result.label}</Badge>
                {needsPerson(i) && TODO[i.state] && <p className="mt-1 font-medium">{TODO[i.state]}</p>}
                {i.detail && <p className="mt-1 text-xs text-muted-foreground first-letter:uppercase">{i.detail}</p>}
              </div>
            </li>
          );
        })}
      </ul>
      {rows.length > shown && (
        <Button className="mt-2" variant="outline" size="sm" onClick={() => setShown(shown + PAGE)}>
          Show more
        </Button>
      )}
      {rows.length >= SENT && rows.length <= shown && (
        <p className="mt-2 text-xs text-muted-foreground">Only the newest are listed here.</p>
      )}
    </Panel>
  );
}
