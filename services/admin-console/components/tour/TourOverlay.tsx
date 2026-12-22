"use client";

// Draws one step of a guide: a smoothly morphing spotlight cutout and a gliding card beside it.

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { FlaskConical, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { TourStep, Words } from "./types";

const PAD = 6;
const GAP = 12;
const MARGIN = 16;
const CARD_WIDTH = 376;
const FIND_FOR_MS = 4000;
const POLL_MS = 150;
const EXIT_MS = 180;
const GLIDE_EASE = "cubic-bezier(0.22, 1, 0.36, 1)";

const CHROME = {
  back: { vi: "Quay lại", en: "Back" },
  next: { vi: "Tiếp", en: "Next" },
  openSample: { vi: "Mở mục mẫu", en: "Open sample" },
  finish: { vi: "Xong", en: "Finish" },
  skip: { vi: "Bỏ qua hướng dẫn", en: "Skip guide" },
  sampleBadge: { vi: "Dữ liệu mẫu", en: "Sample data" },
  sampleHint: {
    vi: "Mọi thao tác trong hướng dẫn chỉ mô phỏng và không làm thay đổi dữ liệu thật.",
    en: "Actions during this guide are simulated and never change real data.",
  },
  missing: {
    vi: "Mục này không hiện trên trang lúc này (có thể vai trò của bạn không thấy nó). Bấm Tiếp để đi tiếp.",
    en: "This isn't on the page right now (your role may not show it). Press Next to go on.",
  },
};

interface Props {
  step: TourStep;
  index: number;
  count: number;
  language: "vi" | "en";
  pathname: string;
  sandbox?: boolean;
  onBack: () => void;
  onNext: () => void;
  onOpenSample?: () => void;
  onClose: () => void;
}

interface Box {
  top: number;
  left: number;
  width: number;
  height: number;
}

interface Point {
  top: number;
  left: number;
}

function boxOf(el: Element): Box {
  const r = el.getBoundingClientRect();
  return { top: r.top - PAD, left: r.left - PAD, width: r.width + PAD * 2, height: r.height + PAD * 2 };
}

/** The element a step points at: the first visible match, outside the guide itself. */
function findTarget(step: TourStep): Element | null {
  if (!step.target) return null;
  for (const el of document.querySelectorAll(step.target)) {
    if (el.closest("[data-tour-overlay]") || el.getClientRects().length === 0) continue;
    if (step.text && !el.textContent?.includes(step.text)) continue;
    return step.closest ? el.closest(step.closest) ?? el : el;
  }
  return null;
}

function clamp(value: number, low: number, high: number) {
  return Math.max(low, Math.min(value, Math.max(low, high)));
}

/** Where the card goes beside `box`, kept inside the window. */
function placeCard(box: Box, card: { width: number; height: number }, side: TourStep["side"]): Point {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const fits = {
    right: box.left + box.width + GAP + card.width <= vw - MARGIN,
    left: box.left - GAP - card.width >= MARGIN,
    bottom: box.top + box.height + GAP + card.height <= vh - MARGIN,
    top: box.top - GAP - card.height >= MARGIN,
  };
  const order: NonNullable<TourStep["side"]>[] = [side ?? "bottom", "bottom", "right", "top", "left"];
  const chosen = order.find((s) => fits[s]);
  let top: number;
  let left: number;
  switch (chosen) {
    case "right":
      left = box.left + box.width + GAP;
      top = box.top;
      break;
    case "left":
      left = box.left - GAP - card.width;
      top = box.top;
      break;
    case "top":
      top = box.top - GAP - card.height;
      left = box.left;
      break;
    case "bottom":
      top = box.top + box.height + GAP;
      left = box.left;
      break;
    default:
      // Nothing beside it fits (a tall or wide target): lay the card over its lower right.
      top = vh - card.height - MARGIN;
      left = vw - card.width - MARGIN;
  }
  return {
    top: clamp(top, MARGIN, vh - card.height - MARGIN),
    left: clamp(left, MARGIN, vw - card.width - MARGIN),
  };
}

function placeCentred(card: { width: number; height: number }): Point {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  return {
    top: clamp((vh - card.height) / 2, MARGIN, vh - card.height - MARGIN),
    left: clamp((vw - card.width) / 2, MARGIN, vw - card.width - MARGIN),
  };
}

function placeCorner(card: { width: number; height: number }): Point {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  return {
    top: clamp(vh - card.height - MARGIN, MARGIN, vh - card.height - MARGIN),
    left: clamp(vw - card.width - MARGIN, MARGIN, vw - card.width - MARGIN),
  };
}

export default function TourOverlay({
  step,
  index,
  count,
  language,
  pathname,
  sandbox = false,
  onBack,
  onNext,
  onOpenSample,
  onClose,
}: Props) {
  const say = (w: Words) => w[language];
  const onPage = !step.path || new RegExp(step.path).test(pathname);
  const needsSample = !onPage && Boolean(onOpenSample);
  const last = index + 1 >= count;
  const centred = !step.target;

  const [mounted, setMounted] = useState(false);
  const [entered, setEntered] = useState(false);
  const [closing, setClosing] = useState(false);
  const [element, setElement] = useState<Element | null>(null);
  const [gaveUp, setGaveUp] = useState(false);
  const [box, setBox] = useState<Box | null>(null);
  const [cardPos, setCardPos] = useState<Point | null>(null);
  const [glideReady, setGlideReady] = useState(false);
  const [scrolling, setScrolling] = useState(false);
  const [viewportTick, setViewportTick] = useState(0);

  const cardRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const scrollTimerRef = useRef<number | null>(null);
  const prevIndexRef = useRef(index);
  const direction = index < prevIndexRef.current ? -1 : 1;

  useEffect(() => {
    prevIndexRef.current = index;
  }, [index]);

  useEffect(() => {
    setMounted(true);
    let raf2 = 0;
    const raf1 = window.requestAnimationFrame(() => {
      raf2 = window.requestAnimationFrame(() => setEntered(true));
    });
    return () => {
      window.cancelAnimationFrame(raf1);
      window.cancelAnimationFrame(raf2);
      if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
      if (scrollTimerRef.current !== null) window.clearTimeout(scrollTimerRef.current);
    };
  }, []);

  useEffect(() => {
    const onResize = () => setViewportTick((t) => t + 1);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // Locate target element without clearing the previous spotlight prematurely so it morphs smoothly.
  useEffect(() => {
    setGaveUp(false);
    if (!step.target || !onPage) {
      setElement(null);
      return;
    }
    const started = Date.now();
    let scrolled = false;
    const find = () => {
      const found = findTarget(step);
      if (found) {
        setElement(found);
        if (!scrolled) {
          scrolled = true;
          const tall = found.getBoundingClientRect().height > window.innerHeight * 0.6;
          found.scrollIntoView({ behavior: "smooth", block: tall ? "start" : "center", inline: "nearest" });
        }
        return true;
      }
      if (Date.now() - started > FIND_FOR_MS) {
        setElement(null);
        setGaveUp(true);
        return true;
      }
      return false;
    };
    if (find()) return;
    const timer = window.setInterval(() => find() && window.clearInterval(timer), POLL_MS);
    return () => window.clearInterval(timer);
  }, [step, onPage]);

  // Track target bounding box across scroll, resize, and layout shifts.
  useEffect(() => {
    if (!element) return;
    const measure = () => {
      if (!element.isConnected) {
        const again = findTarget(step);
        if (again && again !== element) setElement(again);
        return;
      }
      setBox(boxOf(element));
    };
    const onScroll = () => {
      setScrolling(true);
      if (scrollTimerRef.current !== null) window.clearTimeout(scrollTimerRef.current);
      scrollTimerRef.current = window.setTimeout(() => setScrolling(false), 140);
      measure();
    };
    measure();
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", measure);
    const timer = window.setInterval(measure, 300);
    return () => {
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", measure);
      window.clearInterval(timer);
    };
  }, [element, step]);

  const showSpotlight = Boolean(step.target && onPage && !gaveUp && element && box);

  // Unified pixel positioning so the card glides smoothly across centred, spotlight, and corner states.
  useLayoutEffect(() => {
    const card = cardRef.current;
    if (!card) return;
    const size = { width: card.offsetWidth, height: card.offsetHeight };
    const nextPos = centred ? placeCentred(size) : showSpotlight && box ? placeCard(box, size, step.side) : placeCorner(size);
    setCardPos(nextPos);
    if (!glideReady) {
      const id = window.requestAnimationFrame(() => setGlideReady(true));
      return () => window.cancelAnimationFrame(id);
    }
  }, [box, showSpotlight, centred, step.side, step.title, step.body, onPage, gaveUp, mounted, viewportTick, glideReady]);

  const handleClose = useCallback(() => {
    if (closing) return;
    setClosing(true);
    closeTimerRef.current = window.setTimeout(() => {
      onClose();
    }, EXIT_MS);
  }, [closing, onClose]);

  const primaryAction = useCallback(() => {
    if (closing) return;
    if (needsSample && onOpenSample) onOpenSample();
    else if (last) handleClose();
    else onNext();
  }, [closing, needsSample, onOpenSample, last, handleClose, onNext]);

  // The guide steps aside while a dialog of the page is open.
  const [inDialog, setInDialog] = useState(false);
  useEffect(() => {
    const look = () => setInDialog(document.querySelector('[data-slot="dialog-content"][data-state="open"]') !== null);
    look();
    const watch = new MutationObserver(look);
    watch.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-state"] });
    return () => watch.disconnect();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (inDialog || e.defaultPrevented) return;
      const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, select, [contenteditable]");
      if (e.key === "Escape") handleClose();
      else if (typing) return;
      else if (e.key === "ArrowRight") primaryAction();
      else if (e.key === "ArrowLeft" && index > 0 && !closing) onBack();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [handleClose, primaryAction, onBack, index, closing, inDialog]);

  if (!mounted) return null;

  const visible = entered && !closing && !inDialog;
  const progressPct = Math.min(100, Math.max(0, ((index + 1) / Math.max(1, count)) * 100));
  const moveDuration = scrolling ? "80ms" : "320ms";

  return createPortal(
    <div className="pointer-events-none fixed inset-0 z-[60]" data-tour-overlay>
      {/* Full-screen dim backdrop for centred steps (fades smoothly into/out of spotlight) */}
      <div
        aria-hidden
        className="absolute inset-0 bg-black/60 transition-opacity duration-250 ease-out"
        style={{ opacity: visible && centred ? 1 : 0 }}
      />

      {/* Morphing spotlight cutout */}
      {box && (
        <div
          aria-hidden
          className={`absolute rounded-lg ring-2 ring-primary ${showSpotlight && visible ? "tour-spotlight" : ""}`}
          style={{
            top: box.top,
            left: box.left,
            width: box.width,
            height: box.height,
            opacity: visible && showSpotlight ? 1 : 0,
            boxShadow: "0 0 0 9999px rgb(0 0 0 / 0.6)",
            transition: `top ${moveDuration} ${GLIDE_EASE}, left ${moveDuration} ${GLIDE_EASE}, width ${moveDuration} ${GLIDE_EASE}, height ${moveDuration} ${GLIDE_EASE}, opacity 240ms ease-out`,
          }}
        />
      )}

      {/* Outer position wrapper: GPU-accelerated glide between steps */}
      <div
        ref={cardRef}
        role="dialog"
        aria-modal="false"
        aria-labelledby="tour-title"
        className={`fixed top-0 left-0 will-change-transform ${inDialog ? "pointer-events-none invisible" : "pointer-events-auto"}`}
        style={{
          width: `min(${CARD_WIDTH}px, calc(100vw - ${MARGIN * 2}px))`,
          transform: cardPos ? `translate3d(${cardPos.left}px, ${cardPos.top}px, 0)` : "translate3d(-9999px, -9999px, 0)",
          transition: glideReady ? `transform ${moveDuration} ${GLIDE_EASE}` : "none",
        }}
      >
        {/* Inner visual card: smooth enter/exit scale & opacity */}
        <div
          className="overflow-hidden rounded-lg border bg-popover text-popover-foreground shadow-lg"
          style={{
            opacity: visible && cardPos ? 1 : 0,
            transform: visible && cardPos ? "scale(1) translateY(0)" : "scale(0.96) translateY(8px)",
            transition: `opacity ${closing ? EXIT_MS : 240}ms ease-out, transform ${closing ? EXIT_MS : 280}ms ${GLIDE_EASE}`,
          }}
        >
          {/* Animated progress track */}
          <div className="h-0.5 w-full bg-muted" aria-hidden>
            <div
              className="h-full bg-primary transition-[width] duration-300 ease-out"
              style={{ width: `${progressPct}%` }}
            />
          </div>

          <div className="p-5">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2">
                <p className="font-mono text-xs text-muted-foreground tabular-nums">
                  {index + 1} / {count}
                </p>
                {sandbox && (
                  <span
                    title={say(CHROME.sampleHint)}
                    className="inline-flex items-center gap-1 rounded-full bg-info-soft px-2 py-0.5 text-[11px] font-medium text-info"
                  >
                    <FlaskConical className="size-3" aria-hidden />
                    {say(CHROME.sampleBadge)}
                  </span>
                )}
              </div>
              <button
                onClick={handleClose}
                className="-mr-1 -mt-1 rounded p-1 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
                aria-label={say(CHROME.skip)}
              >
                <X className="size-4" />
              </button>
            </div>

            {/* Directional step content transition */}
            <div key={index} className={direction < 0 ? "tour-step-prev" : "tour-step-next"}>
              <h2 id="tour-title" className="mt-1.5 text-base font-semibold">
                {say(step.title)}
              </h2>
              <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-muted-foreground">{say(step.body)}</p>
              {!onPage && step.wait && (
                <p className="mt-3 rounded-md bg-info-soft px-3 py-2 text-sm text-info">{say(step.wait)}</p>
              )}
              {onPage && gaveUp && (
                <p className="mt-3 rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">{say(CHROME.missing)}</p>
              )}
              {sandbox && index === 0 && (
                <p className="mt-3 text-[11px] text-muted-foreground">{say(CHROME.sampleHint)}</p>
              )}
            </div>

            <div className="mt-4 flex items-center justify-between gap-2">
              <Button variant="ghost" size="sm" onClick={handleClose} disabled={closing}>
                {say(CHROME.skip)}
              </Button>
              <div className="flex gap-2">
                {index > 0 && (
                  <Button variant="outline" size="sm" onClick={onBack} disabled={closing}>
                    {say(CHROME.back)}
                  </Button>
                )}
                <Button size="sm" onClick={primaryAction} disabled={closing} autoFocus>
                  {needsSample ? say(CHROME.openSample) : last ? say(CHROME.finish) : say(CHROME.next)}
                </Button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
