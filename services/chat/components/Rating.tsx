"use client";

// Rate the help 1–5 with an optional comment (F3 · Rating 10-623). Changeable until the reopen
// window closes; a low score tells the team lead and never reopens the ticket.

import { useState } from "react";
import { ApiError, requesterApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { RatingOut } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export default function Rating({
  publicId,
  current,
  until,
  compact = false,
}: {
  publicId: string;
  current: RatingOut | null;
  until: string | null;
  compact?: boolean;
}) {
  const { t, locale } = useI18n();
  const [score, setScore] = useState(current?.score ?? 0);
  const [hovered, setHovered] = useState<number | null>(null);
  const [popStar, setPopStar] = useState<number | null>(null);
  const [comment, setComment] = useState(current?.comment_masked ?? "");
  const [saved, setSaved] = useState<RatingOut | null>(current);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const preview = hovered ?? score;

  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      setSaved(await requesterApi.rate(publicId, score, comment));
    } catch (err) {
      setError(
        err instanceof ApiError && err.code === "rating_window_closed"
          ? t("rating.closed")
          : t("rating.error"),
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-3">
      {!compact && <h2 className="font-medium">{t("ticket.rateHeading")}</h2>}
      <div
        role="radiogroup"
        aria-label={t("rating.label")}
        className="-ml-2 flex gap-0.5"
        onMouseLeave={() => setHovered(null)}
      >
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            role="radio"
            aria-checked={score === n}
            aria-label={t("rating.outOf5", { n })}
            onMouseEnter={() => setHovered(n)}
            onClick={() => {
              setScore(n);
              setPopStar(n);
            }}
            onAnimationEnd={() => setPopStar((p) => (p === n ? null : p))}
            className={`flex size-11 items-center justify-center rounded-md text-2xl leading-none transition-[color,background-color,transform] duration-150 hover:scale-110 hover:bg-muted active:scale-95 ${n <= preview ? "text-proposal" : "text-border-strong"} ${popStar === n ? "motion-star-pop" : ""}`}
          >
            {n <= preview ? "★" : "☆"}
          </button>
        ))}
      </div>
      <Input
        value={comment}
        onChange={(e) => setComment(e.target.value)}
        maxLength={2000}
        placeholder={t("rating.commentPlaceholder")}
        aria-label={t("rating.commentAria")}
        className="text-sm"
      />
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => void send()} disabled={busy || score === 0}>
          {busy ? t("rating.saving") : saved ? t("rating.update") : t("rating.send")}
        </Button>
        <span className="text-xs text-muted-foreground">
          {saved ? t("rating.saved") : ""}
          {until ? t("rating.until", { day: day(until, locale) }) : ""}
        </span>
      </div>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}

export function day(iso: string, locale: "en" | "vi" = "en"): string {
  return new Date(iso).toLocaleDateString(locale === "vi" ? "vi-VN" : "en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}
