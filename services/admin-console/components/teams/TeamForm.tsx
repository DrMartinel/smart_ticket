"use client";

// How a department handles tickets (F2, ADR-0067): strategy, cap, owned categories, fallback and the reason for a save.

import type { TeamOut, TeamStrategy } from "@/lib/types/generated";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CategoryReadError } from "@/components/CategorySelect";
import { useCategories } from "@/lib/categories";

export const STRATEGY_LABEL: Record<string, string> = {
  least_loaded: "Fewest open tickets",
  round_robin: "Assigned longest ago",
};

export interface TeamDraft {
  categories: string[];
  strategy: TeamStrategy;
  max_open_per_member: string;
  is_fallback: boolean;
  reason: string;
}

export function draftOf(team: TeamOut): TeamDraft {
  return {
    categories: team.categories,
    strategy: team.strategy as TeamStrategy,
    max_open_per_member: team.max_open_per_member ? String(team.max_open_per_member) : "",
    is_fallback: team.is_fallback,
    reason: "",
  };
}

/** The request body a save sends. */
export function bodyOf(d: TeamDraft, move = false) {
  return {
    categories: d.categories,
    strategy: d.strategy,
    max_open_per_member: d.max_open_per_member ? Number(d.max_open_per_member) : null,
    is_fallback: d.is_fallback,
    move_categories: move,
    reason: d.reason,
  };
}

export function TeamForm({
  draft: d,
  owned,
  disabled = false,
  onChange,
}: {
  draft: TeamDraft;
  // The categories the saved team owns.
  owned: string[];
  disabled?: boolean;
  onChange: (patch: Partial<TeamDraft>) => void;
}) {
  const { categories, error: categoriesError, retry: retryCategories } = useCategories();
  const known = categories.length > 0 || categoriesError !== null;
  const options = [
    ...categories.map((c) => ({ slug: c.slug, label: c.name })),
    ...(known ? [...new Set([...owned, ...d.categories])] : [])
      .filter((slug) => !categories.some((c) => c.slug === slug))
      .map((slug) => ({ slug, label: categoriesError ? slug : `${slug} (inactive)` })),
  ];
  return (
    <div className="flex flex-col gap-4 text-sm">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1">
          <span className="text-xs text-muted-foreground">Who gets the next ticket</span>
          <Select value={d.strategy} disabled={disabled} onValueChange={(v) => onChange({ strategy: v as TeamStrategy })}>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(STRATEGY_LABEL).map(([value, label]) => (
                <SelectItem key={value} value={value}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-muted-foreground">Open tickets per member (cap)</span>
          <Input
            type="number"
            min={1}
            value={d.max_open_per_member}
            disabled={disabled}
            placeholder="No cap"
            onChange={(e) => onChange({ max_open_per_member: e.target.value })}
          />
        </label>
      </div>
      <fieldset className="flex flex-wrap gap-x-4 gap-y-1.5" disabled={disabled}>
        <legend className="pb-1.5 text-xs text-muted-foreground">Tags it owns</legend>
        {categoriesError && <CategoryReadError error={categoriesError} onRetry={retryCategories} />}
        {options.map((c) => (
          <label key={c.slug} className="flex items-center gap-1.5">
            <Checkbox
              checked={d.categories.includes(c.slug)}
              disabled={disabled}
              onCheckedChange={() =>
                onChange({
                  categories: d.categories.includes(c.slug) ? d.categories.filter((x) => x !== c.slug) : [...d.categories, c.slug],
                })
              }
            />
            {c.label}
          </label>
        ))}
      </fieldset>
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <label className="flex items-center gap-1.5">
          <Checkbox checked={d.is_fallback} disabled={disabled} onCheckedChange={(on) => onChange({ is_fallback: on === true })} />
          Fallback (gets tickets whose primary tag no department owns)
        </label>
      </div>
      {!disabled && (
        <label className="flex flex-col gap-1">
          <span className="text-xs text-muted-foreground">Reason for this change (kept in the audit log)</span>
          <Input value={d.reason} maxLength={500} onChange={(e) => onChange({ reason: e.target.value })} />
        </label>
      )}
    </div>
  );
}
