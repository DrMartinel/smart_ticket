"use client";

// The tab a person keeps open in a second pane, and whether the page is wide enough to show it.

import { useCallback, useEffect, useState } from "react";

const KEY = "ticket.splitTab";
const MIN_WIDTH = 1240;

function stored(): string | null {
  try {
    return window.localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function useSplitTab() {
  const [element, ref] = useState<HTMLDivElement | null>(null);
  const [split, setSplitState] = useState<string | null>(null);
  const [wide, setWide] = useState(false);

  useEffect(() => {
    setSplitState(stored());
  }, []);

  useEffect(() => {
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWide(entry.contentRect.width >= MIN_WIDTH));
    observer.observe(element);
    return () => observer.disconnect();
  }, [element]);

  const setSplit = useCallback((tab: string | null) => {
    setSplitState(tab);
    try {
      if (tab) window.localStorage.setItem(KEY, tab);
      else window.localStorage.removeItem(KEY);
    } catch {
      // The split still holds for this visit.
    }
  }, []);

  return { ref, split, setSplit, wide };
}
