"use client";

// How a department handles tickets (ADR-0067): who takes them, how they are handed out, the categories it owns
// and whether it is the fallback, with a reason on every save.

import { useCallback, useEffect, useState } from "react";
import { TeamForm, bodyOf, draftOf, type TeamDraft } from "@/components/teams/TeamForm";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ApiError, api } from "@/lib/api";
import type { TeamDetailOut } from "@/lib/types/generated";

export function TeamHandling({ slug, canEdit, onSaved }: { slug: string; canEdit: boolean; onSaved?: () => void }) {
  const [team, setTeam] = useState<TeamDetailOut | null>(null);
  const [draft, setDraft] = useState<TeamDraft | null>(null);
  const [taken, setTaken] = useState<{ category: string; team: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const load = useCallback(async () => {
    setTeam(null);
    setDraft(null);
    setTaken(null);
    setSaved(false);
    try {
      const t = await api.get<TeamDetailOut>(`/api/teams/${encodeURIComponent(slug)}`);
      setTeam(t);
      setDraft(draftOf(t));
      setError(null);
    } catch {
      setError("Couldn't load how this department handles tickets.");
    }
  }, [slug]);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async (move = false) => {
    if (!draft) return;
    setError(null);
    setSaved(false);
    try {
      const t = await api.patch<TeamDetailOut>(`/api/teams/${encodeURIComponent(slug)}`, bodyOf(draft, move));
      setTeam(t);
      setDraft(draftOf(t));
      setTaken(null);
      setSaved(true);
      onSaved?.();
    } catch (err) {
      if (err instanceof ApiError && err.code === "category_taken") {
        setTaken(err.details as { category: string; team: string });
        return;
      }
      setError(err instanceof ApiError ? err.message : "Couldn't save.");
    }
  };

  const takers = team?.members.filter((m) => m.is_available).length ?? 0;

  return (
    <section className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="eyebrow">Handling tickets</h3>
        {team && (
          <span className="flex items-center gap-2 text-xs text-muted-foreground">
            {team.is_fallback && <Badge variant="info">fallback</Badge>}
            {team.members.length === 0
              ? "No support staff here, so nobody takes its tickets"
              : `${team.members.length} support staff take its tickets, ${takers} available`}
          </span>
        )}
      </div>
      {error && <p className="text-sm text-danger">{error}</p>}
      {draft && team && <TeamForm draft={draft} owned={team.categories} disabled={!canEdit} onChange={(patch) => setDraft({ ...draft, ...patch })} />}
      {taken && (
        <div className="flex flex-wrap items-center gap-3 rounded-md bg-warn-soft px-3 py-2 text-sm text-warn">
          <span>
            {taken.category} belongs to {taken.team}.
          </span>
          <Button variant="outline" onClick={() => void save(true)}>
            Move it here
          </Button>
        </div>
      )}
      {canEdit && draft && (
        <div className="flex items-center justify-end gap-3">
          {saved && <span className="text-xs text-muted-foreground">Saved.</span>}
          <Button size="sm" disabled={!draft.reason.trim()} onClick={() => void save()}>
            Save ticket handling
          </Button>
        </div>
      )}
    </section>
  );
}
