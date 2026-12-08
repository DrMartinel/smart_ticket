"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { usePathname, useSearchParams } from "next/navigation";

export type PageEntityKind =
  | "ticket"
  | "review_item"
  | "incident"
  | "kb_draft"
  | "kb_entity"
  | "server"
  | "volume"
  | "network"
  | "security_group"
  | "team"
  | "security_alert";

export interface AgentPageContext {
  path: string;
  page_label: string;
  entity_kind?: PageEntityKind | null;
  entity_id?: string | null;
  query?: Record<string, string>;
  visible_ids?: string[];
  summary?: Record<string, string>;
}

export interface ExtraPageContext {
  visible_ids?: string[];
  summary?: Record<string, string>;
}

function safeDecode(segment: string): string {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

function clip(value: string, maxLen: number): string {
  const s = value.trim();
  return s.length > maxLen ? s.slice(0, maxLen) : s;
}

function sanitizeQuery(searchParams: URLSearchParams): Record<string, string> {
  const out: Record<string, string> = {};
  let count = 0;
  for (const [rawKey, rawVal] of searchParams.entries()) {
    if (count >= 12) break;
    const key = clip(rawKey, 40);
    if (!key) continue;
    out[key] = clip(rawVal, 120);
    count += 1;
  }
  return out;
}

function sanitizeSummary(summary?: Record<string, string>): Record<string, string> | undefined {
  if (!summary) return undefined;
  const out: Record<string, string> = {};
  let count = 0;
  for (const [rawKey, rawVal] of Object.entries(summary)) {
    if (count >= 12) break;
    const key = clip(rawKey, 40);
    const val = clip(rawVal, 160);
    if (!key || !val) continue;
    out[key] = val;
    count += 1;
  }
  return Object.keys(out).length > 0 ? out : undefined;
}

function sanitizeVisibleIds(ids?: string[]): string[] | undefined {
  if (!ids || ids.length === 0) return undefined;
  const cleaned = ids
    .map((id) => clip(id, 64))
    .filter(Boolean)
    .slice(0, 20);
  return cleaned.length > 0 ? cleaned : undefined;
}

export function deriveRouteContext(pathname: string, searchParams: URLSearchParams): AgentPageContext {
  const path = clip(pathname || "/", 256);
  const query = sanitizeQuery(searchParams);

  const ticketPanel = searchParams.get("ticket");
  let m: RegExpExecArray | null;

  if ((m = /^\/tickets\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "Ticket detail",
      entity_kind: "ticket",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if (pathname === "/tickets" && ticketPanel) {
    return {
      path,
      page_label: "Tickets (panel open)",
      entity_kind: "ticket",
      entity_id: clip(ticketPanel, 128),
      query,
    };
  }
  if (pathname === "/tickets") {
    return { path, page_label: "Tickets", query };
  }
  if (pathname === "/queue") {
    return { path, page_label: "Review queue", query };
  }
  if ((m = /^\/review\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "Review item",
      entity_kind: "review_item",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if ((m = /^\/incidents\/new$/.exec(pathname))) {
    return { path, page_label: "New incident", query };
  }
  if ((m = /^\/incidents\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "Incident detail",
      entity_kind: "incident",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if (pathname === "/incidents") {
    return { path, page_label: "Incidents", query };
  }
  if ((m = /^\/infra\/servers\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "Server detail",
      entity_kind: "server",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if ((m = /^\/infra\/volumes\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "Volume detail",
      entity_kind: "volume",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if ((m = /^\/infra\/networks\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "Network detail",
      entity_kind: "network",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if ((m = /^\/infra\/security-groups\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "Security group detail",
      entity_kind: "security_group",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if (pathname === "/infra") {
    return { path, page_label: "Cloud resources", query };
  }
  if (pathname === "/kb/drafts/new") {
    return { path, page_label: "New KB draft", query };
  }
  if ((m = /^\/kb\/drafts\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "KB draft",
      entity_kind: "kb_draft",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if (pathname === "/kb/drafts") {
    return { path, page_label: "KB drafts", query };
  }
  if ((m = /^\/kb\/graph\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "KB entity graph",
      entity_kind: "kb_entity",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if (pathname === "/kb/gaps") {
    return { path, page_label: "KB gaps", query };
  }
  if (pathname === "/kb") {
    return { path, page_label: "Knowledge base", query };
  }
  if ((m = /^\/teams\/([^/]+)\/workload$/.exec(pathname))) {
    return {
      path,
      page_label: "Team workload",
      entity_kind: "team",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if (pathname === "/teams") {
    return { path, page_label: "Teams", query };
  }
  if ((m = /^\/security\/alerts\/([^/]+)$/.exec(pathname))) {
    return {
      path,
      page_label: "Security alert",
      entity_kind: "security_alert",
      entity_id: clip(safeDecode(m[1]), 128),
      query,
    };
  }
  if (pathname === "/security/alerts") {
    return { path, page_label: "Security alerts", query };
  }
  if (pathname === "/security/access-log") {
    return { path, page_label: "Security access log", query };
  }
  if (pathname === "/guides") {
    return { path, page_label: "Guides", query };
  }
  return { path, page_label: clip(path, 100), query };
}

type SetPageExtra = (routeKey: string, serialized: string) => void;

const PageContext = createContext<AgentPageContext | null>(null);
const PageContextSetterContext = createContext<SetPageExtra | null>(null);

export function PageContextProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const searchParams = useSearchParams();
  const routeKey = `${pathname}?${searchParams.toString()}`;
  const [extraState, setExtraState] = useState<{
    routeKey: string;
    serialized: string;
    extra: ExtraPageContext;
  } | null>(null);

  const setExtra = useCallback<SetPageExtra>((key, serialized) => {
    setExtraState((prev) => {
      if (!serialized) {
        if (!prev || prev.routeKey !== key) return prev;
        return null;
      }
      if (prev && prev.routeKey === key && prev.serialized === serialized) {
        return prev;
      }
      return {
        routeKey: key,
        serialized,
        extra: JSON.parse(serialized) as ExtraPageContext,
      };
    });
  }, []);

  const context = useMemo<AgentPageContext>(() => {
    const base = deriveRouteContext(pathname, searchParams);
    if (!extraState || extraState.routeKey !== routeKey) return base;
    const visibleIds = sanitizeVisibleIds(extraState.extra.visible_ids);
    const summary = sanitizeSummary(extraState.extra.summary);
    return {
      ...base,
      ...(visibleIds ? { visible_ids: visibleIds } : {}),
      ...(summary ? { summary } : {}),
    };
  }, [pathname, searchParams, routeKey, extraState]);

  return (
    <PageContextSetterContext.Provider value={setExtra}>
      <PageContext.Provider value={context}>{children}</PageContext.Provider>
    </PageContextSetterContext.Provider>
  );
}

export function usePageContext(): AgentPageContext | null {
  return useContext(PageContext);
}

/** Registers structured visible page metadata (summary, visible_ids) for the current route. */
export function useRegisterPageContext(extra: ExtraPageContext | null, active = true) {
  const setExtra = useContext(PageContextSetterContext);
  const pathname = usePathname() || "/";
  const searchParams = useSearchParams();
  const routeKey = `${pathname}?${searchParams.toString()}`;
  const serialized = active && extra ? JSON.stringify(extra) : "";

  useEffect(() => {
    if (!setExtra || !active) return;
    setExtra(routeKey, serialized);
    return () => setExtra(routeKey, "");
  }, [setExtra, routeKey, serialized, active]);
}
