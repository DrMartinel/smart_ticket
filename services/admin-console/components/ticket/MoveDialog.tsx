"use client";

// The popup for a move that needs fields filled in, or a question for the requester.

import { useRef, useState } from "react";
import { ArrowRight } from "lucide-react";
import { useDraft } from "@/lib/drafts";
import { type TicketLifecycle, type TicketMove, WAITING_ON_REQUESTER, fieldsOf } from "@/lib/lifecycle";
import MoveEffects from "@/components/ticket/MoveEffects";
import MoveFields from "@/components/ticket/MoveFields";
import { moveDraft, useMoveForm } from "@/components/ticket/useMoveForm";
import StatusChip from "@/components/StatusChip";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";

export default function MoveDialog({
  publicId,
  lifecycle,
  move,
  canFill,
  canReply,
  onClose,
  onHeld,
  onMoved,
  onOutdated,
}: {
  publicId: string;
  lifecycle: TicketLifecycle;
  move: TicketMove;
  canFill: boolean;
  canReply: boolean;
  onClose: () => void;
  onHeld: () => void;
  onMoved: (waiting: boolean) => void;
  onOutdated: () => void;
}) {
  // The fields asked for when the popup opened.
  const [fields] = useState(() => fieldsOf(move, lifecycle.fields, "unmet"));
  const form = useMoveForm(publicId, lifecycle, move, fields, onOutdated);
  const [question, setQuestion] = useDraft(`${moveDraft(publicId, move)}question`, "");
  const [questionError, setQuestionError] = useState<string | null>(null);
  const [asked, setAsked] = useState(false);
  const questionBox = useRef<HTMLTextAreaElement>(null);
  const asks = canReply && !move.waits && move.status.key === WAITING_ON_REQUESTER;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (asks && !asked && !question.trim()) {
      setQuestionError("Write your question to go on.");
      questionBox.current?.focus();
      return;
    }
    const sent = await form.send(asked ? "" : question);
    if (sent === "held") onHeld();
    else if (sent) onMoved(sent === "waiting");
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !form.saving && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogTitle>Move to {move.status.name}</DialogTitle>
        <DialogDescription className="flex flex-wrap items-center gap-2">
          <StatusChip name={lifecycle.workflow_status?.name ?? "Now"} color={lifecycle.workflow_status?.color} />
          <ArrowRight className="size-4" aria-label="to" />
          <StatusChip name={move.status.name} color={move.status.color} />
        </DialogDescription>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          {asks && (
            <label className="flex flex-col gap-1.5 text-sm font-medium">
              Your question to the requester
              <Textarea
                ref={questionBox}
                rows={4}
                maxLength={10_000}
                value={question}
                disabled={form.saving || asked}
                aria-invalid={questionError ? true : undefined}
                onChange={(e) => {
                  setQuestion(e.target.value);
                  setQuestionError(null);
                }}
              />
              <span className={`text-xs font-normal ${questionError ? "text-danger" : "text-muted-foreground"}`}>
                {questionError ?? "They will see this as your reply. The clock pauses until they answer."}
              </span>
            </label>
          )}
          {asks && (
            <label className="flex items-center gap-2 text-sm">
              <Checkbox
                checked={asked}
                onCheckedChange={(on) => {
                  setAsked(on === true);
                  setQuestionError(null);
                }}
              />
              My question is already in a reply they can read
            </label>
          )}
          <MoveFields move={move} fields={fields} form={form} canFill={canFill} />
          <MoveEffects move={move} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={form.saving || (fields.length > 0 && !canFill)}>
              {form.saving ? "Saving…" : "Save and move"}
            </Button>
            <Button type="button" variant="ghost" disabled={form.saving} onClick={onClose}>
              Cancel
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
