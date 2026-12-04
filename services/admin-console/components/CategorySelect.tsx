"use client";

// A category select: the active categories by name, the current value when it is not among them, and
// why the list is missing when it couldn't be read (ADR-0049).

import type { ComponentProps } from "react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useCategories } from "@/lib/categories";

/** The reason the categories couldn't be read, with a retry. */
export function CategoryReadError({ error, onRetry }: { error: string; onRetry: () => void }) {
  return (
    <span role="alert" className="text-xs text-danger">
      {error}{" "}
      <button type="button" className="underline underline-offset-2" onClick={onRetry}>
        Try again
      </button>
    </span>
  );
}

export function CategorySelect({
  value,
  blank,
  onValueChange,
  disabled,
  ...trigger
}: Omit<ComponentProps<typeof SelectTrigger>, "children" | "value"> & {
  value: string | null | undefined;
  blank?: string;
  onValueChange: (value: string) => void;
}) {
  const { categories, error, retry } = useCategories();
  return (
    <>
      <Select value={value ?? ""} onValueChange={onValueChange} disabled={disabled}>
        <SelectTrigger {...trigger} aria-invalid={error ? true : trigger["aria-invalid"]}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {blank !== undefined && <SelectItem value="">{blank}</SelectItem>}
          {value && !categories.some((c) => c.slug === value) && <SelectItem value={value}>{value}</SelectItem>}
          {categories.map((c) => (
            <SelectItem key={c.slug} value={c.slug}>
              {c.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {error && <CategoryReadError error={error} onRetry={retry} />}
    </>
  );
}
