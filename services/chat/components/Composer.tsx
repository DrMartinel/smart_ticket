"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { SendHorizontal } from "lucide-react";

// Mirrors AgentTurnIn.message in core-api (apps/agent/request_schema.py):
// shorter is a 422 there, so it is caught here first.
const MIN_CHARS = 10;
const MAX_CHARS = 10_000;
const EXPANDED_MIN_HEIGHT = 76;
const MAX_TEXTAREA_HEIGHT = 200;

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
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [focused, setFocused] = useState(Boolean(autoFocus));
  const ref = useRef<HTMLTextAreaElement>(null);
  const trimmed = text.trim();
  const tooShort = trimmed.length > 0 && trimmed.length < minChars;
  const canSend = !disabled && trimmed.length >= minChars;
  const expanded = focused || text.length > 0;

  // Keep empty compact/expanded transitions pure CSS so height animates smoothly;
  // once there is text, auto-grow up to the cap and scroll past it.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (!expanded || text.length === 0) {
      el.style.height = "";
      return;
    }
    el.style.height = "auto";
    el.style.height = `${Math.min(Math.max(el.scrollHeight, EXPANDED_MIN_HEIGHT), MAX_TEXTAREA_HEIGHT)}px`;
  }, [text, expanded]);

  const send = (keepFocus = false) => {
    if (!canSend) return;
    onSend(trimmed);
    setText("");
    if (!keepFocus) {
      setFocused(false);
    }
  };

  return (
    <div
      onFocus={() => setFocused(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
          setFocused(false);
        }
      }}
      className={cn(
        "relative border bg-card/95 text-card-foreground shadow-float backdrop-blur-md transition-[border-color,box-shadow,border-radius] duration-200 ease-out",
        expanded
          ? "rounded-3xl border-ring/80 ring-2 ring-ring/15"
          : "rounded-[26px] border-border-strong/70 hover:border-border-strong",
      )}
    >
      <label htmlFor="composer" className="sr-only">
        {t("composer.srLabel")}
      </label>
      {note && (
        <div
          className={cn(
            "grid transition-[grid-template-rows,opacity] duration-200 ease-out",
            expanded ? "grid-rows-[1fr] opacity-100" : "pointer-events-none grid-rows-[0fr] opacity-0",
          )}
        >
          <div className="overflow-hidden">
            <p id="composer-note" className="px-5 pt-3 text-xs text-muted-foreground">
              {note}
            </p>
          </div>
        </div>
      )}
      <Textarea
        id="composer"
        ref={ref}
        rows={1}
        value={text}
        maxLength={maxChars}
        autoFocus={autoFocus}
        aria-describedby={note ? "composer-note" : undefined}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send(true);
          } else if (e.key === "Escape" && !text) {
            ref.current?.blur();
          }
        }}
        placeholder={
          expanded
            ? t("composer.placeholderExpanded")
            : t("composer.placeholderCompact")
        }
        className={cn(
          "block w-full resize-none rounded-none border-0 bg-transparent text-[15px] leading-6 shadow-none [field-sizing:fixed] transition-[height,padding] duration-200 ease-out focus-visible:ring-0 md:text-[15px]",
          expanded
            ? "h-[76px] max-h-[200px] min-h-[76px] overflow-y-auto px-5 pt-3.5 pb-2"
            : "h-[52px] max-h-[52px] min-h-[52px] overflow-hidden py-3.5 pl-5 pr-14 [@media(pointer:coarse)]:h-[56px] [@media(pointer:coarse)]:max-h-[56px] [@media(pointer:coarse)]:min-h-[56px] [@media(pointer:coarse)]:py-4",
        )}
      />
      <div
        className={cn(
          "grid transition-[grid-template-rows,opacity] duration-200 ease-out",
          expanded ? "grid-rows-[1fr] opacity-100" : "pointer-events-none grid-rows-[0fr] opacity-0",
        )}
        aria-hidden={!expanded}
      >
        <div className="overflow-hidden">
          <div className="flex min-h-12 items-center gap-3 px-5 pt-1 pb-2.5 pr-28 [@media(pointer:coarse)]:min-h-[56px]">
            <p className="text-xs text-muted-foreground transition-colors duration-150" aria-live="polite">
              {tooShort ? (
                t("composer.tooShort", { min: minChars })
              ) : (
                <>
                  <span className="hidden sm:inline">{t("composer.hintDesktop")}</span>
                  <span className="sm:hidden">{t("composer.hintMobile")}</span>
                </>
              )}
            </p>
          </div>
        </div>
      </div>
      <Button
        type="button"
        size={expanded ? "sm" : "icon"}
        onClick={() => send(false)}
        disabled={!canSend}
        aria-label={t("composer.send")}
        className={cn(
          "group absolute rounded-full transition-[right,bottom,padding,background-color,color,opacity,transform] duration-200 ease-out",
          expanded
            ? "right-2.5 bottom-2 h-8 px-3.5"
            : "right-2 bottom-2 size-9 [@media(pointer:coarse)]:right-1.5 [@media(pointer:coarse)]:bottom-1.5",
        )}
      >
        <SendHorizontal aria-hidden className="size-4 transition-transform duration-150 group-hover:translate-x-0.5" />
        {expanded && <span>{t("composer.send")}</span>}
      </Button>
    </div>
  );
}
