"use client";

// Asks before an action that can't be undone; the confirm button says exactly what will happen.

import { useState, type ReactNode } from "react";
import Modal from "@/components/Modal";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/lib/i18n";

export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  destructive = false,
  confirmDisabled = false,
  onConfirm,
  onClose,
}: {
  open: boolean;
  title: string;
  children?: ReactNode;
  confirmLabel: string;
  destructive?: boolean;
  /** Something the dialog asks for is still missing. */
  confirmDisabled?: boolean;
  /** Answers false to keep the dialog open, for a refusal it shows. */
  onConfirm: () => Promise<unknown> | void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      if ((await onConfirm()) !== false) onClose();
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      size="sm"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={busy}>
            {t("confirm.cancel")}
          </Button>
          <Button variant={destructive ? "destructive" : "default"} onClick={() => void run()} disabled={busy || confirmDisabled}>
            {busy ? t("confirm.working") : confirmLabel}
          </Button>
        </>
      }
    >
      <div className="text-sm text-muted-foreground">{children}</div>
    </Modal>
  );
}
