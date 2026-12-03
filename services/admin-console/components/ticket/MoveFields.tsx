"use client";

// The inputs for the fields a move needs.

import type { TicketField, TicketMove } from "@/lib/lifecycle";
import { ruleHints, TicketFieldInput } from "@/components/TicketFieldInput";
import type { MoveForm } from "@/components/ticket/useMoveForm";
import { Alert, AlertDescription } from "@/components/ui/alert";

export default function MoveFields({
  move,
  fields,
  form,
  canFill,
}: {
  move: TicketMove;
  fields: TicketField[];
  form: MoveForm;
  canFill: boolean;
}) {
  return (
    <>
      {fields.length > 0 && !canFill && (
        <Alert variant="warn" className="text-sm">
          <AlertDescription>Your account can&apos;t fill in these fields, and this move needs them. Ask someone on the team who can.</AlertDescription>
        </Alert>
      )}
      {fields.map((f) => {
        const needs = move.needs.filter((n) => n.field_id === f.id);
        return (
          <TicketFieldInput
            key={f.id}
            field={f}
            value={form.draft[f.id]}
            onChange={(next) => form.set(f.id, next)}
            required={needs.some((n) => n.rule === "required" || n.rule === "must_be_checked")}
            hint={ruleHints([...needs, ...f.rules.filter((r) => r.is_active)])}
            error={form.errors[f.id]}
            disabled={!canFill || form.saving}
          />
        );
      })}
      {form.error && (
        <Alert variant="danger" className="text-sm">
          <AlertDescription>{form.error}</AlertDescription>
        </Alert>
      )}
    </>
  );
}
