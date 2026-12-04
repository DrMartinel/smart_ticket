"use client";

// Reassign a ticket with a reason (F2 · Reassign dialog 9-442).

import { useEffect, useState } from "react";
import Modal from "@/components/Modal";
import { ApiError, api } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import type { AssignedTicketOut, ReassignIn, ReassignOptionsOut, ReassignReason } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";

const REASONS: { code: ReassignReason; label: string }[] = [
  { code: "wrong_team", label: "Wrong team" },
  { code: "workload", label: "Workload" },
  { code: "skill", label: "Skill" },
  { code: "leave", label: "Leave" },
  { code: "escalation", label: "Escalation" },
  { code: "requester_request", label: "Requester request" },
  { code: "other", label: "Other" },
];

function refusal(err: unknown, noteMin: number): string {
  if (!(err instanceof ApiError)) return "Couldn't reassign.";
  switch (err.code) {
    case "lead_required":
      return "Only the owner, the team lead or a manager can give this ticket away.";
    case "reason_required":
      return `Write a note of at least ${noteMin} characters.`;
    case "version_conflict":
      return "The ticket changed meanwhile. Close this and try again.";
    case "user_not_in_team":
      return "That person isn't an active member of the team.";
    case "category_required":
      return "Pick which of the team's categories the ticket moves to.";
    default:
      return err.message;
  }
}

export default function ReassignDialog({
  open,
  onClose,
  onDone,
  ticket,
  options,
  takesOver = null,
  wrongTeam = false,
}: {
  open: boolean;
  // The teams this person may give the ticket to.
  options: ReassignOptionsOut;
  // The person taking over the ticket's review from its owner, if that is what this is.
  takesOver?: string | null;
  // Opened to send the ticket to the team it belongs to.
  wrongTeam?: boolean;
  onClose: () => void;
  onDone: (result: AssignedTicketOut) => void;
  ticket: {
    public_id: string;
    subject: string;
    team: string | null;
    assignee: string | null;
    category: string | null;
    version: number;
  };
}) {
  const [toTeam, setToTeam] = useState(ticket.team ?? "");
  const [toUser, setToUser] = useState("");
  const [toCategory, setToCategory] = useState("");
  const [reason, setReason] = useState<ReassignReason>("workload");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const { teams, note_min_chars: noteMin } = options;

  useEffect(() => {
    if (!open) return;
    setToTeam(!wrongTeam && teams.some((t) => t.slug === ticket.team) ? (ticket.team ?? "") : "");
    setReason(wrongTeam ? "wrong_team" : "workload");
    setToUser("");
    setNote("");
    setError(null);
    // Only opening starts over; the ticket being read again does not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const { categories } = useCategories();
  const categoryName = (slug: string | null) => categories.find((c) => c.slug === slug)?.name ?? slug ?? "none";
  const target = teams.find((t) => t.slug === toTeam);
  const moving = !!target && toTeam !== ticket.team;
  const categoryChoices = target?.categories ?? [];
  const newCategory = categoryChoices.length === 1 ? categoryChoices[0] : toCategory;

  useEffect(() => {
    setToCategory("");
    setToUser("");
  }, [toTeam]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    const body: ReassignIn = {
      to_team: !takesOver && moving ? toTeam : null,
      to_user: takesOver ?? (toUser || null),
      to_category: !takesOver && categoryChoices.length > 1 && toCategory ? toCategory : null,
      reason_code: reason,
      note,
      expected_version: ticket.version,
    };
    try {
      onDone(await api.post<AssignedTicketOut>(`/api/tickets/${encodeURIComponent(ticket.public_id)}/reassign`, body));
    } catch (err) {
      setError(refusal(err, noteMin));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={takesOver ? "Take over this ticket" : wrongTeam ? "Send to the right team" : "Give to someone else"}
      subtitle={`${ticket.subject} · now: ${ticket.team ?? "no team"} / ${ticket.assignee ?? "nobody yet"}`}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy || note.trim().length < noteMin || (wrongTeam && !moving) || (!takesOver && (!target || (categoryChoices.length > 1 && !toCategory)))} onClick={() => void submit()}>
            {takesOver ? "Take over" : "Give"}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4 text-sm">
        {takesOver && <p>{ticket.assignee} has this ticket. They are told that you took it and why.</p>}
        {!takesOver && <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">To team</span>
            <Select value={toTeam} onValueChange={(v) => setToTeam(v)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(wrongTeam || !teams.some((t) => t.slug === ticket.team)) && <SelectItem value="">Choose a team…</SelectItem>}
                {teams.map((t) => (
                  <SelectItem key={t.slug} value={t.slug}>
                    {t.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">To person</span>
            <Select value={toUser} onValueChange={(v) => setToUser(v)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="">Next free person in the team</SelectItem>
                {(target?.members ?? []).map((m) => (
                  <SelectItem key={m} value={m}>
                    {m}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
        </div>}

        {!takesOver && categoryChoices.length > 1 && (
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">New type</span>
            <Select value={toCategory} onValueChange={(v) => setToCategory(v)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="">Choose…</SelectItem>
                {categoryChoices.map((c) => (
                  <SelectItem key={c} value={c}>
                    {categoryName(c)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
        )}

        <fieldset>
          <legend className="pb-2 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">Why</legend>
          <RadioGroup value={reason} onValueChange={(next) => setReason(next as typeof reason)} className="gap-2">
            {REASONS.map((r) => (
              <label key={r.code} className="flex items-center gap-2">
                <RadioGroupItem value={r.code} />
                <span>{r.label}</span>
              </label>
            ))}
          </RadioGroup>
        </fieldset>

        <label className="flex flex-col gap-1">
          <span className="text-xs text-muted-foreground">Note (at least {noteMin} characters; personal data is masked before saving)</span>
          <Textarea className="min-h-[72px]" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
        </label>

        {!takesOver && moving && newCategory && newCategory !== ticket.category && (
          <p className="rounded-md bg-warn-soft px-3 py-2 text-warn">
            The type changes from {categoryName(ticket.category)} to {categoryName(newCategory)}.
          </p>
        )}
        {error && <p className="rounded-md bg-danger-soft px-3 py-2 text-danger">{error}</p>}
      </div>
    </Modal>
  );
}
