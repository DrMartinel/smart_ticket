"use client";

// A ticket's similar resolved tickets (F20): one load, and the "This helped" press.

import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api";
import type { HelpedOut, SolvedBeforeOut } from "@/lib/types/generated";

const REFUSAL: Record<string, string> = {
  solved_before_not_offered: "That ticket is no longer offered here. Reload to see the current list.",
};

export function useSolvedBefore(publicId: string, enabled = true) {
  const [result, setResult] = useState<SolvedBeforeOut | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setResult(await api.get<SolvedBeforeOut>(`/api/tickets/${publicId}/solved-before`));
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [publicId]);

  useEffect(() => {
    if (enabled) void load();
  }, [enabled, load]);

  const toggleHelped = async (source: string, helped: boolean) => {
    setBusy(source);
    setRefusal(null);
    const path = `/api/tickets/${publicId}/solved-before/${source}/helped`;
    try {
      const out = await (helped ? api.delete<HelpedOut>(path) : api.post<HelpedOut>(path, undefined));
      setResult((r) =>
        r && { ...r, items: r.items.map((i) => (i.public_id === out.source ? { ...i, helped_by_me: out.helped } : i)) },
      );
    } catch (err) {
      setRefusal(err instanceof ApiError ? (err.code && REFUSAL[err.code]) || err.message : "That didn't go through. Try again.");
    } finally {
      setBusy(null);
    }
  };

  return { result, failed, busy, refusal, load, toggleHelped };
}

export type SolvedBefore = ReturnType<typeof useSolvedBefore>;
