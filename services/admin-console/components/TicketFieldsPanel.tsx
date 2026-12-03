"use client";

// A ticket's custom fields: their values, and a form to change them.

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { TicketField, TicketFieldValue } from "@/lib/lifecycle";
import { type FieldDraft, fromDraft, ruleHints, TicketFieldInput, toDraft } from "@/components/TicketFieldInput";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

function isRequired(field: TicketField): boolean {
  return field.rules.some((r) => r.is_active && (r.rule === "required" || r.rule === "must_be_checked"));
}

function Value({ field, value }: { field: TicketField; value: unknown }) {
  if (value === null || value === undefined || value === "") return <span className="text-muted-foreground">Not filled in</span>;
  if (field.field_type === "checkbox") return <Badge variant={value === true ? "ok" : "neutral"}>{value === true ? "Ticked" : "Not ticked"}</Badge>;
  if (field.field_type === "url" && typeof value === "string" && /^https?:\/\//i.test(value))
    return (
      <a href={value} target="_blank" rel="noreferrer" className="break-all text-primary underline">
        {value}
      </a>
    );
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
  fields: TicketField[];
  values: TicketFieldValue[];
  canEdit: boolean;
  disabled?: boolean;
  onSaved: () => void;
}) {
  const valueById = Object.fromEntries(values.map((v) => [v.field_id, v.value]));
  const [draft, setDraft] = useState<Record<string, FieldDraft> | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (saving || !draft) return;
    const changes: Record<string, unknown> = {};
    for (const f of fields) {
      const before = toDraft(f, valueById[f.id]);
      if (draft[f.id] !== before) changes[f.id] = fromDraft(f, draft[f.id]);
    }
    if (Object.keys(changes).length === 0) {
      setDraft(null);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await api.put(`/api/lifecycle/tickets/${publicId}/fields`, { values: changes });
      setDraft(null);
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't save. Try again.");
    } finally {
      setSaving(false);
    }
  };

  if (draft)
    return (
      <form onSubmit={save} className="flex flex-col gap-4">
        {error && (
          <Alert variant="danger" className="text-sm">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        {fields.map((f) => (
          <TicketFieldInput
            key={f.id}
            field={f}
            value={draft[f.id]}
            onChange={(next) => setDraft({ ...draft, [f.id]: next })}
            required={isRequired(f)}
            hint={ruleHints(f.rules.filter((r) => r.is_active))}
            disabled={saving}
          />
        ))}
        <div className="flex gap-2">
          <Button type="submit" size="sm" disabled={saving}>
            {saving ? "Saving…" : "Save"}
          </Button>
          <Button type="button" variant="ghost" size="sm" disabled={saving} onClick={() => setDraft(null)}>
            Cancel
          </Button>
        </div>
      </form>
    );

  return (
    <div className="flex flex-col gap-3">
      <dl className="flex flex-col gap-2.5 text-sm">
        {fields.map((f) => (
          <div key={f.id}>
            <dt className="text-xs text-muted-foreground">{f.name}</dt>
            <dd className="min-w-0">
              <Value field={f} value={valueById[f.id]} />
            </dd>
          </div>
        ))}
      </dl>
      {canEdit && (
        <Button
          variant="outline"
          size="sm"
          className="self-start"
          disabled={disabled}
          onClick={() => {
            setError(null);
            setDraft(Object.fromEntries(fields.map((f) => [f.id, toDraft(f, valueById[f.id])])));
          }}
        >
          Edit fields
        </Button>
      )}
    </div>
  );
}
