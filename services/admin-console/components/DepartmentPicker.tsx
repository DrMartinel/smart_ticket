"use client";

// A team or department picker: the top departments in one list, each one's sub-departments in a list beside it.

import { useMemo, useRef, useState, type ComponentProps, type PointerEvent, type ReactNode } from "react";
import { CheckIcon, ChevronDownIcon } from "lucide-react";
import type { DepartmentOut, TeamOut } from "@/lib/types/generated";
import { cn } from "@/lib/utils";
import { selectTriggerClassName } from "@/components/ui/select";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/** One department in the picker: what picking it sets, its code, its parent's code and its name. */
export type PickerNode = { value: string; code: string; parent: string | null; label: string };

/** Teams as picker rows, picked by slug. */
export function teamNodes(teams: Pick<TeamOut, "slug" | "name" | "code" | "parent">[]): PickerNode[] {
  return teams.map((t) => ({ value: t.slug, code: t.code || t.slug, parent: t.parent ?? null, label: t.name }));
}

/** Departments as picker rows, picked by code. */
export function departmentNodes(departments: DepartmentOut[]): PickerNode[] {
  return departments.map((d) => ({ value: d.code, code: d.code, parent: d.parent, label: d.name }));
}

/** The nodes without the one with this code and everything under it. */
export function withoutSubtree(nodes: PickerNode[], code: string): PickerNode[] {
  const gone = new Set([code]);
  for (let grew = true; grew; ) {
    grew = false;
    for (const n of nodes)
      if (n.parent && gone.has(n.parent) && !gone.has(n.code)) {
        gone.add(n.code);
        grew = true;
      }
  }
  return nodes.filter((n) => !gone.has(n.code));
}

type Tree = {
  top: PickerNode[];
  children: (n: PickerNode) => PickerNode[];
  byValue: Map<string, PickerNode>;
  path: (n: PickerNode) => PickerNode[];
};

/** The menu's shape: a lone top department is listed beside its own departments rather than above them. */
function treeOf(nodes: PickerNode[]): Tree {
  const byCode = new Map(nodes.map((n) => [n.code, n]));
  const kids = new Map<string | null, PickerNode[]>();
  for (const n of nodes) {
    const parent = n.parent && byCode.has(n.parent) ? n.parent : null;
    kids.set(parent, [...(kids.get(parent) ?? []), n]);
  }
  for (const list of kids.values()) list.sort((a, b) => a.label.localeCompare(b.label));
  const roots = kids.get(null) ?? [];
  const lone = roots.length === 1 && (kids.get(roots[0].code) ?? []).length > 0 ? roots[0] : null;
  const children = (n: PickerNode) => (n === lone ? [] : (kids.get(n.code) ?? []));
  const path = (n: PickerNode) => {
    const out: PickerNode[] = [];
    for (let at: PickerNode | undefined = n; at && at !== lone; at = at.parent ? byCode.get(at.parent) : undefined) out.unshift(at);
    return out.length ? out : [n];
  };
  return {
    top: lone ? [lone, ...(kids.get(lone.code) ?? [])] : roots,
    children,
    byValue: new Map(nodes.map((n) => [n.value, n])),
    path,
  };
}

export function DepartmentPicker({
  nodes,
  value,
  onValueChange,
  blank,
  placeholder = "Choose…",
  disabled,
  className,
  size,
  ...trigger
}: Omit<ComponentProps<"button">, "value" | "children"> & {
  nodes: PickerNode[];
  value: string;
  onValueChange: (value: string) => void;
  blank?: string;
  placeholder?: string;
  size?: "sm" | "default";
}) {
  const [open, setOpen] = useState(false);
  const tree = useMemo(() => treeOf(nodes), [nodes]);
  const touch = useRef(false);
  const picked = tree.byValue.get(value);
  const holding = new Set(picked ? tree.path(picked).slice(0, -1).map((n) => n.code) : []);

  const pick = (next: string) => {
    onValueChange(next);
    setOpen(false);
  };
  const notePointer = (e: PointerEvent) => {
    touch.current = e.pointerType === "touch";
  };

  const label = (n: PickerNode): ReactNode => (
    <>
      {n.value === value ? <CheckIcon className="text-primary" /> : <span className="size-3.5 shrink-0" />}
      <span className={cn("min-w-0 flex-1 truncate", n.value === value && "font-medium text-primary")} title={n.label}>
        {n.label}
      </span>
      {holding.has(n.code) && <span className="size-[5px] shrink-0 rounded-full bg-primary" aria-label="holds the current choice" />}
    </>
  );

  const rows = (list: PickerNode[]): ReactNode =>
    list.map((n) => {
      const kids = tree.children(n);
      if (!kids.length)
        return (
          <DropdownMenuItem key={n.code} onSelect={() => pick(n.value)}>
            {label(n)}
          </DropdownMenuItem>
        );
      return (
        <DropdownMenuSub key={n.code}>
          <DropdownMenuSubTrigger
            onPointerDown={notePointer}
            onClick={() => {
              if (!touch.current) pick(n.value);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                pick(n.value);
              }
            }}
          >
            {label(n)}
          </DropdownMenuSubTrigger>
          <DropdownMenuSubContent sideOffset={2} alignOffset={-4} className="max-h-[min(306px,var(--radix-dropdown-menu-content-available-height))] w-max max-w-[220px] min-w-[168px]">
            <DropdownMenuItem className="pointer-fine:hidden" onSelect={() => pick(n.value)}>
              {n.value === value ? <CheckIcon className="text-primary" /> : <span className="size-3.5 shrink-0" />}
              <span className="truncate">All of {n.label}</span>
            </DropdownMenuItem>
            {rows(kids)}
          </DropdownMenuSubContent>
        </DropdownMenuSub>
      );
    });

  const shown = picked ? tree.path(picked) : null;
  return (
    <DropdownMenu open={open} onOpenChange={setOpen} modal={false}>
      <DropdownMenuTrigger asChild disabled={disabled}>
        <button type="button" data-slot="select-trigger" data-size={size ?? "default"} className={cn(selectTriggerClassName, "group", className)} {...trigger}>
          <span className="min-w-0 truncate">
            {shown ? (
              <>
                {shown.length > 1 && <span className="text-muted-foreground">{shown.slice(0, -1).map((n) => n.label).join(" › ")} › </span>}
                {shown.at(-1)?.label}
              </>
            ) : value ? (
              value
            ) : (
              <span className="text-muted-foreground">{blank ?? placeholder}</span>
            )}
          </span>
          <ChevronDownIcon className="text-muted-foreground transition-transform duration-150 group-data-[state=open]:rotate-180" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-[min(306px,var(--radix-dropdown-menu-content-available-height))] w-max max-w-[260px] min-w-(--radix-dropdown-menu-trigger-width)">
        {blank !== undefined && (
          <>
            <DropdownMenuItem onSelect={() => pick("")}>
              {value === "" ? <CheckIcon className="text-primary" /> : <span className="size-3.5 shrink-0" />}
              <span className={cn("truncate", value === "" && "font-medium text-primary")}>{blank}</span>
            </DropdownMenuItem>
            {tree.top.length > 0 && <DropdownMenuSeparator />}
          </>
        )}
        {rows(tree.top)}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
