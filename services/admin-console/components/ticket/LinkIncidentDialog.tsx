"use client";

// Links a ticket to an open mass incident.

import { useEffect, useState } from "react";
import Modal, { Labeled } from "@/components/Modal";
import { ApiError, api } from "@/lib/api";
import type { IncidentRowOut } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const REFUSAL: Record<string, string> = {
  already_linked: "This ticket is already linked to another incident.",
  not_open: "That incident has ended. Choose another.",
};

export default function LinkIncidentDialog({
  publicId,
  open,
  onClose,
  onLinked,
}: {
  publicId: string;
  open: boolean;
  onClose: () => void;
  onLinked: (incident: IncidentRowOut) => void;
}) {
  const [incidents, setIncidents] = useState<IncidentRowOut[] | null>(null);
  const [chosen, setChosen] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setChosen("");
    api
      .get<IncidentRowOut[]>("/api/incidents")
      .then((all) => setIncidents(all.filter((i) => i.status === "proposed" || i.status === "confirmed")))
      .catch(() => setError("Couldn't load the incidents. Close this and try again."));
  }, [open]);

  const incident = incidents?.find((i) => i.public_id === chosen);

  const link = async () => {
    if (!incident) return;
    setBusy(true);
    setError(null);
    try {
      await api.post(`/api/incidents/${incident.public_id}/links`, { ticket_ids: [publicId] });
      onLinked(incident);
    } catch (err) {
      setError(err instanceof ApiError ? ((err.code && REFUSAL[err.code]) ?? err.message) : "Couldn't link it. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      title="Link to an incident"
      subtitle="The requester gets the incident's later updates."
      onClose={onClose}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy || !incident} onClick={() => void link()}>
            Link
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3 text-sm">
        {incidents?.length === 0 ? (
          <p>No incident is open.</p>
        ) : (
          <Labeled label="Incident" required>
            <Select value={chosen} onValueChange={(v) => setChosen(v)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="">Choose…</SelectItem>
                {incidents?.map((i) => (
                  <SelectItem key={i.public_id} value={i.public_id}>
                    {i.public_id} · {i.title}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Labeled>
        )}
        {incident?.status === "confirmed" && (
          <p className="text-muted-foreground">This ticket&apos;s resolution clock stops until the incident ends.</p>
        )}
        {error && (
          <p role="alert" className="text-danger">
            {error}
          </p>
        )}
      </div>
    </Modal>
  );
}
