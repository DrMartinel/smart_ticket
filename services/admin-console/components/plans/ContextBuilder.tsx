"use client";

// A plan context as rows of belief, op and value, from /api/plans/catalog (F23). core-api's lint
// still decides whether a context is valid; this only offers what the catalog names.

import type { BeliefOut, PlanCatalogOut } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export type Predicate = { belief: string; op: string; value?: unknown };

const OP_LABEL: Record<string, string> = {
  eq: "is",
  ne: "is not",
  in: "is one of",
  not_in: "is none of",
  is_true: "is true",
  is_false: "is false",
  lte: "≤",
  gte: "≥",
};

/** The value a predicate on `belief` with `op` starts with. */
function startValue(belief: BeliefOut, op: string, bounds: string[]): unknown {
  if (belief.kind === "bool") return undefined;
  if (belief.kind === "number") return { threshold: bounds[0] ?? "" };
  if (op === "in" || op === "not_in") return [];
  return belief.values[0] ?? "";
}

function fresh(belief: BeliefOut, bounds: string[], op = belief.ops[0]): Predicate {
  const value = startValue(belief, op, bounds);
  return value === undefined ? { belief: belief.name, op } : { belief: belief.name, op, value };
}

function Row({
  predicate,
  catalog,
  onChange,
  onRemove,
}: {
  predicate: Predicate;
  catalog: PlanCatalogOut;
  onChange: (p: Predicate) => void;
  onRemove: () => void;
}) {
  const bounds = Object.keys(catalog.bounds);
  const belief = catalog.beliefs.find((b) => b.name === predicate.belief);
  const many = predicate.op === "in" || predicate.op === "not_in";
  const chosen = Array.isArray(predicate.value) ? (predicate.value as string[]) : [];
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border p-2">
      <Select
        value={predicate.belief}
        onValueChange={(name) => {
          const next = catalog.beliefs.find((b) => b.name === name);
          if (next) onChange(fresh(next, bounds));
        }}
      >
        <SelectTrigger className="w-[220px]" aria-label="Belief">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {catalog.beliefs.map((b) => (
            <SelectItem key={b.name} value={b.name}>
              {b.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {belief && (
        <Select value={predicate.op} onValueChange={(op) => onChange(fresh(belief, bounds, op))}>
          <SelectTrigger className="w-[130px]" aria-label="Test">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {belief.ops.map((op) => (
              <SelectItem key={op} value={op}>
                {OP_LABEL[op] ?? op}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {belief?.kind === "number" && (
        <Select
          value={(predicate.value as { threshold?: string } | undefined)?.threshold ?? ""}
          onValueChange={(threshold) => onChange({ ...predicate, value: { threshold } })}
        >
          <SelectTrigger className="w-[180px]" aria-label="Bound">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {bounds.map((b) => (
              <SelectItem key={b} value={b}>
                {b} ({catalog.bounds[b]})
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {belief?.kind === "enum" && !many && (
        <Select
          value={String(predicate.value ?? "")}
          onValueChange={(value) => onChange({ ...predicate, value })}
        >
          <SelectTrigger className="w-[180px]" aria-label="Value">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {belief.values.map((v) => (
              <SelectItem key={v} value={v}>
                {v}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {belief?.kind === "enum" && many && (
        <div className="flex flex-wrap gap-3">
          {belief.values.map((v) => (
            <label key={v} className="flex items-center gap-1 text-xs">
              <Checkbox
                checked={chosen.includes(v)}
                onCheckedChange={(on) =>
                  onChange({
                    ...predicate,
                    value: on ? [...chosen, v] : chosen.filter((x) => x !== v),
                  })
                }
              />
              {v}
            </label>
          ))}
        </div>
      )}
      <Button variant="ghost" size="sm" type="button" onClick={onRemove} className="ml-auto">
        Remove
      </Button>
      {belief?.meaning && <p className="basis-full text-xs text-muted-foreground">{belief.meaning}</p>}
    </div>
  );
}

/** Edits a context as rows; the catalog bounds what each row may say. */
export function ContextBuilder({
  value,
  catalog,
  onChange,
}: {
  value: Predicate[];
  catalog: PlanCatalogOut;
  onChange: (context: Predicate[]) => void;
}) {
  const bounds = Object.keys(catalog.bounds);
  const first = catalog.beliefs[0];
  return (
    <div className="grid gap-2">
      {value.length === 0 && (
        <p className="text-xs text-muted-foreground">No conditions: only the goal and the fixed guards.</p>
      )}
      {value.map((p, i) => (
        <Row
          key={i}
          predicate={p}
          catalog={catalog}
          onChange={(next) => onChange(value.map((q, j) => (j === i ? next : q)))}
          onRemove={() => onChange(value.filter((_, j) => j !== i))}
        />
      ))}
      <div>
        <Button
          variant="outline"
          size="sm"
          type="button"
          disabled={!first || value.length >= catalog.max_predicates}
          onClick={() => first && onChange([...value, fresh(first, bounds)])}
        >
          Add a condition
        </Button>
        <span className="ml-2 text-xs text-muted-foreground">
          {value.length} of at most {catalog.max_predicates}
        </span>
      </div>
    </div>
  );
}
