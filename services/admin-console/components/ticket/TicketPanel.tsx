"use client";

// A ticket in a panel over the list.

import { useEffect, useRef } from "react";
import { Maximize2, X } from "lucide-react";
import Link from "next/link";
import { Dialog as DialogPrimitive } from "radix-ui";
import TicketView from "@/components/ticket/TicketView";

const ICON = "inline-flex size-9 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground";

export default function TicketPanel({ id, onClose, onChanged, onOpen }: { id: string | null; onClose: () => void; onChanged: () => void; onOpen: (id: string) => void }) {
  const panel = useRef<HTMLDivElement>(null);
  const shown = useRef<string | null>(null);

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
          className="fixed inset-y-0 right-0 z-40 flex w-[min(600px,100vw)] flex-col border-l border-border bg-background shadow-float outline-none"
        >
          <DialogPrimitive.Title className="sr-only">Ticket {id}</DialogPrimitive.Title>
          <div className="flex shrink-0 justify-end gap-1 px-3 pt-3">
            {id && (
              <Link href={`/tickets/${id}`} aria-label="Open as a page" title="Open as a page" className={ICON}>
                <Maximize2 className="size-4" aria-hidden />
              </Link>
            )}
            <DialogPrimitive.Close aria-label="Close" title="Close" className={ICON}>
              <X className="size-4" aria-hidden />
            </DialogPrimitive.Close>
          </div>
          <div className="flex-1 overflow-y-auto px-5 pb-8 sm:px-6">
            {id && <TicketView key={id} id={id} onChanged={onChanged} onOpen={onOpen} />}
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
