"use client";

// A plan context as rows of belief, op and value, from /api/plans/catalog (F23). core-api's lint
// still decides whether a context is valid; this only offers what the catalog names.

import { useState } from "react";
import {
  ALWAYS_CHECKED,
  BELIEF,
  BELIEF_GROUPS,
  OP,
  asPercent,
  limitOf,
  notesOn,
  valueLabel,
  valuesFor,
  type Predicate,
} from "@/lib/plans";
import type { BeliefOut, PlanCatalogOut } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

/** The value a predicate on `belief` with `op` starts with. */
function startValue(belief: BeliefOut, op: string): unknown {
  if (belief.kind === "bool") return undefined;
  if (belief.kind === "number") return { number: null };
  if (op === "in" || op === "not_in") return [];
  return belief.values[0] ?? "";
}

function fresh(belief: BeliefOut, op = belief.kind === "number" ? "lte" : belief.ops[0]): Predicate {
  const value = startValue(belief, op);
  return value === undefined ? { belief: belief.name, op } : { belief: belief.name, op, value };
}

/** The beliefs under their group's heading, in the form's order. */
function grouped(beliefs: BeliefOut[]): { label: string; beliefs: BeliefOut[] }[] {
  const known = new Set(BELIEF_GROUPS.flatMap((g) => g.beliefs));
  const groups = BELIEF_GROUPS.map((g) => ({
    label: g.label,
    beliefs: g.beliefs.flatMap((name) => beliefs.filter((b) => b.name === name)),
  }));
  return [...groups, { label: "Other", beliefs: beliefs.filter((b) => !known.has(b.name)) }].filter(
    (g) => g.beliefs.length > 0,
  );
}

/** A typed limit: a percentage for a share, else a whole number. */
function Limit({
  belief,
  limit,
  onChange,
}: {
  belief: BeliefOut;
  limit: number | undefined;
  onChange: (limit: number | null) => void;
}) {
  const percent = belief.unit === "ratio";
  const [typed, setTyped] = useState("");
  const read = (raw: string): number | null => {
    const n = Number(raw);
    if (raw.trim() === "" || !Number.isFinite(n) || n < 0) return null;
    if (percent) return n <= 100 ? asPercent(n / 100) / 100 : null;
    return Number.isSafeInteger(n) ? n : null;
  };
  // What was typed, unless the condition now holds another limit.
  const text = limit === undefined || read(typed) === limit ? typed : String(percent ? asPercent(limit) : limit);
  const wrong = read(text) === null;
  return (
    <span className="flex items-center gap-1.5">
      <Input
        type="number"
        inputMode={percent ? "decimal" : "numeric"}
        min={0}
        max={percent ? 100 : undefined}
        step={percent ? "any" : 1}
        value={text}
        aria-label="Limit"
        aria-invalid={wrong && text !== ""}
        className="num w-24"
        onChange={(e) => {
          setTyped(e.target.value);
          onChange(read(e.target.value));
        }}
      />
      {percent && <span className="text-sm text-muted-foreground">%</span>}
      {wrong && (
        <span className="text-sm text-warn">{percent ? "Type 0 to 100." : "Whole number."}</span>
      )}
    </span>
  );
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
  const belief = catalog.beliefs.find((b) => b.name === predicate.belief);
  const many = predicate.op === "in" || predicate.op === "not_in";
  const chosen = Array.isArray(predicate.value) ? (predicate.value as string[]) : [];
  // A stored value the catalog no longer offers stays visible, so it can be taken out.
  const offered = belief?.values ?? [];
  const values = belief ? valuesFor(belief, many ? chosen : predicate.value === undefined ? [] : [String(predicate.value)]) : [];
  // A fact with two answers needs no comparison: the other answer says the same.
  const either = belief?.kind === "enum" && valuesFor(belief, []).length === 2 && predicate.op === "eq";
  const notes = belief ? notesOn(belief) : [];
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
          if (next) onChange(fresh(next));
        }}
      >
        <SelectTrigger className="w-full sm:w-[220px]" aria-label="What to check">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {grouped(beliefs).map((g) => (
            <SelectGroup key={g.label}>
              <SelectLabel>{g.label}</SelectLabel>
              {g.beliefs.map((b) => (
                <SelectItem key={b.name} value={b.name}>
                  {BELIEF[b.name] ?? b.name}
                </SelectItem>
              ))}
            </SelectGroup>
          ))}
        </SelectContent>
      </Select>
      {belief && !either && (
        <Select value={predicate.op} onValueChange={(op) => onChange(belief.kind === "number" ? { ...predicate, op } : fresh(belief, op))}>
          <SelectTrigger className="w-[130px]" aria-label="How to compare">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {belief.ops.map((op) => (
              <SelectItem key={op} value={op}>
                {belief.kind === "number" && op === "eq" ? "is exactly" : (OP[op] ?? op)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {belief?.kind === "number" && (
        <Limit
          key={belief.name}
          belief={belief}
          limit={limitOf(predicate, catalog.bounds)}
          onChange={(number) => onChange({ ...predicate, value: { number } })}
        />
      )}
      {belief?.kind === "enum" && !many && (
        <Select
          value={String(predicate.value ?? "")}
          onValueChange={(value) => onChange({ ...predicate, value })}
        >
          <SelectTrigger className="w-full sm:w-auto sm:min-w-[180px]" aria-label="Value">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {values.map((v) => (
              <SelectItem key={v} value={v}>
                {valueLabel(v, belief.name)}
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
              <span>{valueLabel(v, belief.name)}</span>
              {!offered.includes(v) && <span className="text-danger">no longer allowed</span>}
            </label>
          ))}
        </div>
      )}
      <Button variant="ghost" size="sm" type="button" onClick={onRemove} className="ml-auto" aria-label={`Remove condition ${number}`}>
        Remove
      </Button>
      {notes.length > 0 && (
        <p className="flex basis-full flex-wrap gap-x-1 pl-7 text-xs text-muted-foreground">
          {notes.map((n) => (
            <span key={n}>{n}</span>
          ))}
        </p>
      )}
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
          onClick={() => first && onChange([...value, fresh(first)])}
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
