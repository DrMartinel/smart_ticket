"use client";

// Short confirmations of an action, shown at the bottom of the screen and read out to screen readers.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { CheckCircle2, AlertTriangle, Info, X } from "lucide-react";
import { useOptionalLocale } from "@/lib/i18n";
import { translateNode, translateText } from "@/lib/phrases";
import { cn } from "@/lib/utils";

type Tone = "ok" | "danger" | "info";

interface Toast {
  id: number;
  tone: Tone;
  message: ReactNode;
  action?: { label: string; onClick: () => void };
  closing?: boolean;
}

interface ToastApi {
  success: (message: ReactNode, action?: Toast["action"]) => void;
  error: (message: ReactNode) => void;
  info: (message: ReactNode) => void;
}

const ToastContext = createContext<ToastApi>({ success: () => undefined, error: () => undefined, info: () => undefined });

const LIFETIME_MS: Record<Tone, number> = { ok: 4000, info: 5000, danger: 7000 };
const EXIT_MS = 150;

export function useToast(): ToastApi {
  return useContext(ToastContext);
}

export function Toaster({ children }: { children: ReactNode }) {
  const locale = useOptionalLocale();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);
  const timers = useRef<Map<number, ReturnType<typeof setTimeout>>>(new Map());

  useEffect(() => {
    const map = timers.current;
    return () => {
      map.forEach((timer) => clearTimeout(timer));
      map.clear();
    };
  }, []);

  const dismiss = useCallback((id: number) => {
    const existing = timers.current.get(id);
    if (existing !== undefined) {
      clearTimeout(existing);
      timers.current.delete(id);
    }

    const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setToasts((all) => all.filter((t) => t.id !== id));
      return;
    }

    setToasts((all) => all.map((t) => (t.id === id ? { ...t, closing: true } : t)));
    const removeTimer = setTimeout(() => {
      timers.current.delete(id);
      setToasts((all) => all.filter((t) => t.id !== id));
    }, EXIT_MS);
    timers.current.set(id, removeTimer);
  }, []);

  const push = useCallback(
    (tone: Tone, message: ReactNode, action?: Toast["action"]) => {
      const id = next.current++;
      setToasts((all) => [...all.slice(-2), { id, tone, message, action }]);
      const autoTimer = setTimeout(() => dismiss(id), LIFETIME_MS[tone]);
      timers.current.set(id, autoTimer);
    },
    [dismiss],
  );

  const api = useMemo<ToastApi>(
    () => ({
      success: (m, a) => push("ok", m, a),
      error: (m) => push("danger", m),
      info: (m) => push("info", m),
    }),
    [push],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-0 bottom-0 z-[60] flex flex-col items-center gap-2 p-4 sm:items-end sm:p-6"
      >
        {toasts.map((t) => {
          const Icon = t.tone === "ok" ? CheckCircle2 : t.tone === "danger" ? AlertTriangle : Info;
          return (
            <div
              key={t.id}
              role={t.tone === "danger" ? "alert" : "status"}
              className={cn(
                "pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-md border bg-popover px-4 py-3 text-sm text-popover-foreground shadow-float",
                t.closing ? "motion-toast-out" : "motion-toast-in",
                t.tone === "danger" ? "border-danger/30" : "border-border",
              )}
            >
              <Icon className={cn("mt-0.5 size-4 shrink-0", t.tone === "ok" ? "text-ok" : t.tone === "danger" ? "text-danger" : "text-info")} aria-hidden />
              <div className="min-w-0 flex-1">{translateNode(t.message, locale)}</div>
              {t.action && (
                <button
                  className="shrink-0 font-medium text-primary hover:underline"
                  onClick={() => {
                    t.action!.onClick();
                    dismiss(t.id);
                  }}
                >
                  {translateText(t.action.label, locale)}
                </button>
              )}
              <button aria-label={translateText("Dismiss", locale)} className="-mr-1 shrink-0 rounded text-muted-foreground hover:text-foreground" onClick={() => dismiss(t.id)}>
                <X className="size-4" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}
