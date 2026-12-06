"use client";

// A ticket's cue runs, shared by the Cues tab, the checks strip, the action bar and the resolve
// form: one load, one poll while a run is running, and the re-check and link actions.

import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "@/lib/api";
import { unreachedBy } from "@/lib/cues";
import type { CueOut, CueRunOut, ResourceKind, TicketCuesOut } from "@/lib/types/generated";

const REFUSAL: Record<string, string> = {
  infra_not_found: "The cloud has no such resource.",
  infra_backend_unavailable: "The cloud did not answer. Try again.",
};

/** What the latest run says, in the counts a one-line verdict needs. */
export interface CueSummary {
  running: boolean;
  readable: number;
  needing: number;
  dangerous: boolean;
  unreached: number;
  top: { cue: CueOut; about: string | null }[];
}

export function summarize(run: CueRunOut | undefined): CueSummary | null {
  if (!run) return null;
  const all = [
    ...run.overview.map((cue) => ({ cue, about: null as string | null })),
    ...run.resources.flatMap((r) => r.cues.map((cue) => ({ cue, about: r.name }))),
  ];
  const concerns = all.filter((x) => !unreachedBy(x.cue) && x.cue.concern);
  const rank = (x: { cue: CueOut }) => (x.cue.concern === "danger" ? 0 : 1);
  return {
    running: run.outcome === "running",
    readable: all.filter((x) => !unreachedBy(x.cue)).length,
    needing: concerns.length,
    dangerous: concerns.some((x) => x.cue.concern === "danger"),
    unreached: all.filter((x) => unreachedBy(x.cue)).length,
    top: [...concerns].sort((a, b) => rank(a) - rank(b)).slice(0, 2),
  };
}

export function useCues(publicId: string, enabled = true) {
  const [runs, setRuns] = useState<CueRunOut[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setRuns((await api.get<TicketCuesOut>(`/api/tickets/${publicId}/cues`)).runs);
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [publicId]);

  useEffect(() => {
    if (enabled) void load();
  }, [enabled, load]);

  useEffect(() => {
    if (!runs?.some((r) => r.outcome === "running")) return;
    const timer = setInterval(() => void load(), 2000);
    return () => clearInterval(timer);
  }, [runs, load]);

  const act = async (path: string, body: object) => {
    setBusy(true);
    setRefusal(null);
    try {
      await api.post(`/api/tickets/${publicId}/cues/${path}`, body);
      await load();
      return true;
    } catch (err) {
      setRefusal(err instanceof ApiError ? (err.code && REFUSAL[err.code]) || err.message : "That didn't go through. Try again.");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const latest = runs?.at(-1);
  return {
    runs,
    latest,
    summary: summarize(latest),
    failed,
    busy,
    refusal,
    load,
    recheck: () => act("recheck", {}),
    link: (target: { kind: ResourceKind; resource_id: string }) => act("resources", { kind: target.kind, resource_id: target.resource_id }),
  };
}

export type Cues = ReturnType<typeof useCues>;
