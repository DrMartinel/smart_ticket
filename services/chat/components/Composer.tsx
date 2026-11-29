"use client";

import { useEffect, useRef, useState } from "react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { SendHorizontal } from "lucide-react";

// Mirrors ChatAskIn.message in core-api (apps/chat/request_schema.py):
// shorter is a 422 there, so it is caught here first.
const MIN_CHARS = 10;
const MAX_CHARS = 10_000;

export default function Composer({
  onSend,
  disabled,
  autoFocus,
  minChars = MIN_CHARS,
  maxChars = MAX_CHARS,
  note,
}: {
  onSend: (text: string) => void;
  disabled?: boolean;
  autoFocus?: boolean;
  minChars?: number;
  maxChars?: number;
  /** A line above the text box saying what to include. */
  note?: string;
}) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  const trimmed = text.trim();
  const tooShort = trimmed.length > 0 && trimmed.length < minChars;
  const canSend = !disabled && trimmed.length >= minChars;

  // Grow with the text, up to a cap; scroll past that.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [text]);

  const send = () => {
    if (!canSend) return;
    onSend(trimmed);
    setText("");
  };

  return (
    <Card className="transition-[border-color,box-shadow] duration-200 hover:border-border-strong focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/20">
      <label htmlFor="composer" className="sr-only">
        Describe your problem
      </label>
      {note && (
        <p id="composer-note" className="px-3.5 pt-2.5 text-xs text-muted-foreground">
          {note}
        </p>
      )}
      <Textarea
        id="composer"
        ref={ref}
        rows={2}
        value={text}
        maxLength={maxChars}
        autoFocus={autoFocus}
        aria-describedby={note ? "composer-note" : undefined}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send();
          }
        }}
        placeholder="Describe the problem: what you tried, what happened, any error message."
        className="block max-h-[200px] min-h-[64px] resize-none rounded-none border-0 bg-transparent px-3.5 pt-3 text-[15px] leading-6 shadow-none transition-[height] duration-150 focus-visible:ring-0 md:text-[15px]"
      />
      <div className="flex items-center justify-between gap-3 border-t border-border px-3.5 py-2">
        <p className="text-xs text-muted-foreground transition-colors duration-150" aria-live="polite">
          {tooShort ? `Add a little more detail (${minChars}+ characters).` : (
            <>
              <span className="hidden sm:inline">Enter to send, Shift+Enter for a new line</span>
              <span className="sm:hidden">Describe it in a sentence or two</span>
            </>
          )}
        </p>
        <Button type="button" onClick={send} disabled={!canSend} className="group">
          <SendHorizontal aria-hidden className="transition-transform duration-150 group-hover:translate-x-0.5" /> Send
        </Button>
      </div>
    </Card>
  );
}
