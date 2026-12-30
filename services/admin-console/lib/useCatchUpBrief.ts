"use client";

// A ticket's catch-up brief (F21): the card's load, the Brief me press and Accurate / Wrong.

import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api";
import type { BriefCardOut } from "@/lib/types/generated";

const REFUSAL: Record<string, string> = {
  brief_not_current: "A newer brief replaced that one. Reload to see it.",
};

/** `ticket` is the ticket as last read; each new read reads the card again. */
export function useCatchUpBrief(publicId: string, enabled: boolean, ticket: unknown) {
  const [card, setCard] = useState<BriefCardOut | null>(null);
  const [failed, setFailed] = useState(false);
  const [writing, setWriting] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const path = `/api/tickets/${publicId}/brief`;

  const load = useCallback(async () => {
    try {
      setCard(await api.get<BriefCardOut>(path));
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [path]);

  useEffect(() => {
    if (enabled) void load();
  }, [enabled, load, ticket]);

  const press = async () => {
    setWriting(true);
    setRefusal(null);
    try {
      setCard(await api.post<BriefCardOut>(path, undefined));
    } catch (err) {
      setRefusal(err instanceof ApiError ? err.message : "That didn't go through. Try again.");
    } finally {
      setWriting(false);
    }
  };

  const mark = async (accurate: boolean) => {
    const brief = card?.brief;
    if (!brief) return;
    setRefusal(null);
    const url = `${path}/${brief.id}/feedback`;
    try {
      setCard(
        card.my_feedback === accurate
          ? await api.delete<BriefCardOut>(url)
          : await api.put<BriefCardOut>(url, { accurate }),
      );
    } catch (err) {
      setRefusal(err instanceof ApiError ? (err.code && REFUSAL[err.code]) || err.message : "That didn't go through. Try again.");
    }
  };

  return { card, failed, writing, refusal, load, press, mark };
}

export type CatchUpBrief = ReturnType<typeof useCatchUpBrief>;
