"use client";

// The person's earlier assistant conversations in the sidebar, newest first: pick one to read it,
// carry on with it while it is still active, or select conversations to delete them.

import { useState, type CSSProperties } from "react";
import { Check, Trash2 } from "lucide-react";
import { ApiError } from "@/lib/api";
import type { AgentConversationSummaryOut } from "@/lib/types/generated";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Collapse } from "@/components/ui/motion";
import { cn } from "@/lib/utils";

function deleteErrorMessage(err: unknown): string {
  if (err instanceof ApiError && err.code === "turn_running") {
    return "Wait for the assistant to finish replying before deleting that conversation.";
  }
  return "Couldn't delete that right now. Try again in a moment.";
}

export default function ConversationHistory({
  history,
  error,
  currentId,
  onOpen,
  onDelete,
}: {
  history: AgentConversationSummaryOut[];
  error: boolean;
  currentId: string | null;
  onOpen: (id: string) => void;
  onDelete: (ids: string[]) => Promise<void>;
}) {
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [confirmIds, setConfirmIds] = useState<string[] | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  if (error) {
    return (
      <p role="alert" className="px-2 text-xs text-muted-foreground">
        I couldn&apos;t load your earlier conversations.
      </p>
    );
  }
  if (history.length === 0) return null;

  const visibleIds = history.map((c) => c.conversation_id);
  const activeSelected = visibleIds.filter((id) => selected.has(id));
  const allSelected = activeSelected.length === visibleIds.length && visibleIds.length > 0;

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAll = () => {
    setSelected(allSelected ? new Set() : new Set(visibleIds));
  };

  const exitSelect = () => {
    setSelecting(false);
    setSelected(new Set());
  };

  const askDelete = (ids: string[]) => {
    if (ids.length === 0) return;
    setDeleteError(null);
    setConfirmIds(ids);
  };

  const confirmDelete = async () => {
    if (!confirmIds || confirmIds.length === 0) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await onDelete(confirmIds);
      setConfirmIds(null);
      if (selecting) exitSelect();
    } catch (err) {
      setDeleteError(deleteErrorMessage(err));
    } finally {
      setDeleting(false);
    }
  };

  const pendingCount = confirmIds?.length ?? 0;

  return (
    <section aria-label="Recents" className="flex min-h-0 flex-1 flex-col gap-1.5">
      <div className="flex shrink-0 items-center justify-between gap-2 px-2">
        {selecting ? (
          <>
            <button
              type="button"
              onClick={toggleAll}
              className="text-xs font-medium text-primary transition-colors hover:underline"
            >
              {allSelected ? "Deselect all" : "Select all"}
            </button>
            <button
              type="button"
              onClick={exitSelect}
              className="text-xs text-muted-foreground transition-colors hover:text-foreground"
            >
              Cancel
            </button>
          </>
        ) : (
          <>
            <h2 className="eyebrow">Recents</h2>
            <button
              type="button"
              onClick={() => {
                setSelecting(true);
                setSelected(new Set());
              }}
              className="text-2xs font-medium text-muted-foreground transition-colors hover:text-foreground"
            >
              Select
            </button>
          </>
        )}
      </div>

      <Collapse open={selecting} className="shrink-0">
        <div className="flex items-center justify-between gap-2 rounded-md bg-muted/70 px-2.5 py-1.5">
          <span className="text-xs text-muted-foreground">
            {activeSelected.length === 0 ? "Pick conversations" : `${activeSelected.length} selected`}
          </span>
          <Button
            type="button"
            size="xs"
            variant="destructive"
            disabled={activeSelected.length === 0}
            onClick={() => askDelete(activeSelected)}
          >
            <Trash2 aria-hidden />
            Delete
          </Button>
        </div>
      </Collapse>

      <ul className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto">
        {history.map((c, idx) => {
          const isCurrent = c.conversation_id === currentId;
          const isSelected = selected.has(c.conversation_id);
          const title = c.first_message || "Conversation";

          if (selecting) {
            return (
              <li key={c.conversation_id}>
                <button
                  type="button"
                  role="checkbox"
                  aria-checked={isSelected}
                  onClick={() => toggle(c.conversation_id)}
                  className={cn(
                    "flex min-h-9 w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors duration-150",
                    isSelected ? "bg-primary-soft/70 text-foreground" : "text-foreground hover:bg-muted",
                  )}
                >
                  <span
                    aria-hidden
                    className={cn(
                      "flex size-4 shrink-0 items-center justify-center rounded-sm border transition-colors",
                      isSelected
                        ? "border-primary bg-primary text-primary-foreground"
                        : "border-border-strong bg-card",
                    )}
                  >
                    {isSelected && <Check className="size-3 stroke-[2.5]" />}
                  </span>
                  <span className="min-w-0 flex-1 truncate">{title}</span>
                  {c.state === "ended" && <Badge variant="neutral" className="shrink-0">Ended</Badge>}
                </button>
              </li>
            );
          }

          return (
            <li key={c.conversation_id} className="motion-stagger" style={{ "--stagger-i": idx } as CSSProperties}>
              <div
                className={cn(
                  "group flex min-h-9 w-full items-center gap-1 rounded-md transition-colors duration-150",
                  isCurrent ? "bg-primary-soft text-primary" : "text-foreground hover:bg-muted",
                )}
              >
                <button
                  type="button"
                  onClick={() => onOpen(c.conversation_id)}
                  aria-current={isCurrent ? "true" : undefined}
                  className="flex min-w-0 flex-1 items-center justify-between gap-2 py-1.5 pl-2 pr-1 text-left text-sm"
                >
                  <span className="min-w-0 flex-1 truncate">{title}</span>
                  {c.state === "ended" && <Badge variant="neutral" className="shrink-0">Ended</Badge>}
                </button>
                <button
                  type="button"
                  onClick={() => askDelete([c.conversation_id])}
                  aria-label={`Delete ${title}`}
                  title="Delete conversation"
                  className="mr-1 inline-flex size-7 shrink-0 items-center justify-center rounded text-muted-foreground opacity-0 transition-[opacity,color,background-color] duration-150 hover:bg-danger-soft hover:text-danger focus-visible:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100 [@media(pointer:coarse)]:opacity-100"
                >
                  <Trash2 aria-hidden className="size-3.5" />
                </button>
              </div>
            </li>
          );
        })}
      </ul>

      <Dialog open={confirmIds !== null} onOpenChange={(open) => !open && !deleting && setConfirmIds(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>
              {pendingCount === 1 ? "Delete conversation?" : `Delete ${pendingCount} conversations?`}
            </DialogTitle>
            <DialogDescription>
              {pendingCount === 1
                ? "This removes the conversation from your history. Any tickets already opened from it stay in My tickets."
                : `This removes the ${pendingCount} selected conversations from your history. Any tickets already opened from them stay in My tickets.`}
            </DialogDescription>
          </DialogHeader>
          {deleteError && (
            <p role="alert" className="text-sm text-danger">
              {deleteError}
            </p>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirmIds(null)} disabled={deleting}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={() => void confirmDelete()} disabled={deleting}>
              {deleting ? "Deleting…" : pendingCount === 1 ? "Delete" : `Delete ${pendingCount}`}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}
