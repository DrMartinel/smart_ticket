"use client";

import { useEffect, useMemo, useState } from "react";
import { Pencil } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Panel } from "@/components/ui/panel";
import { Textarea } from "@/components/ui/textarea";

export interface TicketFieldDef {
  id: string;
  name: string;
  field_type: string;
  options: string[];
  order: number;
  rules: { id?: string; rule: string; params: Record<string, unknown>; is_active: boolean }[];
}

export interface TicketFieldValueItem {
  field_id: string;
  field_name: string;
  value: unknown;
}

export function isFieldRequired(field: TicketFieldDef): boolean {
  return field.rules.some((r) => r.is_active && (r.rule === "required" || r.rule === "must_be_checked"));
}

export function isFieldFilled(field: TicketFieldDef, value: unknown): boolean {
  if (field.field_type === "checkbox") {
    const mustCheck = field.rules.some((r) => r.is_active && r.rule === "must_be_checked");
    return mustCheck ? value === true : value !== null && value !== undefined;
  }
  return value !== null && value !== undefined && String(value).trim() !== "";
}

export function countMissingRequiredFields(fields: TicketFieldDef[], values: TicketFieldValueItem[]): number {
  const byId = Object.fromEntries(values.map((v) => [v.field_id, v.value]));
  return fields.filter((f) => isFieldRequired(f) && !isFieldFilled(f, byId[f.id])).length;
}

function toDraftValue(field: TicketFieldDef, raw: unknown): string | boolean {
  if (field.field_type === "checkbox") return raw === true;
  if (raw === null || raw === undefined) return "";
  return String(raw);
}

function serializeDraftValue(field: TicketFieldDef, draft: string | boolean): unknown {
  if (field.field_type === "checkbox") return draft === true;
  const text = String(draft ?? "");
  if (text.trim() === "") return null;
  if (field.field_type === "number") {
    const n = Number(text);
    return Number.isFinite(n) ? n : text;
  }
  return text;
}

function ruleHints(field: TicketFieldDef): string | null {
  const parts = field.rules
    .filter((r) => r.is_active)
    .map((r) => {
      switch (r.rule) {
        case "required":
          return "required";
        case "min_length":
          return `min ${r.params.min} chars`;
        case "max_length":
          return `max ${r.params.max} chars`;
        case "min":
          return `≥ ${r.params.min}`;
        case "max":
          return `≤ ${r.params.max}`;
        case "not_past":
          return "not in the past";
        case "before_sla":
          return "before SLA due";
        case "valid_url":
          return "valid URL";
        case "must_be_checked":
          return "must be checked";
        case "pattern":
          return `matches ${r.params.pattern}`;
        default:
          return null;
      }
    })
    .filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}

function formatDisplay(field: TicketFieldDef, value: unknown) {
  const required = isFieldRequired(field);
  if (value === null || value === undefined || value === "") {
    return required ? (
      <Badge variant="warn" className="text-[11px]">
        Required
      </Badge>
    ) : (
      <span className="text-muted-foreground">—</span>
    );
  }
  if (field.field_type === "checkbox") {
    const missingCheck = required && value !== true;
    return (
      <Badge variant={value === true ? "ok" : missingCheck ? "warn" : "neutral"}>
        {value === true ? "Checked" : missingCheck ? "Must be checked" : "Unchecked"}
      </Badge>
    );
  }
  if (field.field_type === "url" && typeof value === "string" && /^https?:\/\//i.test(value)) {
    return (
      <a href={value} target="_blank" rel="noreferrer" className="break-all text-primary underline">
        {value}
      </a>
    );
  }
  return <span className="whitespace-pre-wrap break-words">{String(value)}</span>;
}

export default function TicketFieldsPanel({
  publicId,
  workflowName,
  fields,
  values,
  canEdit,
  disabled,
  onSaved,
}: {
  publicId: string;
  workflowName?: string | null;
  fields: TicketFieldDef[];
  values: TicketFieldValueItem[];
  canEdit: boolean;
  disabled?: boolean;
  onSaved: () => void;
}) {
  const valueById = useMemo(
    () => Object.fromEntries(values.map((v) => [v.field_id, v.value])),
    [values],
  );
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string | boolean>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!editing) return;
    setDraft(Object.fromEntries(fields.map((f) => [f.id, toDraftValue(f, valueById[f.id])])));
    setError(null);
  }, [editing, fields, valueById]);

  if (fields.length === 0) return null;

  const missingRequired = countMissingRequiredFields(fields, values);
  const requiredCount = fields.filter(isFieldRequired).length;
  const filledCount = fields.filter((f) => isFieldFilled(f, valueById[f.id])).length;

  const startEdit = () => {
    setDraft(Object.fromEntries(fields.map((f) => [f.id, toDraftValue(f, valueById[f.id])])));
    setError(null);
    setEditing(true);
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (saving) return;
    const changes: Record<string, unknown> = {};
    for (const f of fields) {
      const next = serializeDraftValue(f, draft[f.id] ?? "");
      const prev = valueById[f.id] ?? null;
      const normalizedPrev = f.field_type === "checkbox" ? prev === true : prev;
      if (next !== normalizedPrev) {
        changes[f.id] = next;
      }
    }
    if (Object.keys(changes).length === 0) {
      setEditing(false);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await api.put(`/api/lifecycle/tickets/${publicId}/fields`, { values: changes });
      setEditing(false);
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't save custom fields.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Panel
      title={workflowName ? `Workflow fields · ${workflowName}` : "Workflow fields"}
      data-tour="ticket-fields"
      className={missingRequired > 0 ? "border-warn/40" : undefined}
      aside={
        <div className="flex flex-wrap items-center gap-2">
          {missingRequired > 0 ? (
            <Badge variant="warn">
              {missingRequired} required missing
            </Badge>
          ) : requiredCount > 0 ? (
            <Badge variant="ok">All required filled</Badge>
          ) : (
            <Badge variant="neutral">
              {filledCount}/{fields.length} filled
            </Badge>
          )}
          {canEdit && !editing && (
            <Button
              variant={missingRequired > 0 ? "default" : "outline"}
              size="sm"
              disabled={disabled}
              onClick={startEdit}
            >
              <Pencil className="mr-1.5 size-3.5" aria-hidden />
              {missingRequired > 0 ? "Fill fields" : "Edit fields"}
            </Button>
          )}
        </div>
      }
    >
      {editing ? (
        <form onSubmit={save} className="flex flex-col gap-4">
          {error && (
            <Alert variant="danger" className="text-xs">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {fields.map((f) => {
              const val = draft[f.id] ?? (f.field_type === "checkbox" ? false : "");
              const hint = ruleHints(f);
              const required = isFieldRequired(f);
              const setVal = (next: string | boolean) => setDraft((d) => ({ ...d, [f.id]: next }));
              const fullWidth = f.field_type === "textarea";
              return (
                <div key={f.id} className={`flex flex-col gap-1.5 ${fullWidth ? "sm:col-span-2" : ""}`}>
                  {f.field_type === "checkbox" ? (
                    <label className="mt-1 flex items-center gap-2 text-sm">
                      <Checkbox checked={val === true} onCheckedChange={(on) => setVal(on === true)} />
                      <span className="font-medium">
                        {f.name}
                        {required && <span className="ml-0.5 text-warn">*</span>}
                      </span>
                    </label>
                  ) : (
                    <>
                      <label className="text-xs font-medium text-muted-foreground" htmlFor={`cf-${f.id}`}>
                        {f.name}
                        {required && <span className="ml-0.5 text-warn">*</span>}
                      </label>
                      {f.field_type === "textarea" ? (
                        <Textarea
                          id={`cf-${f.id}`}
                          rows={3}
                          value={String(val)}
                          onChange={(e) => setVal(e.target.value)}
                        />
                      ) : f.field_type === "select" ? (
                        <NativeSelect
                          id={`cf-${f.id}`}
                          value={String(val)}
                          onChange={(e) => setVal(e.target.value)}
                        >
                          <option value="">— Select —</option>
                          {f.options.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </NativeSelect>
                      ) : f.field_type === "number" ? (
                        <Input
                          id={`cf-${f.id}`}
                          type="number"
                          step="any"
                          value={String(val)}
                          onChange={(e) => setVal(e.target.value)}
                        />
                      ) : f.field_type === "date" ? (
                        <Input
                          id={`cf-${f.id}`}
                          type="date"
                          value={String(val)}
                          onChange={(e) => setVal(e.target.value)}
                        />
                      ) : f.field_type === "url" ? (
                        <Input
                          id={`cf-${f.id}`}
                          type="url"
                          placeholder="https://…"
                          value={String(val)}
                          onChange={(e) => setVal(e.target.value)}
                        />
                      ) : (
                        <Input
                          id={`cf-${f.id}`}
                          type="text"
                          placeholder={f.field_type === "user" ? "username (e.g. quang.nv)" : undefined}
                          value={String(val)}
                          onChange={(e) => setVal(e.target.value)}
                        />
                      )}
                    </>
                  )}
                  {hint && <span className="text-[11px] text-muted-foreground">{hint}</span>}
                </div>
              );
            })}
          </div>
          <div className="flex justify-end gap-2 border-t border-border pt-3">
            <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={saving}>
              {saving ? "Saving…" : "Save fields"}
            </Button>
          </div>
        </form>
      ) : (
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {fields.map((f) => {
            const val = valueById[f.id];
            const missing = isFieldRequired(f) && !isFieldFilled(f, val);
            const hint = ruleHints(f);
            return (
              <div
                key={f.id}
                className={`rounded-md border px-3 py-2 text-sm ${
                  missing ? "border-warn/40 bg-warn/5" : "border-border/70 bg-muted/25"
                } ${f.field_type === "textarea" ? "sm:col-span-2" : ""}`}
              >
                <dt className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                  <span className="truncate font-medium" title={f.name}>
                    {f.name}
                    {isFieldRequired(f) && <span className="ml-0.5 text-warn">*</span>}
                  </span>
                  {hint && <span className="shrink-0 text-[10px] opacity-80">{hint}</span>}
                </dt>
                <dd className="mt-1 min-w-0 text-foreground">{formatDisplay(f, val)}</dd>
              </div>
            );
          })}
        </dl>
      )}
    </Panel>
  );
}
