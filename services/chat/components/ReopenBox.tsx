"use client";

// "Still not fixed": reopen within 7 days, else a new ticket linked to this one (UC-F3-04).

import Link from "next/link";
import { useState } from "react";
import { ApiError, requesterApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { ReopenOut } from "@/lib/types/generated";
import { day } from "./Rating";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";

export default function ReopenBox({
  publicId,
  until,
  onDone,
}: {
  publicId: string;
  until: string | null;
  onDone?: (result: ReopenOut) => void;
}) {
  const { t, locale } = useI18n();
  const [reason, setReason] = useState("");
  const [result, setResult] = useState<ReopenOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const late = until !== null && Date.parse(until) < Date.now();

  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      const done = await requesterApi.reopen(publicId, reason);
      setResult(done);
      onDone?.(done);
    } catch (err) {
      setError(
        err instanceof ApiError && err.code === "reason_required"
          ? t("reopen.reasonRequired")
          : t("reopen.error"),
      );
    } finally {
      setBusy(false);
    }
  };

  if (result) {
    return result.reopened ? (
      <p role="status" className="text-sm">{t("reopen.reopened")}</p>
    ) : (
      <p role="status" className="text-sm">
        {t("reopen.linkedPre")}{" "}
        <Link href={`/tickets/${result.new_ticket}`} className="num text-primary underline">
          {result.new_ticket}
        </Link>{" "}
        {t("reopen.linkedPost")}
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <p className="text-xs text-muted-foreground">
        {until && !late
          ? t("reopen.until", { day: day(until, locale) })
          : t("reopen.expired")}
      </p>
      <Textarea
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        maxLength={2000}
        placeholder={t("reopen.placeholder")}
        aria-label={t("reopen.aria")}
        className="min-h-[64px] text-sm"
      />
      <Button variant="outline" onClick={() => void send()} disabled={busy || !reason.trim()} className="self-start">
        {late ? t("reopen.openLinked") : t("reopen.reopenBtn")}
      </Button>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}
