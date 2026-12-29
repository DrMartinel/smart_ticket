"use client";

// The ticket tags every tag picker offers, read from core-api (ADR-0049).

import { useEffect, useState } from "react";
import { ApiError, api } from "./api";
import type { CategoryEvalRunOut, CategoryOut } from "./types/generated";

export type TagOut = CategoryOut;

let loading: Promise<TagOut[]> | null = null;

/** Every tag, read once per page load. */
export function loadTags(): Promise<TagOut[]> {
  if (!loading) {
    const request: Promise<TagOut[]> = api.get<TagOut[]>("/api/tags").catch((e: unknown) => {
      if (loading === request) loading = null;
      throw e;
    });
    loading = request;
  }
  return loading;
}

/** Drops the cached list, so the next read sees an edit. */
export function forgetTags(): void {
  loading = null;
}

export interface TagsState {
  tags: TagOut[];
  error: string | null;
  retry: () => void;
}

/** The active tags in display order, and why they couldn't be read when they couldn't. */
export function useTags(): TagsState {
  const [tags, setTags] = useState<TagOut[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    loadTags()
      .then((all) => {
        if (!alive) return;
        setTags(all.filter((t) => t.is_active));
        setError(null);
      })
      .catch((e: unknown) => {
        if (!alive) return;
        setError(
          e instanceof ApiError && e.code === "permission_missing"
            ? "You don't have permission to read the tags."
            : "Couldn't load the tags.",
        );
      });
    return () => {
      alive = false;
    };
  }, [attempt]);
  return { tags, error, retry: () => setAttempt((n) => n + 1) };
}

// Backwards-compatible aliases.
export const loadCategories = loadTags;
export const forgetCategories = forgetTags;
export function useCategories() {
  const { tags, error, retry } = useTags();
  return { categories: tags, error, retry };
}

/** Whether a run was scored on made-up tickets, in part or in full. */
export function isMadeUp(run: CategoryEvalRunOut): boolean {
  return Number(run.dataset_counts?.synthetic_seeds ?? 0) > 0 || run.dataset_counts?.dataset_source === "synthetic_only";
}
