"use client";

// A mass incident in short, for a ticket that belongs to it.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { IncidentStatusChip, StageChip, eta } from "@/components/incidents/chips";
import { Facts } from "@/components/ui/panel";
import { ErrorState, LoadingState } from "@/components/ui/states";
import { api } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import type { IncidentDetailOut } from "@/lib/types/generated";

export default function IncidentSummary({ publicId }: { publicId: string }) {
  const [incident, setIncident] = useState<IncidentDetailOut | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    api
      .get<IncidentDetailOut>(`/api/incidents/${publicId}`)
      .then(setIncident)
      .catch(() => setFailed(true));
  }, [publicId]);

  useEffect(load, [load]);

  if (failed) return <ErrorState title="Couldn't load this incident." onRetry={load} />;
  if (!incident) return <LoadingState rows={3} label="Loading the incident" />;
  const latest = incident.broadcasts[0];

  return (
    <div className="flex flex-col gap-3">
      <Facts termWidth="112px">
        <dt className="text-muted-foreground">Status</dt>
        <dd className="flex flex-wrap gap-1.5">
          <IncidentStatusChip status={incident.status} />
          {incident.status === "confirmed" && <StageChip stage={incident.stage} />}
        </dd>
        {incident.service && (
          <>
            <dt className="text-muted-foreground">Service</dt>
            <dd>{incident.service}</dd>
          </>
        )}
        <dt className="text-muted-foreground">Expected fix</dt>
        <dd>{eta(incident.eta, incident.eta_unknown)}</dd>
        <dt className="text-muted-foreground">Tickets</dt>
        <dd className="num">{incident.ticket_count}</dd>
        <dt className="text-muted-foreground">Last update</dt>
        <dd className="break-words">
          {latest ? (
            <>
              {latest.body_en_masked || latest.body_vi_masked}
              <span className="text-muted-foreground"> · {relativeTime(latest.sent_at)}</span>
            </>
          ) : (
            "None yet"
          )}
        </dd>
        {incident.resolution_note_masked && (
          <>
            <dt className="text-muted-foreground">How it ended</dt>
            <dd className="break-words">{incident.resolution_note_masked}</dd>
          </>
        )}
      </Facts>
      <Link href={`/incidents/${incident.public_id}`} className="text-sm text-primary hover:underline">
        Open the incident
      </Link>
    </div>
  );
}
