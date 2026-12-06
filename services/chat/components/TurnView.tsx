"use client";

import { Card } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";

// The masking placeholders core-api writes in place of PII, e.g. [EMAIL_1].
export const PLACEHOLDER = /\[[A-Z]+(?:_[A-Z]+)*_\d+\]/;

export function Question({
  text,
  masked = false,
  at,
  ticket,
}: {
  text: string;
  masked?: boolean;
  at?: string;
  ticket?: string;
}) {
  const { t } = useI18n();
  return (
    <article className="motion-msg-user flex flex-col items-end gap-1.5">
      <Byline who={t("turn.you")} at={at} ticket={ticket} />
      <div className="ml-auto max-w-[92%] whitespace-pre-wrap break-words rounded-md bg-muted px-4 py-3 text-[15px] leading-6 sm:max-w-[85%]">
        {text}
      </div>
      {masked && (
        <p className="text-xs text-muted-foreground">
          {t("turn.maskedNote")}
        </p>
      )}
    </article>
  );
}

export function Reply({ children }: { children: React.ReactNode }) {
  const { t } = useI18n();
  return (
    <article className="motion-msg-reply flex flex-col gap-1.5">
      <Byline who={t("turn.assistant")} />
      <Card className="border-l-2 border-l-primary px-4 py-3.5 text-[15px] leading-6">{children}</Card>
    </article>
  );
}

function Byline({ who, at, ticket }: { who: string; at?: string; ticket?: string }) {
  return (
    <p className="flex items-baseline gap-2 text-xs text-muted-foreground">
      <span className="font-medium text-foreground">{who}</span>
      {at && <time dateTime={at}>{formatTime(at)}</time>}
      {ticket && <span className="num">{ticket}</span>}
    </p>
  );
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  const sameDay = date.toDateString() === new Date().toDateString();
  return sameDay
    ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function Working({ label, slow = false }: { label: string; slow?: boolean }) {
  const { t } = useI18n();
  return (
    <div role="status" className="flex flex-col gap-2">
      <p className="flex items-center gap-2 text-muted-foreground">
        <span>{label}</span>
        <span aria-hidden className="inline-flex items-center gap-1">
          <span className="motion-thinking-dot" />
          <span className="motion-thinking-dot" />
          <span className="motion-thinking-dot" />
        </span>
      </p>
      <span className="progress" aria-hidden />
      {slow && (
        <p className="motion-card-pop text-xs text-muted-foreground">
          {t("turn.slowNote")}
        </p>
      )}
    </div>
  );
}
