"use client";

// Tag selector supporting both single-select and multi-select (up to 3 tags with primary indicator).

import { Star, X } from "lucide-react";
import type { ComponentProps } from "react";
import { Badge } from "@/components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useTags } from "@/lib/tags";
import { cn } from "@/lib/utils";

/** The reason the tags couldn't be read, with a retry. */
export function TagReadError({ error, onRetry }: { error: string; onRetry: () => void }) {
  return (
    <span role="alert" className="text-xs text-danger">
      {error}{" "}
      <button type="button" className="underline underline-offset-2" onClick={onRetry}>
        Try again
      </button>
    </span>
  );
}

type TriggerProps = Omit<ComponentProps<typeof SelectTrigger>, "children" | "value">;

interface SingleTagSelectProps extends TriggerProps {
  multiple?: false;
  value: string | null | undefined;
  blank?: string;
  onValueChange: (value: string) => void;
}

interface MultiTagSelectProps extends TriggerProps {
  multiple: true;
  values: string[];
  onValuesChange: (values: string[]) => void;
  maxTags?: number;
  placeholder?: string;
}

export type TagSelectProps = SingleTagSelectProps | MultiTagSelectProps;

export function TagSelect(props: TagSelectProps) {
  const { tags, error, retry } = useTags();
  const labelFor = (slug: string) => tags.find((t) => t.slug === slug)?.name ?? slug;

  if (props.multiple) {
    const {
      multiple: _multiple,
      values,
      onValuesChange,
      maxTags = 3,
      placeholder = "Add tag…",
      disabled,
      className,
      ...trigger
    } = props;

    const remaining = tags.filter((t) => !values.includes(t.slug));
    const atLimit = values.length >= maxTags;

    const addTag = (slug: string) => {
      if (!slug || values.includes(slug) || values.length >= maxTags) return;
      onValuesChange([...values, slug]);
    };

    const removeTag = (slug: string) => {
      onValuesChange(values.filter((v) => v !== slug));
    };

    const makePrimary = (slug: string) => {
      if (!values.includes(slug) || values[0] === slug) return;
      onValuesChange([slug, ...values.filter((v) => v !== slug)]);
    };

    return (
      <div className={cn("flex flex-col gap-2", className)}>
        {values.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            {values.map((slug, idx) => {
              const isPrimary = idx === 0;
              return (
                <Badge
                  key={slug}
                  variant={isPrimary ? "info" : "neutral"}
                  className="inline-flex items-center gap-1 pr-1"
                >
                  {isPrimary ? (
                    <Star className="size-3 fill-current shrink-0" aria-label="Primary tag" />
                  ) : (
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() => makePrimary(slug)}
                      title="Make primary tag"
                      className="rounded hover:text-foreground"
                    >
                      <Star className="size-3 shrink-0 opacity-50 hover:opacity-100" />
                    </button>
                  )}
                  <span>{labelFor(slug)}</span>
                  {isPrimary && <span className="text-[10px] opacity-80">(primary)</span>}
                  {!disabled && (
                    <button
                      type="button"
                      onClick={() => removeTag(slug)}
                      aria-label={`Remove ${labelFor(slug)}`}
                      className="ml-0.5 rounded p-0.5 hover:bg-background/40"
                    >
                      <X className="size-3" />
                    </button>
                  )}
                </Badge>
              );
            })}
          </div>
        )}
        {!atLimit && (
          <Select value="" onValueChange={addTag} disabled={disabled || remaining.length === 0}>
            <SelectTrigger {...trigger} aria-invalid={error ? true : trigger["aria-invalid"]}>
              <SelectValue placeholder={remaining.length === 0 ? "All tags selected" : placeholder} />
            </SelectTrigger>
            <SelectContent>
              {remaining.map((t) => (
                <SelectItem key={t.slug} value={t.slug}>
                  {t.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        {error && <TagReadError error={error} onRetry={retry} />}
      </div>
    );
  }

  const { multiple: _m, value, blank, onValueChange, disabled, ...trigger } = props;
  return (
    <>
      <Select value={value ?? ""} onValueChange={onValueChange} disabled={disabled}>
        <SelectTrigger {...trigger} aria-invalid={error ? true : trigger["aria-invalid"]}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {blank !== undefined && <SelectItem value="">{blank}</SelectItem>}
          {value && !tags.some((t) => t.slug === value) && <SelectItem value={value}>{value}</SelectItem>}
          {tags.map((t) => (
            <SelectItem key={t.slug} value={t.slug}>
              {t.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {error && <TagReadError error={error} onRetry={retry} />}
    </>
  );
}
