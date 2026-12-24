"use client";

// One item of a list, open in a panel on the right with the list still usable beside it.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Maximize2, X } from "lucide-react";
import Link from "next/link";
import { Dialog as DialogPrimitive } from "radix-ui";
import { useI18n } from "@/lib/i18n";

const ICON = "inline-flex size-9 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground";
// The width from which the panel leaves room for the list (Tailwind's xl).
const FITS = "(min-width: 1280px)";

/** The padding that keeps a list clear of the open panel. */
export const BESIDE_PANEL = "xl:pr-[calc(min(56vw,960px)-16px)]";

/** Whether the panel leaves room for the list; null until it is known. */
export function usePanelFits(): boolean | null {
  const [fits, setFits] = useState<boolean | null>(null);
  useEffect(() => {
    const media = window.matchMedia(FITS);
    const read = () => setFits(media.matches);
    read();
    media.addEventListener("change", read);
    return () => media.removeEventListener("change", read);
  }, []);
  return fits;
}

export function SidePanel({
  id,
  title,
  href,
  row,
  onClose,
  children,
}: {
  /** The open item, or null when the panel is closed. */
  id: string | null;
  title: (id: string) => string;
  /** The item's own page. */
  href: (id: string) => string;
  /** A selector for the item's link in the list, focused when the panel closes. */
  row: (id: string) => string;
  onClose: () => void;
  children: (id: string) => ReactNode;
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
            if (shown.current) document.querySelector<HTMLElement>(row(shown.current))?.focus();
          }}
          className="fixed inset-y-0 right-0 z-40 flex w-full xl:w-[min(56vw,960px)] flex-col border-l border-border bg-background shadow-float outline-none duration-200 ease-out data-[state=open]:animate-in data-[state=open]:slide-in-from-right data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:slide-out-to-right data-[state=closed]:fade-out-0 data-[state=closed]:duration-150"
        >
          <DialogPrimitive.Title className="sr-only">{displayId && title(displayId)}</DialogPrimitive.Title>
          <div className="flex shrink-0 justify-end gap-1 px-3 pt-3">
            {displayId && (
              <Link href={href(displayId)} aria-label={t("panel.openAsPage")} title={t("panel.openAsPage")} className={`${ICON} radiate transition-colors duration-150`}>
                <Maximize2 className="size-4" aria-hidden />
              </Link>
            )}
            <DialogPrimitive.Close aria-label={t("panel.close")} title={t("panel.close")} className={`${ICON} transition-colors duration-150`}>
              <X className="size-4" aria-hidden />
            </DialogPrimitive.Close>
          </div>
          <div className="flex-1 overflow-y-auto px-5 sm:px-6">
            {displayId && children(displayId)}
            <div className="h-8" aria-hidden />
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
