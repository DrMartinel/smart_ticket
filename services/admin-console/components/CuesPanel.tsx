"use client";

// A ticket's cues (F17 §o, FR-F17-021): each run's outcome in words, each cue's summary, status and
// query link, and a control to link a resource, whose checks run as the person's own read (UC-F17-13).

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type {
  CueOut,
  CueRunOut,
  CueStatus,
  ResourceKind,
  TicketCuesOut,
  TicketResourceOut,
} from "@/lib/types/generated";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { ErrorState, LoadingState } from "@/components/ui/states";

const STATUS: Record<CueStatus, { label: string; tone: Tone }> = {
  ok: { label: "Found", tone: "info" },
  empty: { label: "Nothing found", tone: "neutral" },
  refused: { label: "Refused", tone: "warn" },
  unavailable: { label: "Unavailable", tone: "danger" },
  cut: { label: "Cut short", tone: "warn" },
};

const KINDS: ResourceKind[] = ["server", "volume", "network"];

const REFUSAL: Record<string, string> = {
  infra_not_found: "The cloud has no such resource.",
  infra_backend_unavailable: "The cloud did not answer. Try again.",
};

type Linkable = { kind: ResourceKind; resource_id: string; resource: string };

function time(iso: string | null): string {
  return iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "?";
}

function outcomeText(run: CueRunOut, customer: string | null): string {
  switch (run.outcome) {
    case "running":
      return "Checking the cloud…";
    case "done":
      if (run.started_by) return `Linked by ${run.started_by}`;
      return run.at_report ? "Checked when the requester filed it from the Help Box" : "Checked when the ticket reached the team";
    case "overview":
      return `No resource named in this ticket. What stood out in ${customer ? `${customer}'s` : "the requester's"} projects, ${time(run.window_start)}–${time(run.window_end)}`;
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
      return `named in the ticket as "${resource.token}"`;
    case "attached":
      return "attached to a server the ticket names";
    case "every_server":
      return "one of the requester's few servers";
    case "picked":
      return "picked by the requester in the chat";
    case "linked":
      return "linked from this page";
    case "help_box":
      return "filed about from the cloud console's Help Box";
  }
}

/** The resources an overview cue's rows name with an ID, which a person may link. */
function linkables(cue: CueOut): Linkable[] {
  return Object.values(cue.evidence)
    .flatMap((rows) => (Array.isArray(rows) ? rows : []))
    .filter(
      (row): row is Linkable =>
        typeof row === "object" && row !== null && typeof row.resource_id === "string" && KINDS.includes(row.kind),
    );
}

function Cue({ cue, busy, onLink }: { cue: CueOut; busy: boolean; onLink?: (target: Linkable) => void }) {
  const status = STATUS[cue.status];
  const targets = onLink ? linkables(cue) : [];
  return (
    <li className="flex flex-col gap-1 py-1.5 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <span className="min-w-0 flex-1">{cue.summary}</span>
        <span className="flex shrink-0 items-center gap-2">
          <Badge variant={status.tone}>{status.label}</Badge>
          {cue.link && (
            <a href={cue.link} target="_blank" rel="noreferrer" className="text-xs text-primary hover:underline">
              Open query
            </a>
          )}
        </span>
      </div>
      {targets.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {targets.map((t) => (
            <Button key={t.resource_id} variant="outline" size="xs" disabled={busy} onClick={() => onLink?.(t)}>
              Link {t.resource}
            </Button>
          ))}
        </div>
      )}
    </li>
  );
}

/** A set of cues: what was found or went wrong, then a fold of the checks that found nothing. */
function Cues({ cues, busy, onLink }: { cues: CueOut[]; busy: boolean; onLink?: (target: Linkable) => void }) {
  const quiet = cues.filter((c) => c.status === "empty");
  const list = (rows: CueOut[]) => (
    <ul className="divide-y divide-border">
      {rows.map((cue) => (
        <Cue key={cue.template} cue={cue} busy={busy} onLink={onLink} />
      ))}
    </ul>
  );
  return (
    <div className="mt-1">
      {list(cues.filter((c) => c.status !== "empty"))}
      {quiet.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer py-1 text-xs text-muted-foreground hover:text-foreground">
            {quiet.length === 1 ? "1 check found nothing" : `${quiet.length} checks found nothing`}
          </summary>
          {list(quiet)}
        </details>
      )}
    </div>
  );
}

function Run({ run, customer, busy, onLink }: { run: CueRunOut; customer: string | null; busy: boolean; onLink: (t: Linkable) => void }) {
  return (
    <li className="rounded-md border border-border p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-sm font-medium">{outcomeText(run, customer)}</p>
        <span className="text-xs text-muted-foreground">{dateTime(run.started_at)}</span>
      </div>
      {run.overview.length > 0 && (
        <Cues cues={run.overview} busy={busy} onLink={onLink} />
      )}
      {run.resources.map((resource) => (
        <div key={resource.resource_id} className="mt-3">
          <p className="text-sm">
            <span className="font-medium">{resource.name}</span>
            <span className="text-muted-foreground">
              {" "}
              · {resource.kind}, {sourceText(resource)}
            </span>
          </p>
          <Cues cues={resource.cues} busy={busy} />
        </div>
      ))}
    </li>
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
      await api.post(`/api/tickets/${publicId}/cues/resources`, target);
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

  return (
    <div className="flex flex-col gap-3">
      {runs.length === 0 ? (
        <p className="text-sm text-muted-foreground">No cloud checks yet. They run when the ticket reaches a team.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {runs.map((run) => (
            <Run key={run.id} run={run} customer={customer} busy={busy} onLink={(t) => void link(t)} />
          ))}
        </ul>
      )}
      {runs.some((r) => r.outcome === "running") && (
        <Button variant="outline" size="sm" className="self-start" disabled={busy} onClick={() => void load()}>
          Refresh
        </Button>
      )}
      <details className="text-sm">
        <summary className="cursor-pointer text-muted-foreground hover:text-foreground">Check another resource</summary>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Select value={kind} onValueChange={(v) => setKind(v as ResourceKind)}>
            <SelectTrigger aria-label="Resource kind">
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
            aria-label="Resource ID"
            placeholder="Resource ID"
            className="w-64"
            value={resourceId}
            onChange={(e) => setResourceId(e.target.value)}
          />
          <Button size="sm" variant="outline" disabled={busy || !resourceId.trim()} onClick={() => void link({ kind, resource_id: resourceId.trim() })}>
            Check it
          </Button>
        </div>
      </details>
      {refusal && (
        <Alert variant="danger">
          <AlertDescription>{refusal}</AlertDescription>
        </Alert>
      )}
    </div>
  );
}
