"use client";

// The last stage: what the resolving move needs, and a last message to the requester.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useDraft } from "@/lib/drafts";
import { type TicketLifecycle, type TicketMove, fieldsOf } from "@/lib/lifecycle";
import MoveEffects from "@/components/ticket/MoveEffects";
import MoveFields from "@/components/ticket/MoveFields";
import ReplyDraftControls from "@/components/ticket/ReplyDraftControls";
import { moveDraft, useMoveForm } from "@/components/ticket/useMoveForm";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import { Textarea } from "@/components/ui/textarea";

export default function ResolvePanel({
  publicId,
  lifecycle,
  move,
  canFill,
  canReply,
  warning,
  onBack,
  onHeld,
  onResolved,
  onOutdated,
}: {
  publicId: string;
  lifecycle: TicketLifecycle;
  move: TicketMove;
  canFill: boolean;
  canReply: boolean;
  // What to settle before resolving.
  warning?: ReactNode;
  onBack: () => void;
  onHeld: () => void;
  onResolved: (waiting: boolean) => void;
  onOutdated: () => void;
}) {
  const [fields] = useState(() => fieldsOf(move, lifecycle.fields, "all"));
  const form = useMoveForm(publicId, lifecycle, move, fields, onOutdated);
  const [message, setMessage] = useDraft(`${moveDraft(publicId, move)}message`, "");
  const [drafted, setDrafted] = useDraft<{ id: string; text: string } | null>(`${moveDraft(publicId, move)}drafted`, null);
  const unmet = move.needs.some((n) => !n.is_met);
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    formRef.current?.querySelector<HTMLElement>("input, textarea, select, button")?.focus();
  }, []);

  return (
    <Panel title="Finish this ticket" data-tour="ticket-resolve">
      <form
        ref={formRef}
        noValidate
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          void form.send(message, drafted?.id ?? null).then((sent) => {
            if (sent === "held") onHeld();
            else if (sent) onResolved(sent === "waiting");
          });
        }}
      >
        {warning}
        <MoveFields move={move} fields={fields} form={form} canFill={canFill} />
        <MoveEffects move={move} />
        {move.waits && (
          <p className="text-sm text-muted-foreground">
            This move has steps to finish first. Send the requester a message once it is done.
          </p>
        )}
        {canReply && !move.waits && (
          <label className="flex flex-col gap-1.5 text-sm font-medium">
            Message to the requester
            <Textarea rows={3} maxLength={10_000} value={message} disabled={form.saving} onChange={(e) => setMessage(e.target.value)} />
            <span className="text-xs font-normal text-muted-foreground">Optional. Leave it empty to add no message of your own.</span>
          </label>
        )}
        {canReply && !move.waits && (
          <ReplyDraftControls
            publicId={publicId}
            target="resolve"
            text={message}
            offered={drafted?.text ?? ""}
            disabled={form.saving}
            onDraft={(text, id) => {
              setMessage(text);
              setDrafted({ id, text });
            }}
          />
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={form.saving || (unmet && !canFill)}>
            {form.saving ? "Saving…" : "Resolve the ticket"}
          </Button>
          <Button type="button" variant="ghost" disabled={form.saving} onClick={onBack}>
            Back to work
          </Button>
        </div>
      </form>
    </Panel>
  );
}
