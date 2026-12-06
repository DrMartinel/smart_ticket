"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";

function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Keeps `children` mounted during its exit animation so elements fade/slide out smoothly
 * instead of vanishing abruptly when `show` flips to `false`.
 */
export function Presence({
  show,
  duration = 150,
  className,
  enterClassName = "motion-surface-in",
  exitClassName = "motion-surface-out",
  children,
}: {
  show: boolean;
  duration?: number;
  className?: string;
  enterClassName?: string;
  exitClassName?: string;
  children: ReactNode;
}) {
  const [mounted, setMounted] = useState(show);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  if (show && !mounted) {
    setMounted(true);
  }

  useEffect(() => {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }

    if (show) {
      setMounted(true);
      return;
    }

    if (!mounted) return;
    const wait = prefersReducedMotion() ? 0 : duration;
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      setMounted(false);
    }, wait);

    return () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [show, duration, mounted]);

  if (!mounted) return null;

  return (
    <div
      data-state={show ? "open" : "closed"}
      className={cn(show ? enterClassName : exitClassName, className)}
    >
      {children}
    </div>
  );
}

/**
 * Smoothly expands and collapses vertical content using GPU-friendly CSS Grid row transitions.
 * Put inner padding on a child inside `children` (not on the wrapper) so closed height reaches 0px.
 */
export function Collapse({
  open,
  mountOnOpen = false,
  className,
  innerClassName,
  children,
}: {
  open: boolean;
  mountOnOpen?: boolean;
  className?: string;
  innerClassName?: string;
  children: ReactNode;
}) {
  const [everOpened, setEverOpened] = useState(open);
  if (open && !everOpened) {
    setEverOpened(true);
  }

  const renderChildren = !mountOnOpen || everOpened;

  return (
    <div
      aria-hidden={!open}
      inert={!open ? true : undefined}
      data-state={open ? "open" : "closed"}
      className={cn(
        "grid transition-[grid-template-rows,opacity] duration-200 ease-out motion-reduce:transition-none",
        open ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0",
        className,
      )}
    >
      <div className={cn("min-h-0 overflow-hidden", innerClassName)}>
        {renderChildren ? children : null}
      </div>
    </div>
  );
}

/**
 * Accessible, smoothly animated disclosure replacing native `<details>` so expand and collapse
 * animate fluidly instead of snapping.
 */
export function Disclosure({
  summary,
  defaultOpen = false,
  showChevron = false,
  className,
  summaryClassName,
  bodyClassName,
  mountOnOpen = false,
  children,
}: {
  summary: ReactNode;
  defaultOpen?: boolean;
  showChevron?: boolean;
  className?: string;
  summaryClassName?: string;
  bodyClassName?: string;
  mountOnOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div data-state={open ? "open" : "closed"} className={className}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className={cn("cursor-pointer text-left", summaryClassName)}
      >
        {showChevron && (
          <ChevronRight
            aria-hidden
            className={cn(
              "size-4 shrink-0 text-muted-foreground transition-transform duration-200 ease-out",
              open && "rotate-90",
            )}
          />
        )}
        {summary}
      </button>
      <Collapse open={open} mountOnOpen={mountOnOpen}>
        <div className={bodyClassName}>{children}</div>
      </Collapse>
    </div>
  );
}
