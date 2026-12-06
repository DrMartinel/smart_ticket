"use client";

// A ticket in a panel over the list.

import { useEffect, useRef, useState } from "react";
import { Maximize2, X } from "lucide-react";
import Link from "next/link";
import { Dialog as DialogPrimitive } from "radix-ui";
import TicketView from "@/components/ticket/TicketView";
import { useI18n } from "@/lib/i18n";

const ICON = "inline-flex size-9 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground";

export default function TicketPanel({
  id,
  moveTo,
  changes,
  onMoveShown,
  onClose,
  onChanged,
  onOpen,
}: {
  id: string | null;
  // The status to open the ticket's move form for.
  moveTo: string | null;
  // Changes when the ticket should be read again.
  changes: number;
  onMoveShown: () => void;
  onClose: () => void;
  onChanged: () => void;
  onOpen: (id: string) => void;
}) {
  const { t } = useI18n();
  const panel = useRef<HTMLDivElement>(null);
  const shown = useRef<string | null>(null);
  const [lastId, setLastId] = useState<string | null>(id);

  if (id !== null && id !== lastId) {
    setLastId(id);
  }
  const displayId = id ?? lastId;

  useEffect(() => {
    if (!id) return;
    shown.current = id;
    panel.current?.focus();
  }, [id]);

  return (
    <DialogPrimitive.Root open={id !== null} modal={false} onOpenChange={(open) => !open && onClose()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Content
          aria-describedby={undefined}
          onInteractOutside={(e) => e.preventDefault()}
          ref={panel}
          tabIndex={-1}
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            panel.current?.focus();
          }}
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            document.querySelector<HTMLElement>(`[data-ticket="${shown.current}"]`)?.focus();
          }}
          className="fixed inset-y-0 right-0 z-40 flex w-full xl:w-[min(56vw,960px)] flex-col border-l border-border bg-background shadow-float outline-none duration-200 ease-out data-[state=open]:animate-in data-[state=open]:slide-in-from-right data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:slide-out-to-right data-[state=closed]:fade-out-0 data-[state=closed]:duration-150"
        >
          <DialogPrimitive.Title className="sr-only">Ticket {displayId}</DialogPrimitive.Title>
          <div className="flex shrink-0 justify-end gap-1 px-3 pt-3">
            {displayId && (
              <Link href={`/tickets/${displayId}`} aria-label={t("panel.openAsPage")} title={t("panel.openAsPage")} className={`${ICON} radiate transition-colors duration-150`}>
                <Maximize2 className="size-4" aria-hidden />
              </Link>
            )}
            <DialogPrimitive.Close aria-label={t("panel.close")} title={t("panel.close")} className={`${ICON} transition-colors duration-150`}>
              <X className="size-4" aria-hidden />
            </DialogPrimitive.Close>
          </div>
          <div className="flex-1 overflow-y-auto px-5 sm:px-6">
            {displayId && <TicketView key={displayId} id={displayId} moveTo={moveTo} changes={changes} onMoveShown={onMoveShown} onChanged={onChanged} onOpen={onOpen} />}
            <div className="h-8" aria-hidden />
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
