"use client";

// A ticket's cues (F17 §o, FR-F17-021): what needs a look first, the ticket-wide facts, each
// resource's state and metrics, the requester's busiest resources, and a control to link one.

import { useCallback, useEffect, useState } from "react";
import {
  History,
  CircleAlert,
  CircleCheck,
  ExternalLink,
  HardDrive,
  Link2,
  Network,
  RefreshCw,
  Server,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { dateTime, relativeTime } from "@/lib/format";
import {
  KINDS,
  METRICS,
  RANKINGS,
  TICKET_WIDE,
  clock,
  concern,
  nameOf,
  num,
  rows,
  text,
  unread,
  type Concern,
  type Row,
} from "@/lib/cues";
import type { CueOut, CueRunOut, ResourceKind, TicketCuesOut, TicketResourceOut } from "@/lib/types/generated";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { ErrorState, LoadingState } from "@/components/ui/states";
import { cn } from "@/lib/utils";

const REFUSAL: Record<string, string> = {
  infra_not_found: "The cloud has no such resource.",
  infra_backend_unavailable: "The cloud did not answer. Try again.",
};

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

function outcomeText(run: CueRunOut, customer: string | null): string {
  switch (run.outcome) {
    case "running":
      return "Checking the cloud…";
    case "done":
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

function SectionTitle({ children, aside }: { children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <h3 className="eyebrow text-foreground/70">{children}</h3>
      {aside}
    </div>
  );
}

/** A bar for a 0–1 ratio, with a tick at its peak. */
function Meter({ value, peak, label }: { value: number; peak?: number; label: string }) {
  const clamp = (n: number) => Math.max(0, Math.min(1, n)) * 100;
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(clamp(value))}
      className="relative h-1.5 w-full overflow-hidden rounded-full bg-muted"
    >
      <div className="h-full rounded-full bg-primary/70" style={{ width: `${clamp(value)}%` }} />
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
    const tone = concern(cue);
    return tone ? { cue, tone, about } : null;
  };
  const all = [
    ...run.overview.map((c) => of(c, null)),
    ...run.resources.flatMap((r) => r.cues.map((c) => of(c, r.name))),
  ].filter((i): i is Item => i !== null);
  return all.sort((a, b) => (a.tone === b.tone ? 0 : a.tone === "danger" ? -1 : 1));
}

function Attention({ items, busy, onLink }: { items: Item[]; busy: boolean; onLink: OnLink }) {
  return (
    <ul className="flex flex-col gap-2" aria-label="Needs a look">
      {items.map(({ cue, tone, about }, i) => {
        const { icon: Icon, ink, soft } = CONCERN[tone];
        const targets = Object.values(cue.evidence)
          .flatMap((v) => (Array.isArray(v) ? v : []))
          .map((r) => (typeof r === "object" && r !== null ? linkable(r as Row) : null))
          .filter((t): t is Linkable => t !== null);
        return (
          <li key={`${cue.template}:${about}:${i}`} className={cn("flex items-start gap-3 rounded-md border px-3 py-2", soft)}>
            <Icon aria-hidden className={cn("mt-0.5 size-4 shrink-0", ink)} />
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <p className="text-sm">
                <span className="font-medium">
                  {unread(cue) ? `${UNREAD[cue.status]}: ` : ""}
                  {nameOf(cue)}
                  {about && <span className="font-normal text-muted-foreground"> · {about}</span>}
                </span>
                <span className="block text-foreground/90">{cue.summary}</span>
              </p>
              {targets.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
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

// ── ticket-wide facts ──

function factValue(cue: CueOut): React.ReactNode {
  const ev = cue.evidence;
  switch (cue.template) {
    case "context.account":
      return (
        <span className="flex flex-wrap items-center gap-1.5">
          <span>{text(ev.customer) ?? "No customer"}</span>
          {text(ev.tier) && <Badge variant="brand">{text(ev.tier)}</Badge>}
          <Badge variant={ev.enabled === false ? "danger" : "ok"}>{ev.enabled === false ? "disabled" : "active"}</Badge>
        </span>
      );
    case "context.health": {
      const down = Array.isArray(ev.down) ? ev.down.length : 0;
      const incidents = Array.isArray(ev.incidents) ? ev.incidents.length : 0;
      return (
        <span className="flex flex-wrap items-center gap-1.5">
          <span className="num">
            {down} of {num(ev.services) ?? "?"} services down
          </span>
          {incidents > 0 && <Badge variant="danger">{incidents} open incident{incidents === 1 ? "" : "s"}</Badge>}
        </span>
      );
    }
    default:
      return cue.summary;
  }
}

function Facts({ cues }: { cues: CueOut[] }) {
  if (cues.length === 0) return null;
  return (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-2 rounded-md border border-border px-3 py-2.5 text-sm sm:grid-cols-[8.5rem_1fr]">
      {cues.map((cue) => (
        <div key={cue.template} className="contents">
          <dt className="text-muted-foreground">{nameOf(cue)}</dt>
          <dd className="min-w-0 break-words">{factValue(cue)}</dd>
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
  return (
    <div className="flex min-w-0 flex-col gap-1.5 rounded-md border border-border px-3 py-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted-foreground">{nameOf(cue)}</span>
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

function Detail({ cue }: { cue: CueOut }) {
  const ev = cue.evidence;
  switch (cue.template) {
    case "server.alerts":
    case "volume.alerts":
    case "network.alerts":
      return (
        <ul className="flex flex-col gap-1">
          {rows(ev, "alerts").map((a, i) => (
            <li key={i} className="flex flex-wrap items-center gap-2">
              <Badge variant={a.severity === "critical" ? "danger" : "warn"}>{text(a.severity) ?? "alert"}</Badge>
              <span className="font-medium">{text(a.name)}</span>
              <span className="text-muted-foreground">since {clock(a.starts_at)}</span>
              {text(a.summary) && <span className="w-full text-foreground/80">{text(a.summary)}</span>}
            </li>
          ))}
        </ul>
      );
    case "context.changes":
      return (
        <ul className="flex flex-col gap-1">
          {rows(ev, "changes").map((c, i) => (
            <li key={i} className="flex flex-wrap items-center gap-2">
              <span className="num text-muted-foreground">{clock(c.at)}</span>
              <span className="font-medium">{text(c.action)}</span>
              <span className="text-muted-foreground">by {text(c.user) ?? "?"}</span>
              <Badge variant={c.outcome === "failure" ? "danger" : "ok"}>
                {c.outcome === "failure" ? `failed ${num(c.status) ?? ""}` : "done"}
              </Badge>
            </li>
          ))}
        </ul>
      );
    case "context.quota": {
      const quotas = rows(ev, "quotas").filter((q) => (num(q.limit) ?? -1) > 0);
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
    case "server.console":
      return (
        <details>
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">{cue.summary}</summary>
          <pre className="mt-1.5 max-h-48 overflow-auto rounded-sm bg-muted px-2 py-1.5 text-xs leading-5">
            {(Array.isArray(ev.lines) ? ev.lines : []).join("\n")}
          </pre>
        </details>
      );
    default:
      return <span>{cue.summary}</span>;
  }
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
  return (
    <article className="flex flex-col gap-3 rounded-md border border-border bg-card p-3 sm:p-4">
      <header className="flex flex-wrap items-center gap-2">
        <Icon aria-hidden className="size-4 text-muted-foreground" />
        <h4 className="text-sm font-semibold">{resource.name}</h4>
        {state && <Badge variant={state === "ACTIVE" || state === "in-use" || state === "available" ? "ok" : "danger"}>{state}</Badge>}
        <span className="text-xs text-muted-foreground">
          {resource.kind}, {sourceText(resource)}
        </span>
      </header>
      {tiles.length > 0 && <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">{tiles.map((c) => <Tile key={c.template} cue={c} />)}</div>}
      {details.length > 0 && (
        <dl className="grid grid-cols-1 gap-x-4 gap-y-2 text-sm sm:grid-cols-[8.5rem_1fr]">
          {details.map((cue) => {
            const tone = concern(cue);
            return (
              <div key={cue.template} className="contents">
                <dt className={cn("flex items-center gap-1.5", tone ? CONCERN[tone].ink : "text-muted-foreground")}>
                  {tone && (() => {
                    const ToneIcon = CONCERN[tone].icon;
                    return <ToneIcon aria-label={tone === "danger" ? "Problem" : "Worth a look"} className="size-3.5 shrink-0" />;
                  })()}
                  {nameOf(cue)}
                </dt>
                <dd className="flex min-w-0 items-start justify-between gap-2 break-words">
                  <div className="min-w-0 flex-1">{unread(cue) ? `${UNREAD[cue.status]}: ${cue.summary}` : <Detail cue={cue} />}</div>
                  <QueryLink href={cue.link} />
                </dd>
              </div>
            );
          })}
        </dl>
      )}
    </article>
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
    <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
      <CircleCheck aria-hidden className="size-3.5 text-ok" />
      Found nothing:
      {names.map((n) => (
        <span key={n} className="rounded-sm bg-muted px-1.5 py-0.5">
          {n}
        </span>
      ))}
    </p>
  );
}

function RunView({ run, customer, busy, onLink }: { run: CueRunOut; customer: string | null; busy: boolean; onLink: OnLink }) {
  const items = itemsOf(run);
  const wide = run.overview.filter((c) => TICKET_WIDE.has(c.template) && c.status !== "empty");
  const ranked = run.overview.filter((c) => RANKINGS[c.template] && c.status === "ok");
  const quiet = [...run.overview, ...run.resources.flatMap((r) => r.cues)].filter(
    (c) => c.status === "empty" && !METRICS[c.template],
  );
  const failed = run.outcome === "failed" || run.outcome === "scope_unavailable";
  return (
    <div className="flex flex-col gap-5">
      <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
        <span className={cn("font-medium", failed && "text-danger")}>{outcomeText(run, customer)}</span>
        <span className="text-xs text-muted-foreground" title={dateTime(run.started_at)}>
          {relativeTime(run.started_at)}
        </span>
      </p>

      {run.outcome !== "running" && !failed && (
        <section className="flex flex-col gap-2">
          <SectionTitle>Needs a look</SectionTitle>
          {items.length > 0 ? (
            <Attention items={items} busy={busy} onLink={onLink} />
          ) : (
            <p className="flex items-center gap-2 rounded-md border border-ok/30 bg-ok-soft/60 px-3 py-2 text-sm">
              <CircleCheck aria-hidden className="size-4 text-ok" />
              No alert, stopped resource, failed change or fault in these checks.
            </p>
          )}
        </section>
      )}

      {wide.length > 0 && (
        <section className="flex flex-col gap-2">
          <SectionTitle>Account and cloud</SectionTitle>
          <Facts cues={wide} />
        </section>
      )}

      {run.resources.length > 0 && (
        <section className="flex flex-col gap-2">
          <SectionTitle>Resources</SectionTitle>
          {run.resources.map((r) => (
            <ResourceCard key={r.resource_id} resource={r} />
          ))}
        </section>
      )}

      {ranked.length > 0 && (
        <section className="flex flex-col gap-2">
          <SectionTitle aside={<span className="text-xs text-muted-foreground">peak in the window</span>}>
            Across {customer ? `${customer}'s` : "the requester's"} projects
          </SectionTitle>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {ranked.map((c) => (
              <RankingCard key={c.template} cue={c} busy={busy} onLink={onLink} />
            ))}
          </div>
        </section>
      )}

      <Quiet cues={quiet} />
    </div>
  );
}

export default function CuesPanel({ publicId, customer }: { publicId: string; customer: string | null }) {
  const [runs, setRuns] = useState<CueRunOut[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [kind, setKind] = useState<ResourceKind>("server");
  const [resourceId, setResourceId] = useState("");

  const load = useCallback(async () => {
    try {
      setRuns((await api.get<TicketCuesOut>(`/api/tickets/${publicId}/cues`)).runs);
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [publicId]);

  useEffect(() => {
    void load();
  }, [load]);

  const link = async (target: { kind: ResourceKind; resource_id: string }) => {
    setBusy(true);
    setRefusal(null);
    try {
      await api.post(`/api/tickets/${publicId}/cues/resources`, { kind: target.kind, resource_id: target.resource_id });
      setResourceId("");
      await load();
    } catch (err) {
      setRefusal(
        err instanceof ApiError ? (err.code && REFUSAL[err.code]) || err.message : "That didn't go through. Try again.",
      );
    } finally {
      setBusy(false);
    }
  };

  if (failed) return <ErrorState compact title="The cloud checks didn't load" onRetry={() => void load()} />;
  if (runs === null) return <LoadingState rows={2} label="Loading cloud checks" />;

  const latest = runs.at(-1);
  const earlier = runs.slice(0, -1).reverse();
  const onLink: OnLink = (t) => void link(t);

  return (
    <div className="flex flex-col gap-5">
      {refusal && (
        <Alert variant="danger">
          <AlertDescription>{refusal}</AlertDescription>
        </Alert>
      )}

      {latest ? (
        <RunView run={latest} customer={customer} busy={busy} onLink={onLink} />
      ) : (
        <p className="text-sm text-muted-foreground">No cloud checks yet. They run when the ticket reaches a team.</p>
      )}

      {runs.some((r) => r.outcome === "running") && (
        <Button variant="outline" size="sm" className="self-start" disabled={busy} onClick={() => void load()}>
          <RefreshCw aria-hidden /> Refresh
        </Button>
      )}

      {earlier.length > 0 && (
        <details className="group rounded-md border border-border">
          <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-3 text-sm text-muted-foreground hover:text-foreground [&::-webkit-details-marker]:hidden">
            <History aria-hidden className="size-4" />
            {earlier.length === 1 ? "1 earlier check" : `${earlier.length} earlier checks`}
          </summary>
          <div className="flex flex-col gap-6 border-t border-border p-3">
            {earlier.map((run) => (
              <RunView key={run.id} run={run} customer={customer} busy={busy} onLink={onLink} />
            ))}
          </div>
        </details>
      )}

      <form
        className="flex flex-col gap-2 rounded-md border border-dashed border-border p-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (resourceId.trim()) void link({ kind, resource_id: resourceId.trim() });
        }}
      >
        <label htmlFor="cue-resource" className="text-sm font-medium">
          Check another resource
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Select value={kind} onValueChange={(v) => setKind(v as ResourceKind)}>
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
          <Input
            id="cue-resource"
            placeholder="Resource ID"
            className="min-w-0 flex-1 sm:max-w-80"
            value={resourceId}
            onChange={(e) => setResourceId(e.target.value)}
          />
          <Button type="submit" size="sm" variant="outline" disabled={busy || !resourceId.trim()}>
            Check it
          </Button>
        </div>
      </form>
    </div>
  );
}
