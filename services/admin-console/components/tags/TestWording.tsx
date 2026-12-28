"use client";

// Tests a wording for a tag's description on past tickets, without saving it.

import { useEffect, useState } from "react";
import { FixesAndBreaks } from "@/components/tags/FixesAndBreaks";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/states";
import { ApiError, api } from "@/lib/api";
import { isMadeUp } from "@/lib/tags";
import type { CategoryEvalRunCreate, CategoryEvalRunOut } from "@/lib/types/generated";

const POLL_MS = 2500;

export function TestWording({ slug, live, wording }: { slug: string; live: string; wording: string }) {
  const [run, setRun] = useState<CategoryEvalRunOut | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const text = wording.trim();
  const testing = starting || run?.status === "pending" || run?.status === "running";

  useEffect(() => {
    if (!run || (run.status !== "pending" && run.status !== "running")) return;
    const timer = window.setTimeout(async () => {
      try {
        setRun(await api.get<CategoryEvalRunOut>(`/api/tags/${slug}/eval-runs/${run.id}`));
      } catch {
        setRun({ ...run });
      }
    }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [run, slug]);

  const test = async () => {
    setError(null);
    setStarting(true);
    const body: CategoryEvalRunCreate = { mode: "test_wording", wording: text };
    try {
      setRun(await api.post<CategoryEvalRunOut>(`/api/tags/${slug}/eval-runs`, body));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't start the test.");
    } finally {
      setStarting(false);
    }
  };

  const failed = error ?? (run?.status === "failed" ? run.error_message || "Unknown error" : null);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={testing || !text || text === live.trim()}
          onClick={() => void test()}
        >
          {testing ? "Testing…" : "Test my wording"}
        </Button>
        <span className="text-xs text-muted-foreground">
          {testing ? "The first test of a tag takes a few minutes." : "Nothing is saved."}
        </span>
      </div>
      <div aria-live="polite">
        {failed && <ErrorState compact title="The test didn't finish">{failed}</ErrorState>}
        {!failed && run?.status === "completed" && (
          <div className="flex flex-col gap-3 rounded-md border bg-muted/20 p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold">{verdict(run)}</span>
              {isMadeUp(run) && <Badge variant="info">Made-up tickets</Badge>}
              {run.suggested_description !== text && <Badge variant="warn">Wording changed since</Badge>}
            </div>
            <FixesAndBreaks fixed={run.fixed ?? []} broken={run.broken ?? []} />
          </div>
        )}
      </div>
    </div>
  );
}

/** What a run's description does to the tickets it was scored on. */
export function verdict(run: CategoryEvalRunOut): string {
  const fixed = run.fixed?.length ?? 0;
  const broken = run.broken?.length ?? 0;
  return fixed || broken ? `Fixes ${fixed}, breaks ${broken}` : "No ticket changes";
}
