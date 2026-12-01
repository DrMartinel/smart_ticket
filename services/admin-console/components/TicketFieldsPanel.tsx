"use client";

import { useEffect, useMemo, useState } from "react";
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
  if (value === null || value === undefined || value === "") {
    return <span className="text-muted-foreground">—</span>;
  }
  if (field.field_type === "checkbox") {
    return <Badge variant={value === true ? "ok" : "neutral"}>{value === true ? "Yes" : "No"}</Badge>;
  }
  if (field.field_type === "url" && typeof value === "string" && /^https?:\/\//i.test(value)) {
    return (
      <a href={value} target="_blank" rel="noreferrer" className="text-primary underline break-all">
        {value}
      </a>
    );
  }
  return <span className="whitespace-pre-wrap break-words">{String(value)}</span>;
}

export default function TicketFieldsPanel({
  publicId,
  fields,
  values,
  canEdit,
  disabled,
  onSaved,
}: {
  publicId: string;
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
      title="Fields"
      data-tour="ticket-fields"
      aside={
        canEdit && !editing ? (
          <Button variant="link" size="inline" disabled={disabled} onClick={startEdit}>
            Edit
          </Button>
        ) : undefined
      }
    >
      {editing ? (
        <form onSubmit={save} className="flex flex-col gap-3">
          {error && (
            <Alert variant="danger" className="text-xs">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
          {fields.map((f) => {
            const val = draft[f.id] ?? (f.field_type === "checkbox" ? false : "");
            const hint = ruleHints(f);
            const setVal = (next: string | boolean) => setDraft((d) => ({ ...d, [f.id]: next }));
            return (
              <div key={f.id} className="flex flex-col gap-1">
                {f.field_type === "checkbox" ? (
                  <label className="flex items-center gap-2 text-sm">
                    <Checkbox checked={val === true} onCheckedChange={(on) => setVal(on === true)} />
                    <span className="font-medium">{f.name}</span>
                  </label>
                ) : (
                  <>
                    <label className="text-xs font-medium text-muted-foreground" htmlFor={`cf-${f.id}`}>
                      {f.name}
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
                        <option value="">— Empty —</option>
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
          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={saving}>
              {saving ? "Saving…" : "Save fields"}
            </Button>
          </div>
        </form>
      ) : (
        <dl className="grid grid-cols-[116px_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm">
          {fields.map((f) => (
            <div key={f.id} className="contents">
              <dt className="truncate text-muted-foreground" title={f.name}>
                {f.name}
              </dt>
              <dd className="min-w-0">{formatDisplay(f, valueById[f.id])}</dd>
            </div>
          ))}
        </dl>
      )}
    </Panel>
  );
}
