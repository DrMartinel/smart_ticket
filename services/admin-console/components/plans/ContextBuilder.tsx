"use client";

// A plan context as rows of belief, op and value, from /api/plans/catalog (F23). core-api's lint
// still decides whether a context is valid; this only offers what the catalog names.

import { ALWAYS_CHECKED, BELIEF, BELIEF_HINT, OP, boundLabel, boundsFor, valueLabel, type Predicate } from "@/lib/plans";
import type { BeliefOut, PlanCatalogOut } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

/** The value a predicate on `belief` with `op` starts with. */
function startValue(belief: BeliefOut, op: string, bounds: string[]): unknown {
  if (belief.kind === "bool") return undefined;
  if (belief.kind === "number") return { threshold: boundsFor(belief.name, bounds)[0] ?? "" };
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
  number,
  used,
  idle,
  onChange,
  onRemove,
}: {
  predicate: Predicate;
  number: number;
  used: string[];
  /** Whether it changes too few past answers to be kept. */
  idle: boolean;
  catalog: PlanCatalogOut;
  onChange: (p: Predicate) => void;
  onRemove: () => void;
}) {
  const bounds = Object.keys(catalog.bounds);
  const belief = catalog.beliefs.find((b) => b.name === predicate.belief);
  const many = predicate.op === "in" || predicate.op === "not_in";
  const chosen = Array.isArray(predicate.value) ? (predicate.value as string[]) : [];
  // A stored value the catalog no longer offers stays visible, so it can be taken out.
  const offered = belief?.values ?? [];
  const values = [...offered, ...chosen.filter((v) => !offered.includes(v))];
  const beliefs = catalog.beliefs.filter(
    (b) => b.name === predicate.belief || (!ALWAYS_CHECKED.has(b.name) && !used.includes(b.name)),
  );
  return (
    <fieldset className="flex flex-wrap items-center gap-2 rounded-md border p-3">
      <legend className="sr-only">{`Condition ${number}`}</legend>
      <span className="num w-5 text-sm text-muted-foreground" aria-hidden>
        {`${number}.`}
      </span>
      <Select
        value={predicate.belief}
        onValueChange={(name) => {
          const next = catalog.beliefs.find((b) => b.name === name);
          if (next) onChange(fresh(next, bounds));
        }}
      >
        <SelectTrigger className="w-full sm:w-[220px]" aria-label="What to check" title={BELIEF_HINT[predicate.belief]}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {beliefs.map((b) => (
            <SelectItem key={b.name} value={b.name}>
              {BELIEF[b.name] ?? b.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {belief && (
        <Select value={predicate.op} onValueChange={(op) => onChange(fresh(belief, bounds, op))}>
          <SelectTrigger className="w-[130px]" aria-label="How to compare">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {belief.ops.map((op) => (
              <SelectItem key={op} value={op}>
                {OP[op] ?? op}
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
          <SelectTrigger className="w-[180px]" aria-label="Limit">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {[
              ...new Set([
                ...boundsFor(belief.name, bounds),
                (predicate.value as { threshold?: string } | undefined)?.threshold ?? "",
              ]),
            ].filter(Boolean).map((b) => (
              <SelectItem key={b} value={b}>
                {boundLabel(b, catalog.bounds[b])}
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
                {valueLabel(v)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {belief?.kind === "enum" && many && (
        <div className="flex flex-wrap gap-3">
          {values.map((v) => (
            <label key={v} className="flex min-h-8 items-center gap-1.5 text-sm">
              <Checkbox
                checked={chosen.includes(v)}
                onCheckedChange={(on) =>
                  onChange({
                    ...predicate,
                    value: on ? [...chosen, v] : chosen.filter((x) => x !== v),
                  })
                }
              />
              <span>{valueLabel(v)}</span>
              {!offered.includes(v) && <span className="text-danger">no longer allowed</span>}
            </label>
          ))}
        </div>
      )}
      <Button variant="ghost" size="sm" type="button" onClick={onRemove} className="ml-auto" aria-label={`Remove condition ${number}`}>
        Remove
      </Button>
      {many && chosen.length === 0 && <p className="basis-full pl-7 text-sm text-warn">Tick at least one.</p>}
      {idle && (
        <p className="basis-full pl-7 text-sm text-warn">This changes almost nothing. Remove it, or the test will fail.</p>
      )}
    </fieldset>
  );
}

/** Edits a context as rows; the catalog bounds what each row may say. */
export function ContextBuilder({
  value,
  catalog,
  idle,
  onChange,
}: {
  value: Predicate[];
  /** The positions of conditions that change nothing. */
  idle: number[];
  catalog: PlanCatalogOut;
  onChange: (context: Predicate[]) => void;
}) {
  const bounds = Object.keys(catalog.bounds);
  const used = value.map((p) => p.belief);
  const first = catalog.beliefs.find((b) => !ALWAYS_CHECKED.has(b.name) && !used.includes(b.name));
  return (
    <div className="grid gap-2">
      {value.length === 0 && (
        <p className="text-xs text-muted-foreground">No conditions yet.</p>
      )}
      {value.map((p, i) => (
        <Row
          key={i}
          number={i + 1}
          used={used}
          idle={idle.includes(i)}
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
          {`${value.length} of ${catalog.max_predicates}`}
        </span>
      </div>
    </div>
  );
}
