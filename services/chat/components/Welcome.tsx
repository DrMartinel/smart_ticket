"use client";

import type { CSSProperties } from "react";
import { ArrowRight } from "lucide-react";
import { useI18n } from "@/lib/i18n";

const SUGGESTION_KEYS = [
  "welcome.s1",
  "welcome.s2",
  "welcome.s3",
  "welcome.s4",
  "welcome.s5",
  "welcome.s6",
] as const;

function WelcomeEmblem() {
  return (
    <span
      aria-hidden="true"
      className="motion-welcome-float mb-4 inline-flex size-11 items-center justify-center rounded-lg border border-primary/20 bg-primary-soft text-primary"
    >
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
        <path
          d="M4.5 6.75A2.25 2.25 0 0 1 6.75 4.5h10.5A2.25 2.25 0 0 1 19.5 6.75v7.5a2.25 2.25 0 0 1-2.25 2.25H10.5L6 20v-3.5h-.75A2.25 2.25 0 0 1 3 14.25v-7.5Z"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M12 7.5L13.1 10.1L15.7 11.2L13.1 12.3L12 14.9L10.9 12.3L8.3 11.2L10.9 10.1Z"
          fill="var(--proposal)"
          className="motion-welcome-sparkle"
        />
      </svg>
    </span>
  );
}

export default function Welcome({ name, onPick }: { name: string; onPick: (text: string) => void }) {
  const { t } = useI18n();
  return (
    <section className="motion-page pt-6 sm:pt-12">
      <WelcomeEmblem />
      <p className="eyebrow">{t("welcome.signedInAs", { name })}</p>
      <h1 className="mt-2 font-display text-title font-semibold tracking-tight sm:text-display">{t("welcome.heading")}</h1>
      <p className="mt-2 max-w-xl text-[15px] leading-6 text-muted-foreground">
        {t("welcome.desc")}
      </p>

      <h2 className="eyebrow mt-8">{t("welcome.commonRequests")}</h2>
      <ul className="mt-2 divide-y divide-border overflow-hidden rounded-md border border-border bg-card">
        {SUGGESTION_KEYS.map((key, idx) => {
          const s = t(key);
          return (
            <li
              key={key}
              className="motion-stagger"
              style={{ "--stagger-i": idx } as CSSProperties}
            >
              <button
                onClick={() => onPick(s)}
                className="group flex min-h-11 w-full items-center justify-between gap-4 px-4 py-3 text-left text-[15px] leading-6 transition-[background-color,color,padding-left] duration-150 hover:bg-muted/70 hover:pl-5 hover:text-primary active:bg-muted"
              >
                <span>{s}</span>
                <ArrowRight
                  aria-hidden
                  className="size-4 shrink-0 text-muted-foreground transition-transform duration-150 group-hover:translate-x-1 group-hover:text-primary"
                />
              </button>
            </li>
          );
        })}
      </ul>

      <p className="mt-6 text-xs leading-5 text-muted-foreground">
        {t("welcome.privacyNote")}
      </p>
    </section>
  );
}
