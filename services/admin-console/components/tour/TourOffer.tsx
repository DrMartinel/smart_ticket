"use client";

// Asks a person new to the console, once, whether they want the first guide, and in which language.

import { Button } from "@/components/ui/button";

export default function TourOffer({ onAnswer }: { onAnswer: (language: "vi" | "en" | null) => void }) {
  return (
    <section
      aria-label="Guide"
      className="fixed right-4 bottom-4 z-30 flex w-[min(360px,calc(100vw-2rem))] flex-col gap-3 rounded-md border border-border bg-card p-4 text-sm shadow-float"
    >
      <p>
        <span className="font-semibold">New here?</span> Take a short tour of the console. You can open it later under Guides.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => onAnswer("en")}>
          Start the tour
        </Button>
        <Button size="sm" variant="outline" lang="vi" onClick={() => onAnswer("vi")}>
          Bằng tiếng Việt
        </Button>
        <Button size="sm" variant="ghost" onClick={() => onAnswer(null)}>
          No thanks
        </Button>
      </div>
    </section>
  );
}
