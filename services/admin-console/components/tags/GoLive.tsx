"use client";

// The step from shadow mode to live, once the tag's current description passed.

import Link from "next/link";
import { useState } from "react";
import { Labeled } from "@/components/Modal";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/states";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api";
import type { CategoryOut, CategoryPatch, CategoryReadinessOut } from "@/lib/types/generated";

export function GoLive({
  readiness,
  onLive,
}: {
  readiness: CategoryReadinessOut;
  onLive: (tag: CategoryOut) => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const goLive = async () => {
    setError(null);
    setBusy(true);
    const body: CategoryPatch = { is_routable: true, reason: reason.trim() };
    try {
      await onLive(await api.patch<CategoryOut>(`/api/tags/${readiness.slug}`, body));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't turn the tag live.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-3 rounded-md border border-ok/40 bg-ok-soft/30 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-semibold">Ready to go live</span>
        {readiness.passed_on_synthetic && <Badge variant="info">Passed on made-up tickets</Badge>}
      </div>
      {readiness.owning_team ? (
        <>
          <div className="text-sm">
            <span>Tickets will go to</span> <strong data-no-translate>{readiness.owning_team}</strong>
          </div>
          <Labeled label="Reason" required>
            <Textarea rows={2} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          </Labeled>
          {error && <ErrorState compact title="The tag isn't live">{error}</ErrorState>}
          <Button size="sm" className="self-end" disabled={busy || !reason.trim()} onClick={() => void goLive()}>
            Go live
          </Button>
        </>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span>No team owns this tag yet.</span>
          <Button asChild variant="outline" size="sm">
            <Link href="/teams">Choose a team</Link>
          </Button>
        </div>
      )}
    </div>
  );
}
