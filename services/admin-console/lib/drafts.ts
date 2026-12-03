"use client";

// Text a person has typed but not sent, kept in memory only, so closing a ticket doesn't lose it.

import { useCallback, useState, type SetStateAction } from "react";
import { useAuth } from "@/lib/auth";

const drafts = new Map<string, { owner: string; value: unknown }>();

function warn(e: BeforeUnloadEvent) {
  e.preventDefault();
}

function changed() {
  if (drafts.size > 0) window.addEventListener("beforeunload", warn);
  else window.removeEventListener("beforeunload", warn);
}

/** Forgets every draft whose key starts with `prefix`. */
export function clearDrafts(prefix: string) {
  for (const key of [...drafts.keys()]) if (key.startsWith(prefix)) drafts.delete(key);
  changed();
}

/** Like `useState`, but the same person finds the value again under `key`; `empty` means no draft. */
export function useDraft<T>(key: string, empty: T): [T, (next: SetStateAction<T>) => void] {
  const owner = useAuth().user?.id ?? "";
  const [value, setValue] = useState<T>(() => {
    const saved = drafts.get(key);
    return saved && saved.owner === owner ? (saved.value as T) : empty;
  });
  const set = useCallback(
    (next: SetStateAction<T>) => {
      const saved = drafts.get(key);
      const before = saved && saved.owner === owner ? (saved.value as T) : empty;
      const after = typeof next === "function" ? (next as (prev: T) => T)(before) : next;
      if (JSON.stringify(after) === JSON.stringify(empty)) drafts.delete(key);
      else drafts.set(key, { owner, value: after });
      changed();
      setValue(after);
    },
    // The empty value is fixed for a key.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key, owner],
  );
  return [value, set];
}
