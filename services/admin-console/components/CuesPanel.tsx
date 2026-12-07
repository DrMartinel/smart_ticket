"use client";

// A ticket's cues (F17 §o, FR-F17-021): what needs a look first, the ticket-wide facts, each
// resource's state and metrics, the requester's busiest resources, and a control to link one.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  BarChart3,
  Check,
  History,
  CircleAlert,
  CircleCheck,
  ExternalLink,
  HardDrive,
  Link2,
  Network,
  RefreshCw,
  Search,
  Server,
  ShieldCheck,
  TriangleAlert,
  X,
  type LucideIcon,
} from "lucide-react";
import { api } from "@/lib/api";
import type { Cues } from "@/lib/useCues";
import { dateTime, relativeTime } from "@/lib/format";
import {
  KINDS,
  METRICS,
  RANKINGS,
  TICKET_WIDE,
  clock,
  listed,
  nameOf,
  num,
  rows,
  text,
  unread,
  unreachedBy,
  type Concern,
  type Row,
} from "@/lib/cues";
import type {
  CueChange,
  CueOut,
  CueRunOut,
  NetworkOut,
  ResourceKind,
  ServerOut,
  TicketCuesOut,
  TicketResourceOut,
  VolumeOut,
} from "@/lib/types/generated";
import { StatusBadge, useProjects } from "@/components/infra/shared";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Collapse, Disclosure } from "@/components/ui/motion";
import { ErrorState, LoadingState } from "@/components/ui/states";
import { cn } from "@/lib/utils";

const KIND_ICON: Record<ResourceKind, LucideIcon> = { server: Server, volume: HardDrive, network: Network };

const CONCERN: Record<Concern, { icon: LucideIcon; ink: string; soft: string }> = {
  danger: { icon: CircleAlert, ink: "text-danger", soft: "border-danger/30 bg-danger-soft/60" },
  warn: { icon: TriangleAlert, ink: "text-warn", soft: "border-warn/30 bg-warn-soft/60" },
};

const UNREAD: Record<string, string> = { unavailable: "Couldn't check", refused: "Refused", cut: "Cut short" };

type Linkable = { kind: ResourceKind; resource_id: string; resource: string };
type OnLink = (target: Linkable) => void;

function linkable(row: Row): Linkable | null {
  return typeof row.resource_id === "string" && KINDS.includes(row.kind as ResourceKind)
    ? { kind: row.kind as ResourceKind, resource_id: row.resource_id, resource: text(row.resource) ?? row.resource_id }
    : null;
}

function minutes(run: CueRunOut): number {
  return Math.round((Date.parse(run.window_end ?? "") - Date.parse(run.window_start ?? "")) / 60000);
}

function outcomeText(run: CueRunOut, customer: string | null): string {
  switch (run.outcome) {
    case "running":
      return "Checking the cloud…";
    case "done":
      if (run.rechecks) return `Re-checked by ${run.started_by}, reading the last ${minutes(run)} minutes`;
      if (run.started_by) return `Linked by ${run.started_by}`;
      return run.at_report ? "Checked when the requester filed it from the Help Box" : "Checked when the ticket reached the team";
    case "overview":
      return `No resource named, so ${customer ? `${customer}'s` : "the requester's"} projects were scanned, ${clock(run.window_start)}–${clock(run.window_end)}`;
    case "not_configured":
      return "No cues are configured for this type of ticket.";
    case "no_cloud_user":
      return "The requester has no cloud account, so no resource was looked for.";
    case "scope_unavailable":
      return "The cloud's sign-in service did not answer, so nothing was checked.";
    case "failed":
      return "These checks failed, so an empty list does not mean all is well.";
  }
}

function sourceText(resource: TicketResourceOut): string {
  switch (resource.source) {
    case "named":
      return `named as "${resource.token}"`;
    case "attached":
      return "attached to a named server";
    case "every_server":
      return "one of the requester's few servers";
    case "picked":
      return "picked in the chat";
    case "linked":
      return "linked from this page";
    case "help_box":
      return "filed from the Help Box";
  }
}

function QueryLink({ href }: { href: string | null }) {
  if (!href) return null;
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 rounded-sm text-xs text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
    >
      Query <ExternalLink aria-hidden className="size-3" />
    </a>
  );
}

type SectionTone = "default" | "danger" | "warn" | "info" | "ok";

const SECTION_STYLE: Record<SectionTone, { box: string; head: string; icon: string }> = {
  default: { box: "border-border bg-card", head: "border-border bg-muted/40 text-foreground/80", icon: "text-muted-foreground" },
  danger: { box: "border-danger/35 bg-card", head: "border-danger/25 bg-danger-soft/55 text-danger", icon: "text-danger" },
  warn: { box: "border-warn/35 bg-card", head: "border-warn/25 bg-warn-soft/55 text-warn", icon: "text-warn" },
  info: { box: "border-info/30 bg-card", head: "border-info/25 bg-info-soft/50 text-info", icon: "text-info" },
  ok: { box: "border-ok/30 bg-card", head: "border-ok/20 bg-ok-soft/45 text-ok", icon: "text-ok" },
};

/** One titled part of a run, visually distinguished by role and severity. */
function Section({
  title,
  aside,
  icon: Icon,
  tone = "default",
  children,
}: {
  title: React.ReactNode;
  aside?: React.ReactNode;
  icon?: LucideIcon;
  tone?: SectionTone;
  children: React.ReactNode;
}) {
  const s = SECTION_STYLE[tone];
  return (
    <section className={cn("overflow-hidden rounded-lg border motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-2 duration-300 fill-mode-backwards", s.box)}>
      <header className={cn("flex items-center justify-between gap-2 border-b px-3.5 py-2", s.head)}>
        <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider">
          {Icon && <Icon aria-hidden className={cn("size-3.5 shrink-0", s.icon)} />}
          <span>{title}</span>
        </h3>
        {aside}
      </header>
      <div className="flex flex-col gap-2.5 p-3.5">{children}</div>
    </section>
  );
}

/** A bar for a 0–1 ratio, threshold-colored with a tick at its peak. */
function Meter({ value, peak, label }: { value: number; peak?: number; label: string }) {
  const clamp = (n: number) => Math.max(0, Math.min(1, n)) * 100;
  const fill = value >= 0.85 ? "bg-danger" : value >= 0.7 ? "bg-warn" : "bg-ok";
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(clamp(value))}
      className="relative h-1.5 w-full overflow-hidden rounded-full bg-muted"
    >
      <div className={cn("h-full rounded-full transition-[width] duration-300", fill)} style={{ width: `${clamp(value)}%` }} />
      {peak !== undefined && peak > value && (
        <div aria-hidden className="absolute inset-y-0 w-0.5 bg-foreground/50" style={{ left: `calc(${clamp(peak)}% - 1px)` }} />
      )}
    </div>
  );
}

// ── what needs a look ──

type Item = { cue: CueOut; tone: Concern; about: string | null };

function itemsOf(run: CueRunOut): Item[] {
  const of = (cue: CueOut, about: string | null): Item | null => {
    const tone = cue.concern;
    return tone ? { cue, tone, about } : null;
  };
  const all = [
    ...run.overview.map((c) => of(c, null)),
    ...run.resources.flatMap((r) => r.cues.map((c) => of(c, r.name))),
  ].filter((i): i is Item => i !== null);
  return all.sort((a, b) => (a.tone === b.tone ? 0 : a.tone === "danger" ? -1 : 1));
}

const CHANGE_BADGE: Record<CueChange, { label: string; variant: Tone }> = {
  cleared: { label: "Cleared", variant: "ok" },
  still: { label: "Still there", variant: "warn" },
  worse: { label: "Worse", variant: "danger" },
  new: { label: "New", variant: "danger" },
  unknown: { label: "Couldn't check again", variant: "warn" },
};

function Attention({ items, busy, onLink }: { items: Item[]; busy: boolean; onLink: OnLink }) {
  return (
    <ul className="flex flex-col gap-2" aria-label="Needs a look">
      {items.map(({ cue, tone, about }, i) => {
        const { icon: Icon, ink, soft } = CONCERN[tone];
        const stripe = tone === "danger" ? "border-l-danger" : "border-l-warn";
        const targets = Object.values(cue.evidence)
          .flatMap((v) => (Array.isArray(v) ? v : []))
          .map((r) => (typeof r === "object" && r !== null ? linkable(r as Row) : null))
          .filter((t): t is Linkable => t !== null);
        const changeBadge = cue.change ? CHANGE_BADGE[cue.change] : null;
        return (
          <li key={`${cue.template}:${about}:${i}`} className={cn("flex items-start gap-3 rounded-md border border-l-4 px-3 py-2.5", soft, stripe)}>
            <Icon aria-hidden className={cn("mt-0.5 size-4 shrink-0", ink)} />
            <div className="flex min-w-0 flex-1 flex-col gap-1.5">
              <div className="flex flex-wrap items-center gap-1.5 text-sm">
                <Badge variant={tone === "danger" ? "danger" : "warn"}>
                  {tone === "danger" ? "Problem" : "Worth a look"}
                </Badge>
                {changeBadge && <Badge variant={changeBadge.variant}>{changeBadge.label}</Badge>}
                <span className="font-semibold">
                  {unread(cue) ? `${UNREAD[cue.status]}: ` : ""}
                  {nameOf(cue)}
                </span>
                {about && (
                  <span className="rounded bg-background/80 px-1.5 py-0.5 font-mono text-xs text-muted-foreground">
                    {about}
                  </span>
                )}
              </div>
              <div className="text-sm leading-snug text-foreground/95">
                {unread(cue) ? `${UNREAD[cue.status]}: ${cue.summary}` : <CueValue cue={cue} />}
              </div>
              {cue.before && cue.before !== cue.summary && (
                <p className="text-xs text-muted-foreground">Previously: {cue.before}</p>
              )}
              {targets.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {targets.map((t) => (
                    <Button key={t.resource_id} variant="outline" size="xs" disabled={busy} onClick={() => onLink(t)}>
                      <Link2 aria-hidden /> Check {t.resource}
                    </Button>
                  ))}
                </div>
              )}
            </div>
            <QueryLink href={cue.link} />
          </li>
        );
      })}
    </ul>
  );
}

// ── unified cue value renderer ──

function CueValue({ cue }: { cue: CueOut }) {
  const ev = cue.evidence;
  const metricSpec = METRICS[cue.template];
  if (metricSpec) {
    const now = num(ev[metricSpec.now]);
    const peak = num(ev[metricSpec.peak]);
    if (cue.status !== "ok" || now === null) {
      return <span className="text-muted-foreground">{cue.status === "empty" ? "No data" : UNREAD[cue.status]}</span>;
    }
    return (
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge variant={cue.concern === "danger" ? "danger" : cue.concern === "warn" ? "warn" : "ok"}>
          now {metricSpec.show(now)}
        </Badge>
        {peak !== null && (
          <Badge variant="neutral">
            peak {metricSpec.show(peak)} at {clock(ev.peak_at)}
          </Badge>
        )}
      </div>
    );
  }
  switch (cue.template) {
    case "context.account":
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium">{text(ev.customer) ?? "No customer"}</span>
          {text(ev.tier) && <Badge variant="brand">{text(ev.tier)}</Badge>}
          <Badge variant={ev.enabled === false ? "danger" : "ok"}>{ev.enabled === false ? "disabled" : "active"}</Badge>
        </div>
      );
    case "context.health": {
      const services = num(ev.services);
      const down = Array.isArray(ev.down) ? ev.down.length : 0;
      const incidents = Array.isArray(ev.incidents) ? ev.incidents.length : 0;
      if (services === null) return <span>{cue.summary}</span>;
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant={down > 0 ? "danger" : "ok"}>
            {down === 0 ? `All ${services} services up` : `${down} of ${services} down`}
          </Badge>
          {incidents > 0 && <Badge variant="danger">{incidents} open incident{incidents === 1 ? "" : "s"}</Badge>}
        </div>
      );
    }
    case "context.access": {
      const user = text(ev.user);
      if (!user) return <span>{cue.summary}</span>;
      const roleRows = rows(ev, "roles");
      const keyRows = rows(ev, "keys");
      const expiredKeys = keyRows.filter((k) => k.expired === true);
      const refusedRows = rows(ev, "refused");
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium">{user}</span>
          {roleRows.length === 0 ? (
            <Badge variant="neutral">no roles</Badge>
          ) : (
            roleRows.map((r, i) => (
              <Badge key={i} variant="neutral">
                {text(r.role) ?? "member"} · {text(r.project) ?? "?"}
              </Badge>
            ))
          )}
          <Badge variant={expiredKeys.length > 0 ? "warn" : "ok"}>
            {expiredKeys.length > 0
              ? `${expiredKeys.length} of ${keyRows.length} keys expired`
              : `${keyRows.length} API ${keyRows.length === 1 ? "key" : "keys"} valid`}
          </Badge>
          {expiredKeys.map((k, i) => (
            <Badge key={`exp-${i}`} variant="warn">
              {text(k.name) ?? "key"} expired {text(k.expires_at)?.slice(0, 10) ?? ""}
            </Badge>
          ))}
          <Badge variant={refusedRows.length > 0 ? "danger" : "ok"}>
            {refusedRows.length === 0 ? "0 refused (120m)" : `${refusedRows.length} refused`}
          </Badge>
        </div>
      );
    }
    case "context.security": {
      const addresses = rows(ev, "addresses");
      if (addresses.length === 0) return <span>{cue.summary}</span>;
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          {addresses.map((a, i) => (
            <span key={i} className="inline-flex items-center gap-1 rounded bg-muted/60 px-1.5 py-0.5 text-xs">
              <code className="font-mono">{text(a.address) ?? "unknown"}</code>
              <Badge variant="danger">{num(a.refused) ?? 0} refused</Badge>
            </span>
          ))}
        </div>
      );
    }
    case "context.request": {
      const ch = typeof ev.change === "object" && ev.change !== null ? (ev.change as Row) : null;
      if (!ch) return <span>{cue.summary}</span>;
      const failed = ch.outcome === "failure";
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-medium">{text(ch.action)}</span>
          {text(ch.target_name) && <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{text(ch.target_name)}</code>}
          <Badge variant={failed ? "danger" : "ok"}>{failed ? `failed ${num(ch.status) ?? ""}` : "succeeded"}</Badge>
          {ch.at != null && <span className="num text-xs text-muted-foreground">{clock(ch.at)}</span>}
        </div>
      );
    }
    case "context.history": {
      const tickets = Array.isArray(ev.tickets) ? ev.tickets.map((t) => String(t)) : [];
      if (tickets.length === 0) return <span>{cue.summary}</span>;
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="info">{tickets.length} related</Badge>
          {tickets.map((id) => (
            <code key={id} className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
              {id}
            </code>
          ))}
        </div>
      );
    }
    case "server.alerts":
    case "volume.alerts":
    case "network.alerts":
    case "overview.alerts": {
      const alertRows = rows(ev, "alerts");
      if (alertRows.length === 0) return <span>{cue.summary}</span>;
      return (
        <ul className="flex flex-col gap-1">
          {alertRows.map((a, i) => (
            <li key={i} className="flex flex-wrap items-center gap-1.5">
              <Badge variant={a.severity === "critical" ? "danger" : "warn"}>{text(a.severity) ?? "alert"}</Badge>
              <span className="font-medium">{text(a.name)}</span>
              {text(a.resource) && <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{text(a.resource)}</code>}
              <span className="text-xs text-muted-foreground">since {clock(a.starts_at)}</span>
              {text(a.summary) && <span className="w-full text-foreground/80">{text(a.summary)}</span>}
            </li>
          ))}
        </ul>
      );
    }
    case "context.changes": {
      const changeRows = rows(ev, "changes");
      if (changeRows.length === 0) return <span>{cue.summary}</span>;
      return (
        <ul className="flex flex-col gap-1">
          {changeRows.map((c, i) => (
            <li key={i} className="flex flex-wrap items-center gap-1.5">
              <span className="num text-xs text-muted-foreground">{clock(c.at)}</span>
              <span className="font-medium">{text(c.action)}</span>
              <span className="text-xs text-muted-foreground">by {text(c.user) ?? "?"}</span>
              <Badge variant={c.outcome === "failure" ? "danger" : "ok"}>
                {c.outcome === "failure" ? `failed ${num(c.status) ?? ""}` : "done"}
              </Badge>
            </li>
          ))}
        </ul>
      );
    }
    case "context.quota": {
      const quotas = rows(ev, "quotas").filter((q) => (num(q.limit) ?? -1) > 0);
      if (quotas.length === 0) return <span>{cue.summary}</span>;
      return (
        <div className="grid grid-cols-1 gap-x-4 gap-y-1.5 sm:grid-cols-2">
          {quotas.map((q) => {
            const used = num(q.in_use) ?? 0;
            const limit = num(q.limit) ?? 1;
            return (
              <div key={String(q.name)} className="flex flex-col gap-1">
                <span className="flex justify-between text-xs">
                  <span className={q.at_limit ? "font-medium text-warn" : "text-muted-foreground"}>{text(q.name)}</span>
                  <span className="num">
                    {used} / {limit}
                  </span>
                </span>
                <Meter value={used / limit} label={`${text(q.name)} quota used`} />
              </div>
            );
          })}
        </div>
      );
    }
    case "server.placement": {
      const host = text(ev.host);
      if (!host) return <span>{cue.summary}</span>;
      const up = ev.host_up;
      const zone = text(ev.zone);
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          <code className="font-mono text-xs font-semibold">{host}</code>
          <Badge variant={up === true ? "ok" : up === false ? "danger" : "neutral"}>
            {up === true ? "up" : up === false ? "down" : "unknown"}
          </Badge>
          {zone && <Badge variant="neutral">{zone}</Badge>}
        </div>
      );
    }
    case "server.fault": {
      const msg = text(ev.message);
      if (!msg) return <span>{cue.summary}</span>;
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="danger">fault</Badge>
          <span>{msg}</span>
        </div>
      );
    }
    case "server.firewall": {
      const groups = rows(ev, "groups");
      if (groups.length === 0) return <span>{cue.summary}</span>;
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          {groups.map((g, i) => {
            const count = Array.isArray(g.ingress) ? g.ingress.length : 0;
            return (
              <Badge key={i} variant={count > 0 ? "info" : "neutral"}>
                {text(g.name) ?? "group"} · {count} ingress
              </Badge>
            );
          })}
        </div>
      );
    }
    case "network.ports": {
      const counts = typeof ev.counts === "object" && ev.counts !== null ? (ev.counts as Record<string, unknown>) : null;
      if (!counts || Object.keys(counts).length === 0) return <span>{cue.summary}</span>;
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          {Object.entries(counts)
            .sort(([a], [b]) => a.localeCompare(b))
            .map(([status, n]) => (
              <Badge key={status} variant={status === "ACTIVE" ? "ok" : "warn"}>
                {num(n) ?? 0} {status}
              </Badge>
            ))}
        </div>
      );
    }
    case "server.error_logs":
    case "overview.error_logs": {
      const total = num(ev.count) ?? num(ev.total);
      const hits = rows(ev, "servers");
      if (total === null && hits.length === 0) return <span>{cue.summary}</span>;
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          {total !== null && <Badge variant={total > 0 ? "danger" : "ok"}>{total} error{total === 1 ? "" : "s"}</Badge>}
          {hits.map((h, i) => (
            <Badge key={i} variant="neutral">
              {text(h.resource) ?? "?"} · {num(h.count) ?? 0}
            </Badge>
          ))}
        </div>
      );
    }
    case "overview.servers_not_running": {
      const down = rows(ev, "servers");
      if (down.length === 0) return <span>{cue.summary}</span>;
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="danger">{down.length} not running</Badge>
          {down.map((s, i) => (
            <Badge key={i} variant="neutral">
              {text(s.resource) ?? text(s.name) ?? "?"} ({text(s.status) ?? "DOWN"})
            </Badge>
          ))}
        </div>
      );
    }
    case "server.console": {
      const lines = Array.isArray(ev.lines) ? ev.lines : [];
      const withheld = num(ev.withheld) ?? 0;
      return (
        <Disclosure
          showChevron
          summary={
            <span className="inline-flex flex-wrap items-center gap-1.5">
              <Badge variant="neutral">{lines.length} {lines.length === 1 ? "line" : "lines"}</Badge>
              {withheld > 0 && <Badge variant="warn">{withheld} withheld</Badge>}
              <span className="text-xs text-muted-foreground">View output</span>
            </span>
          }
          summaryClassName="inline-flex items-center gap-1.5 text-foreground transition-colors hover:text-primary"
          bodyClassName="pt-2"
        >
          <pre className="max-h-48 overflow-auto rounded-sm bg-muted px-2.5 py-2 font-mono text-xs leading-5">
            {lines.join("\n")}
          </pre>
        </Disclosure>
      );
    }
    default:
      return <span>{cue.summary}</span>;
  }
}

function Facts({ cues }: { cues: CueOut[] }) {
  if (cues.length === 0) return null;
  return (
    <dl className="divide-y divide-border/50 rounded-md border border-border bg-background/50 text-sm">
      {cues.map((cue) => (
        <div key={cue.template} className="grid grid-cols-1 gap-x-4 gap-y-1 px-3 py-2 sm:grid-cols-[8.5rem_1fr]">
          <dt className="font-medium text-muted-foreground">{nameOf(cue)}</dt>
          <dd className="min-w-0 break-words">
            <CueValue cue={cue} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

// ── one resource ──

function Tile({ cue }: { cue: CueOut }) {
  const spec = METRICS[cue.template];
  const peak = num(cue.evidence[spec.peak]);
  const now = num(cue.evidence[spec.now]);
  const tileTone =
    cue.concern === "danger"
      ? "border-danger/35 bg-danger-soft/20"
      : cue.concern === "warn"
        ? "border-warn/35 bg-warn-soft/20"
        : "border-border bg-background/60";
  return (
    <div className={cn("flex min-w-0 flex-col gap-1.5 rounded-md border px-3 py-2", tileTone)}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-muted-foreground">{nameOf(cue)}</span>
        <QueryLink href={cue.link} />
      </div>
      {cue.status === "ok" && now !== null ? (
        <>
          <span className="num text-lg leading-none font-semibold">{spec.show(now)}</span>
          {spec.bar && <Meter value={now} peak={peak ?? undefined} label={`${nameOf(cue)} now`} />}
          {peak !== null && (
            <span className="text-xs text-muted-foreground">
              peak <span className="num text-foreground/80">{spec.show(peak)}</span> at {clock(cue.evidence.peak_at)}
            </span>
          )}
        </>
      ) : (
        <span className="text-sm text-muted-foreground">{cue.status === "empty" ? "No data" : UNREAD[cue.status]}</span>
      )}
    </div>
  );
}

function stateOf(resource: TicketResourceOut): string | null {
  const state = resource.cues.find((c) => c.template.endsWith(".state") && c.status === "ok");
  return state ? text(state.evidence.status) : null;
}

function ResourceCard({ resource }: { resource: TicketResourceOut }) {
  const Icon = KIND_ICON[resource.kind];
  const state = stateOf(resource);
  const shown = resource.cues.filter((c) => c.status !== "empty" || METRICS[c.template]);
  const tiles = shown.filter((c) => METRICS[c.template]);
  const details = shown.filter((c) => !METRICS[c.template] && !c.template.endsWith(".state"));
  const worst = resource.cues.some((c) => c.concern === "danger") ? "danger" : resource.cues.some((c) => c.concern) ? "warn" : null;
  const chip = worst === "danger" ? { label: "Problem", variant: "danger" as const } : worst ? { label: "Worth a look", variant: "warn" as const } : resource.cues.length === 0 ? { label: "Couldn't check", variant: "neutral" as const } : { label: "OK", variant: "ok" as const };
  const accent =
    worst === "danger"
      ? "border-l-danger"
      : worst === "warn"
        ? "border-l-warn"
        : resource.cues.length > 0
          ? "border-l-ok"
          : "border-l-border";
  return (
    <Disclosure
      defaultOpen={worst !== null}
      showChevron
      className={cn("rounded-md border border-l-4 border-border bg-background/60", accent)}
      summaryClassName="flex min-h-11 w-full flex-wrap items-center gap-2 rounded-md px-3 py-2 transition-colors duration-150 hover:bg-muted/40 sm:px-3.5"
      bodyClassName="flex flex-col gap-3 border-t border-border p-3 sm:p-3.5"
      summary={
        <>
          <span className="inline-flex size-6 shrink-0 items-center justify-center rounded bg-muted/80 text-muted-foreground">
            <Icon aria-hidden className="size-3.5" />
          </span>
          <h4 className="text-sm font-semibold">{resource.name}</h4>
          {state && <Badge variant={state === "ACTIVE" || state === "in-use" || state === "available" ? "ok" : "danger"}>{state}</Badge>}
          <Badge variant={chip.variant}>{chip.label}</Badge>
          <span className="text-xs text-muted-foreground">
            {resource.kind} · {sourceText(resource)}
          </span>
        </>
      }
    >
      {tiles.length > 0 && <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">{tiles.map((c) => <Tile key={c.template} cue={c} />)}</div>}
      {details.length > 0 && (
        <dl className="divide-y divide-border/50 rounded-md border border-border/70 text-sm">
          {details.map((cue) => {
            const tone = cue.concern;
            return (
              <div key={cue.template} className="grid grid-cols-1 gap-x-4 gap-y-1 px-3 py-2 sm:grid-cols-[8.5rem_1fr]">
                <dt className={cn("flex items-center gap-1.5 font-medium", tone ? CONCERN[tone].ink : "text-muted-foreground")}>
                  {tone && (() => {
                    const ToneIcon = CONCERN[tone].icon;
                    return <ToneIcon aria-label={tone === "danger" ? "Problem" : "Worth a look"} className="size-3.5 shrink-0" />;
                  })()}
                  {nameOf(cue)}
                </dt>
                <dd className="flex min-w-0 items-start justify-between gap-2 break-words">
                  <div className="min-w-0 flex-1">{unread(cue) ? `${UNREAD[cue.status]}: ${cue.summary}` : <CueValue cue={cue} />}</div>
                  <QueryLink href={cue.link} />
                </dd>
              </div>
            );
          })}
        </dl>
      )}
    </Disclosure>
  );
}

// ── the requester's projects ──

function RankingCard({ cue, busy, onLink }: { cue: CueOut; busy: boolean; onLink: OnLink }) {
  const spec = RANKINGS[cue.template];
  const ranked = rows(cue.evidence, spec.list);
  return (
    <div className="flex min-w-0 flex-col gap-2 rounded-md border border-border px-3 py-2.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-muted-foreground">{nameOf(cue)}</span>
        <QueryLink href={cue.link} />
      </div>
      <ol className="flex flex-col gap-1.5">
        {ranked.map((r) => {
          const value = num(r[spec.value]) ?? 0;
          const target = linkable(r);
          return (
            <li key={String(r.resource_id ?? r.resource)} className="flex flex-col gap-1">
              <div className="flex items-center justify-between gap-2 text-sm">
                <span className="min-w-0 truncate" title={text(r.resource) ?? undefined}>
                  {text(r.resource)}
                </span>
                <span className="flex items-center gap-1">
                  <span className="num text-xs">{spec.show(value)}</span>
                  {target && (
                    <Button
                      variant="ghost"
                      size="icon-xs"
                      disabled={busy}
                      onClick={() => onLink(target)}
                      aria-label={`Check ${target.resource}`}
                      title={`Check ${target.resource}`}
                    >
                      <Link2 aria-hidden />
                    </Button>
                  )}
                </span>
              </div>
              {spec.bar && <Meter value={value} label={`${text(r.resource)} ${nameOf(cue)}`} />}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

// ── a run ──

function Quiet({ cues }: { cues: CueOut[] }) {
  if (cues.length === 0) return null;
  const names = [...new Set(cues.map(nameOf))];
  return (
    <div className="flex flex-wrap items-center gap-1.5 rounded-md border border-ok/25 bg-ok-soft/30 px-3 py-2 text-xs text-muted-foreground">
      <CircleCheck aria-hidden className="size-3.5 shrink-0 text-ok" />
      <span className="font-medium text-foreground/80">Checked &amp; clear:</span>
      {names.map((n) => (
        <span key={n} className="rounded bg-background/70 px-1.5 py-0.5 text-foreground/80">
          {n}
        </span>
      ))}
    </div>
  );
}

function ReCheckStrip({ run, unreached }: { run: CueRunOut; unreached: number }) {
  const changed = [
    ...run.overview.map((c) => ({ cue: c, about: null as string | null })),
    ...run.resources.flatMap((r) => r.cues.map((c) => ({ cue: c, about: r.name }))),
  ].filter((x) => x.cue.change);
  const cleared = changed.filter((x) => x.cue.change === "cleared");
  const earlier = changed.filter((x) => x.cue.change !== "new").length;
  if (changed.length === 0) {
    return (
      <div className="flex items-center gap-2 rounded-md border border-ok/30 bg-ok-soft/45 px-3 py-2 text-xs text-foreground/90">
        <CircleCheck aria-hidden className="size-3.5 shrink-0 text-ok" />
        <span>{unreached > 0 ? "Nothing changed in the checks that could be read." : "Nothing was wrong before and nothing is now."}</span>
      </div>
    );
  }
  if (cleared.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5 rounded-md border border-ok/30 bg-ok-soft/45 px-3 py-2 text-xs">
      <CircleCheck aria-hidden className="size-3.5 shrink-0 text-ok" />
      <span className="font-medium text-foreground">
        {cleared.length} of {earlier} earlier {earlier === 1 ? "concern" : "concerns"} cleared:
      </span>
      {cleared.map(({ cue, about }, i) => (
        <Badge key={`${cue.template}:${about}:${i}`} variant="ok">
          {nameOf(cue)}
          {about ? ` · ${about}` : ""}
        </Badge>
      ))}
    </div>
  );
}

/** What could not be reached: all of a run's checks, or only some of them. */
function ServiceError({ services, count, all }: { services: string[]; count: number; all: boolean }) {
  const named = listed(services);
  const checks = `${count} check${count === 1 ? "" : "s"}`;
  if (all) {
    return (
      <ErrorState title={`Couldn't reach ${named}`}>
        None of this ticket's {checks} could run. Press Re-check once {services.length === 1 ? "it is" : "they are"} back.
      </ErrorState>
    );
  }
  return (
    <Alert variant="warn">
      <AlertDescription>
        Couldn't reach {named}, so {checks} didn't run. What follows is only what could be read.
      </AlertDescription>
    </Alert>
  );
}

function Verdict({
  items,
  resources,
  unreached,
}: {
  items: Item[];
  resources: number;
  unreached: number;
}) {
  const problems = items.filter((i) => i.tone === "danger").length;
  const warnings = items.filter((i) => i.tone === "warn").length;
  const needing = items.length;
  const pills = (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      {problems > 0 && <Badge variant="danger">{problems} problem{problems === 1 ? "" : "s"}</Badge>}
      {warnings > 0 && <Badge variant="warn">{warnings} warning{warnings === 1 ? "" : "s"}</Badge>}
      {resources > 0 && <Badge variant="neutral">{resources} resource{resources === 1 ? "" : "s"}</Badge>}
    </div>
  );
  if (needing > 0) {
    const tone = CONCERN[problems > 0 ? "danger" : "warn"];
    return (
      <div className={cn("flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3.5 py-2.5 text-sm font-medium", tone.soft)}>
        <span className="flex items-center gap-2">
          <tone.icon aria-hidden className={cn("size-4 shrink-0", tone.ink)} />
          {needing} {needing === 1 ? "thing needs" : "things need"} a look
        </span>
        {pills}
      </div>
    );
  }
  if (unreached > 0) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warn/30 bg-warn-soft/60 px-3.5 py-2.5 text-sm font-medium">
        <span className="flex items-center gap-2">
          <TriangleAlert aria-hidden className="size-4 shrink-0 text-warn" />
          Nothing wrong in what could be read
        </span>
        {pills}
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-ok/30 bg-ok-soft/60 px-3.5 py-2.5 text-sm font-medium">
      <span className="flex items-center gap-2">
        <CircleCheck aria-hidden className="size-4 shrink-0 text-ok" />
        All clear
      </span>
      {pills}
    </div>
  );
}

function RunView({
  run: whole,
  customer,
  busy,
  onLink,
  showAll,
  collapsible = false,
}: {
  run: CueRunOut;
  customer: string | null;
  busy: boolean;
  onLink: OnLink;
  showAll: boolean;
  collapsible?: boolean;
}) {
  const every = [...whole.overview, ...whole.resources.flatMap((r) => r.cues)];
  const unreached = every.filter((c) => unreachedBy(c));
  const run: CueRunOut = {
    ...whole,
    overview: whole.overview.filter((c) => !unreachedBy(c)),
    resources: whole.resources.map((r) => ({ ...r, cues: r.cues.filter((c) => !unreachedBy(c)) })),
  };
  const nothingRead = every.length > 0 && unreached.length === every.length;
  const services = [...new Set(unreached.map((c) => unreachedBy(c) as string))];
  const items = itemsOf(run);
  const wide = run.overview.filter((c) => TICKET_WIDE.has(c.template) && c.status !== "empty");
  const ranked = run.overview.filter((c) => RANKINGS[c.template] && c.status === "ok");
  const quiet = [...run.overview, ...run.resources.flatMap((r) => r.cues)].filter(
    (c) => c.status === "empty" && !METRICS[c.template],
  );
  const failed = whole.outcome === "failed" || whole.outcome === "scope_unavailable";
  const done = whole.outcome !== "running" && !failed;
  const problems = items.filter((i) => i.tone === "danger").length;
  const warnings = items.filter((i) => i.tone === "warn").length;
  const title = (
    <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-2">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className={cn("font-semibold", failed && "text-danger")}>{outcomeText(whole, customer)}</span>
        <span className="text-xs text-muted-foreground" title={dateTime(whole.started_at)}>
          {relativeTime(whole.started_at)}
        </span>
      </div>
      {done && !nothingRead && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {problems > 0 && <Badge variant="danger">{problems} problem{problems === 1 ? "" : "s"}</Badge>}
          {warnings > 0 && <Badge variant="warn">{warnings} warning{warnings === 1 ? "" : "s"}</Badge>}
          {problems === 0 && warnings === 0 && unreached.length === 0 && <Badge variant="ok">All clear</Badge>}
          {run.resources.length > 0 && (
            <Badge variant="neutral">
              {run.resources.length} resource{run.resources.length === 1 ? "" : "s"}
            </Badge>
          )}
        </div>
      )}
    </div>
  );
  const headerClass = "flex flex-wrap items-baseline justify-between gap-2 border-b border-border bg-muted/60 px-4 py-3 text-sm";
  const topAccent =
    failed || items.some((i) => i.tone === "danger")
      ? "border-t-2 border-t-danger"
      : items.length > 0 || unreached.length > 0
        ? "border-t-2 border-t-warn"
        : done
          ? "border-t-2 border-t-ok"
          : "";
  const shell = (children: React.ReactNode) =>
    collapsible ? (
      <Disclosure
        showChevron
        className={cn("overflow-hidden rounded-xl border border-border-strong bg-background shadow-sm", topAccent)}
        summaryClassName={cn(headerClass, "min-h-11 w-full items-center transition-colors duration-150 hover:bg-muted/80")}
        summary={title}
      >
        {children}
      </Disclosure>
    ) : (
      <article className={cn("overflow-hidden rounded-xl border border-border-strong bg-background shadow-sm motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-2 duration-300 fill-mode-backwards", topAccent)}>
        <header className={headerClass}>{title}</header>
        {children}
      </article>
    );
  return shell(
      <div className="flex flex-col gap-4 p-4 [&>*:nth-child(2)]:[animation-delay:70ms] [&>*:nth-child(3)]:[animation-delay:140ms] [&>*:nth-child(4)]:[animation-delay:210ms] [&>*:nth-child(5)]:[animation-delay:280ms] [&>*:nth-child(n+6)]:[animation-delay:350ms]">

      {!done && !failed && (
        <div role="status" aria-live="polite" className="flex flex-col gap-3">
          <p className="flex items-center gap-2 text-sm font-medium">
            <RefreshCw aria-hidden className="size-4 text-muted-foreground motion-safe:animate-spin" />
            Reading the cloud…
          </p>
          <div className="flex flex-col gap-2" aria-hidden>
            {[0, 1, 2].map((i) => (
              <div key={i} className="skeleton h-12 w-full" style={{ opacity: 1 - i * 0.2 }} />
            ))}
          </div>
        </div>
      )}

      {done && nothingRead && <ServiceError services={services} count={unreached.length} all />}

      {done && !nothingRead && (
        <>
          {unreached.length > 0 && <ServiceError services={services} count={unreached.length} all={false} />}

          {whole.rechecks && <ReCheckStrip run={run} unreached={unreached.length} />}

          {items.length === 0 && (
            <Verdict items={items} resources={run.resources.length} unreached={unreached.length} />
          )}

          {items.length > 0 && (
            <Section
              title="Needs a look"
              icon={items.some((i) => i.tone === "danger") ? CircleAlert : TriangleAlert}
              tone={items.some((i) => i.tone === "danger") ? "danger" : "warn"}
              aside={<Badge variant={items.some((i) => i.tone === "danger") ? "danger" : "warn"}>{items.length}</Badge>}
            >
              <Attention items={items} busy={busy} onLink={onLink} />
            </Section>
          )}

          {wide.length > 0 && (
            <Collapse
              open={showAll}
              className={cn("transition-[grid-template-rows,opacity,margin] duration-200 ease-out", !showAll && "-mt-4")}
            >
              <Section
                title="Account and cloud"
                icon={ShieldCheck}
                aside={<span className="text-xs text-muted-foreground">{wide.length} checks</span>}
              >
                <Facts cues={wide} />
              </Section>
            </Collapse>
          )}

          {run.resources.length > 0 && (
            <Section
              title="Resources"
              icon={Server}
              aside={<span className="text-xs text-muted-foreground">{run.resources.length} checked</span>}
            >
              {run.resources.map((r) => (
                <ResourceCard key={r.resource_id} resource={r} />
              ))}
            </Section>
          )}

          {ranked.length > 0 && (
            <Collapse
              open={showAll}
              className={cn("transition-[grid-template-rows,opacity,margin] duration-200 ease-out", !showAll && "-mt-4")}
            >
              <Section
                title={<>Across {customer ? `${customer}'s` : "the requester's"} projects</>}
                icon={BarChart3}
                aside={<span className="text-xs text-muted-foreground">peak in the window</span>}
              >
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-3">
                  {ranked.map((c) => (
                    <RankingCard key={c.template} cue={c} busy={busy} onLink={onLink} />
                  ))}
                </div>
              </Section>
            </Collapse>
          )}

          {quiet.length > 0 && (
            <Collapse
              open={showAll}
              className={cn("transition-[grid-template-rows,opacity,margin] duration-200 ease-out", !showAll && "-mt-4")}
            >
              <Quiet cues={quiet} />
            </Collapse>
          )}
        </>
      )}
      </div>,
  );
}

type CatalogResource = {
  id: string;
  name: string;
  project_id: string;
  status: string;
  detail: string;
};

const RESOURCE_ENDPOINT: Record<ResourceKind, string> = {
  server: "/api/infra/servers",
  volume: "/api/infra/volumes",
  network: "/api/infra/networks",
};

function toCatalogResource(kind: ResourceKind, row: ServerOut | VolumeOut | NetworkOut): CatalogResource {
  if (kind === "server") {
    const s = row as ServerOut;
    return { id: s.id, name: s.name, project_id: s.project_id, status: s.status, detail: s.flavor };
  }
  if (kind === "volume") {
    const v = row as VolumeOut;
    return {
      id: v.id,
      name: v.name,
      project_id: v.project_id,
      status: v.status,
      detail: `${v.size_gb} GB ${v.volume_type}`.trim(),
    };
  }
  const n = row as NetworkOut;
  return { id: n.id, name: n.name, project_id: n.project_id, status: n.status, detail: n.description };
}

function ResourcePicker({
  busy,
  checkedIds,
  ticketProjectIds,
  onSelect,
}: {
  busy: boolean;
  checkedIds: Set<string>;
  ticketProjectIds: Set<string>;
  onSelect: OnLink;
}) {
  const [kind, setKind] = useState<ResourceKind>("server");
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<CatalogResource | null>(null);
  const [open, setOpen] = useState(false);
  const [catalog, setCatalog] = useState<Partial<Record<ResourceKind, CatalogResource[]>>>({});
  const [loading, setLoading] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const projects = useProjects(true);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (catalog[kind] !== undefined) return;
    let active = true;
    setLoading(true);
    setLoadFailed(false);
    api
      .get<(ServerOut | VolumeOut | NetworkOut)[]>(RESOURCE_ENDPOINT[kind])
      .then((rows) => {
        if (!active) return;
        setCatalog((prev) => ({
          ...prev,
          [kind]: rows.map((row) => toCatalogResource(kind, row)),
        }));
      })
      .catch(() => {
        if (active) setLoadFailed(true);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [catalog, kind]);

  useEffect(() => {
    const onPointerDown = (e: PointerEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, []);

  const items = catalog[kind] ?? [];
  const matches = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const list = !needle
      ? items
      : items.filter((item) => {
          const proj = (projects[item.project_id] ?? "").toLowerCase();
          return (
            item.name.toLowerCase().includes(needle) ||
            item.id.toLowerCase().includes(needle) ||
            proj.includes(needle) ||
            item.status.toLowerCase().includes(needle) ||
            item.detail.toLowerCase().includes(needle)
          );
        });
    return [...list].sort((a, b) => {
      const aInTicket = ticketProjectIds.has(a.project_id) ? 0 : 1;
      const bInTicket = ticketProjectIds.has(b.project_id) ? 0 : 1;
      if (aInTicket !== bInTicket) return aInTicket - bInTicket;
      return (a.name || a.id).localeCompare(b.name || b.id);
    });
  }, [items, projects, query, ticketProjectIds]);

  const submitId = picked?.id ?? query.trim();
  const submitLabel = picked?.name || submitId;

  const choose = (item: CatalogResource) => {
    setPicked(item);
    setQuery(item.name || item.id);
    setOpen(false);
  };

  const clear = () => {
    setPicked(null);
    setQuery("");
  };

  return (
    <form
      className="flex flex-col gap-2.5 rounded-lg border border-border bg-card px-3.5 py-3 shadow-xs"
      onSubmit={(e) => {
        e.preventDefault();
        if (!submitId) return;
        setOpen(false);
        onSelect({ kind, resource_id: submitId, resource: submitLabel });
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-baseline gap-2">
          <label htmlFor="cue-resource" className="text-sm font-semibold">
            Check another resource
          </label>
          <span className="text-xs text-muted-foreground">Run live checks on any server, volume, or network</span>
        </div>
        {picked && (
          <span className="inline-flex items-center gap-1.5 rounded bg-muted px-2 py-0.5 text-xs text-muted-foreground">
            <Check aria-hidden className="size-3 text-ok" />
            <span className="font-medium text-foreground">{picked.name || picked.id}</span>
            {projects[picked.project_id] && <span>· {projects[picked.project_id]}</span>}
            <code className="font-mono text-[11px] opacity-75">{picked.id.slice(0, 8)}</code>
          </span>
        )}
      </div>
      <div className="flex flex-wrap items-start gap-2">
        <Select
          value={kind}
          onValueChange={(v) => {
            setKind(v as ResourceKind);
            setPicked(null);
            setQuery("");
          }}
        >
          <SelectTrigger aria-label="Resource kind" className="w-32">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {KINDS.map((k) => (
              <SelectItem key={k} value={k}>
                {k}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div ref={wrapRef} className="relative min-w-0 flex-1 sm:max-w-96">
          <Search aria-hidden className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
          <Input
            id="cue-resource"
            role="combobox"
            aria-expanded={open}
            aria-controls="cue-resource-listbox"
            autoComplete="off"
            placeholder={`Search ${kind}s by name, project, or paste ID…`}
            className="pr-8 pl-8"
            value={query}
            onFocus={() => setOpen(true)}
            onChange={(e) => {
              setQuery(e.target.value);
              setPicked(null);
              setOpen(true);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") setOpen(false);
            }}
          />
          {query && (
            <button
              type="button"
              aria-label="Clear resource search"
              className="absolute top-2 right-2 rounded p-0.5 text-muted-foreground hover:text-foreground"
              onClick={() => {
                clear();
                setOpen(true);
              }}
            >
              <X aria-hidden className="size-3.5" />
            </button>
          )}
          {open && (
            <div
              id="cue-resource-listbox"
              role="listbox"
              className="absolute top-full left-0 z-30 mt-1 w-full overflow-hidden rounded-md border border-border bg-popover shadow-lg"
            >
              {loading ? (
                <div className="px-3 py-2.5 text-xs text-muted-foreground">Loading {kind}s…</div>
              ) : loadFailed ? (
                <div className="px-3 py-2.5 text-xs text-muted-foreground">
                  Couldn&apos;t load {kind} list — you can still paste a Resource ID and click Check it.
                </div>
              ) : matches.length === 0 ? (
                <div className="px-3 py-2.5 text-xs text-muted-foreground">
                  {items.length === 0
                    ? `No ${kind}s available.`
                    : `No ${kind}s match "${query.trim()}". You can still paste an ID directly.`}
                </div>
              ) : (
                <>
                  <div className="border-b border-border bg-muted/30 px-3 py-1.5 text-[11px] text-muted-foreground">
                    {query.trim()
                      ? `Showing ${matches.length} of ${items.length} ${kind}s`
                      : `${items.length} ${kind}${items.length === 1 ? "" : "s"} across all projects`}
                  </div>
                  <div className="max-h-60 overflow-y-auto p-1">
                    {matches.map((item) => {
                      const alreadyChecked = checkedIds.has(item.id);
                      const selected = picked?.id === item.id;
                      const projectName = projects[item.project_id];
                      return (
                        <button
                          key={item.id}
                          type="button"
                          role="option"
                          aria-selected={selected}
                          className={cn(
                            "flex w-full items-center justify-between gap-2 rounded-sm px-2.5 py-2 text-left text-sm transition-colors hover:bg-accent hover:text-accent-foreground",
                            selected && "bg-accent/70",
                          )}
                          onClick={() => choose(item)}
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <span className="truncate font-medium">{item.name || item.id}</span>
                              <StatusBadge status={item.status} />
                              {alreadyChecked && (
                                <span className="text-[11px] text-muted-foreground">checked</span>
                              )}
                            </div>
                            <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                              {projectName && <span>{projectName}</span>}
                              {item.detail && <span>· {item.detail}</span>}
                              <code className="font-mono text-[11px] opacity-75">· {item.id.slice(0, 8)}</code>
                            </div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </>
              )}
            </div>
          )}
        </div>
        <Button type="submit" size="sm" variant="outline" disabled={busy || !submitId}>
          Check it
        </Button>
      </div>
    </form>
  );
}

export default function CuesPanel({ cues, customer }: { cues: Cues; customer: string | null }) {
  const { runs, latest, failed, busy, refusal, load, recheck, link } = cues;
  const [pickerReset, setPickerReset] = useState(0);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    try {
      setShowAll(localStorage.getItem("cues.showAll") === "1");
    } catch {}
  }, []);

  const toggleAll = () => {
    setShowAll((on) => {
      try {
        localStorage.setItem("cues.showAll", on ? "0" : "1");
      } catch {}
      return !on;
    });
  };

  if (failed) return <ErrorState compact title="The cloud checks didn't load" onRetry={() => void load()} />;
  if (runs === null) return <LoadingState rows={2} label="Loading cloud checks" />;

  const earlier = runs.slice(0, -1).reverse();
  const checkedIds = new Set((latest?.resources ?? []).map((r) => r.resource_id).filter(Boolean));
  const ticketProjectIds = new Set((latest?.resources ?? []).map((r) => r.project_id).filter(Boolean));
  const onLink: OnLink = (t) => void link(t).then((ok) => ok && setPickerReset((n) => n + 1));

  return (
    <div className="flex flex-col gap-5">
      {refusal && (
        <Alert variant="danger">
          <AlertDescription>{refusal}</AlertDescription>
        </Alert>
      )}

      {latest && latest.outcome !== "running" && (
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={toggleAll}>
            {showAll ? "Show only what needs a look" : "Show all checks"}
          </Button>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => void recheck()}>
            <RefreshCw aria-hidden className={cn(busy && "motion-safe:animate-spin")} /> Re-check
          </Button>
        </div>
      )}

      <ResourcePicker
        key={pickerReset}
        busy={busy}
        checkedIds={checkedIds}
        ticketProjectIds={ticketProjectIds}
        onSelect={onLink}
      />

      {latest ? (
        <RunView run={latest} customer={customer} busy={busy} onLink={onLink} showAll={showAll} />
      ) : (
        <p className="text-sm text-muted-foreground">No cloud checks yet. They run when the ticket reaches a team.</p>
      )}

      {runs.some((r) => r.outcome === "running") && (
        <Button variant="outline" size="sm" className="self-start" disabled={busy} onClick={() => void load()}>
          <RefreshCw aria-hidden /> Refresh
        </Button>
      )}

      {earlier.length > 0 && (
        <Disclosure
          showChevron
          className="rounded-md border border-border"
          summaryClassName="flex min-h-11 w-full items-center gap-2 rounded-md px-3 text-sm text-muted-foreground transition-colors duration-150 hover:bg-muted/40 hover:text-foreground"
          bodyClassName="flex flex-col gap-6 border-t border-border p-3"
          summary={
            <>
              <History aria-hidden className="size-4" />
              <span>{earlier.length === 1 ? "1 earlier check" : `${earlier.length} earlier checks`}</span>
            </>
          }
        >
          {earlier.map((run) => (
            <RunView key={run.id} run={run} customer={customer} busy={busy} onLink={onLink} showAll={showAll} collapsible />
          ))}
        </Disclosure>
      )}
    </div>
  );
}
