"use client";

// One custom field's input, with its name, what its rules ask for and any error.

import type { TicketField } from "@/lib/lifecycle";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";

export type FieldDraft = string | boolean;

export function toDraft(field: TicketField, raw: unknown): FieldDraft {
  if (field.field_type === "checkbox") return raw === true;
  if (raw === null || raw === undefined) return "";
  return String(raw);
}

export function fromDraft(field: TicketField, draft: FieldDraft): unknown {
  if (field.field_type === "checkbox") return draft === true;
  const text = String(draft ?? "");
  if (text.trim() === "") return null;
  if (field.field_type === "number") {
    const n = Number(text);
    return Number.isFinite(n) ? n : text;
  }
  return text;
}

/** What the field's rules ask for, in words. */
export function ruleHints(rules: { rule: string; params: Record<string, unknown> }[]): string | null {
  const parts = rules
    .map((r) => {
      switch (r.rule) {
        case "min_length":
          return `at least ${r.params.min} characters`;
        case "max_length":
          return `at most ${r.params.max} characters`;
        case "min":
          return `${r.params.min} or more`;
        case "max":
          return `${r.params.max} or less`;
        case "not_past":
          return "today or later";
        case "before_sla":
          return "before the deadline";
        case "valid_url":
          return "a link that starts with http";
        case "pattern":
          return `in the form ${r.params.pattern}`;
        case "one_of":
          return `one of ${r.params.values}`;
        default:
          return null;
      }
    })
    .filter(Boolean);
  return parts.length ? [...new Set(parts)].join(", ") : null;
}

export function TicketFieldInput({
  field,
  value,
  onChange,
  required,
  hint,
  error,
  disabled,
}: {
  field: TicketField;
  value: FieldDraft;
  onChange: (next: FieldDraft) => void;
  required: boolean;
  hint: string | null;
  error?: string | null;
  disabled?: boolean;
}) {
  const id = `cf-${field.id}`;
  const shared = {
    id,
    disabled,
    value: String(value),
    "aria-invalid": error ? true : undefined,
    "aria-describedby": error || hint ? `${id}-note` : undefined,
    onChange: (e: { target: { value: string } }) => onChange(e.target.value),
  };
  const note = (error || hint) && (
    <span id={`${id}-note`} role={error ? "alert" : undefined} className={`text-xs ${error ? "text-danger" : "text-muted-foreground"}`}>
      {error || `Needs to be ${hint}.`}
    </span>
  );

  if (field.field_type === "checkbox")
    return (
      <div className="flex flex-col gap-1">
        <label className="flex items-center gap-2 text-sm font-medium" htmlFor={id}>
          <Checkbox
            id={id}
            disabled={disabled}
            checked={value === true}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${id}-note` : undefined}
            onCheckedChange={(on) => onChange(on === true)}
          />
          <span>
            {field.name}
            {required && <span className="font-normal text-muted-foreground"> (must be ticked)</span>}
          </span>
        </label>
        {error && note}
      </div>
    );

  return (
    <div className="flex flex-col gap-1.5">
      <label className="text-sm font-medium" htmlFor={id}>
        {field.name}
        {required && <span className="font-normal text-muted-foreground"> (needed)</span>}
      </label>
      {field.field_type === "textarea" ? (
        <Textarea rows={3} {...shared} />
      ) : field.field_type === "select" ? (
        <Select value={String(value)} onValueChange={onChange} disabled={disabled}>
          <SelectTrigger id={id} aria-invalid={shared["aria-invalid"]} aria-describedby={shared["aria-describedby"]}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="">Choose one</SelectItem>
            {field.options.map((opt) => (
              <SelectItem key={opt} value={opt}>
                {opt}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : (
        <Input
          {...shared}
          type={field.field_type === "number" || field.field_type === "date" || field.field_type === "url" ? field.field_type : "text"}
          step={field.field_type === "number" ? "any" : undefined}
          placeholder={field.field_type === "user" ? "Username" : field.field_type === "url" ? "https://…" : undefined}
        />
      )}
      {note}
    </div>
  );
}
