"use client";

// Reassign a ticket with a reason (F2 · Reassign dialog 9-442).

import { useEffect, useState } from "react";
import Modal from "@/components/Modal";
import { ApiError, api } from "@/lib/api";
import { useTags } from "@/lib/tags";
import { TagSelect } from "@/components/TagSelect";
import type { AssignedTicketOut, ReassignIn, ReassignOptionsOut, ReassignReason } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { DepartmentPicker, teamNodes } from "@/components/DepartmentPicker";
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
    case "no_active_category":
      return "That team has no active category, so it can't take this ticket. Pick another team.";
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
    tags?: string[];
    version: number;
  };
}) {
  const initialTags =
    ticket.tags && ticket.tags.length > 0 ? ticket.tags : ticket.category ? [ticket.category] : [];
  const [toTeam, setToTeam] = useState(ticket.team ?? "");
  const [toUser, setToUser] = useState("");
  const [toCategory, setToCategory] = useState("");
  const [toTags, setToTags] = useState<string[]>(initialTags);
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
    setToTags(ticket.tags && ticket.tags.length > 0 ? ticket.tags : ticket.category ? [ticket.category] : []);
    setNote("");
    setError(null);
    // Only opening starts over; the ticket being read again does not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const { tags: categories } = useTags();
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
    const chosenPrimary = !takesOver && categoryChoices.length > 1 && toCategory ? toCategory : null;
    const effectiveTags = (() => {
      if (takesOver) return null;
      const base = toTags.length > 0 ? toTags : [];
      if (chosenPrimary) return [chosenPrimary, ...base.filter((t) => t !== chosenPrimary)].slice(0, 3);
      if (moving && newCategory) return [newCategory, ...base.filter((t) => t !== newCategory)].slice(0, 3);
      return base.length > 0 ? base : null;
    })();
    const tagsDiffer =
      effectiveTags !== null &&
      (effectiveTags.length !== initialTags.length || effectiveTags.some((t, i) => t !== initialTags[i]));
    const body: ReassignIn = {
      to_team: !takesOver && moving ? toTeam : null,
      to_user: takesOver ?? (toUser || null),
      to_category: chosenPrimary,
      to_tags: tagsDiffer ? effectiveTags : null,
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
      title={takesOver ? "Take over this ticket" : wrongTeam ? "Send to the right team" : "Reassign"}
      subtitle={`${ticket.subject} · now: ${ticket.team ?? "no team"} / ${ticket.assignee ?? "nobody yet"}`}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy || note.trim().length < noteMin || (wrongTeam && !moving) || (!takesOver && (!target || (categoryChoices.length > 1 && !toCategory)))} onClick={() => void submit()}>
            {takesOver ? "Take over" : "Reassign"}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4 text-sm">
        {takesOver && <p>{ticket.assignee} has this ticket. They are told that you took it and why.</p>}
        {!takesOver && <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">To team</span>
            <DepartmentPicker
              nodes={teamNodes(teams)}
              value={toTeam}
              placeholder="Choose a team…"
              onValueChange={(v) => setToTeam(v)}
            />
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
            <span className="text-xs text-muted-foreground">Primary tag</span>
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

        {!takesOver && (
          <div className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">Tags (optional, up to 3)</span>
            <TagSelect multiple values={toTags} onValuesChange={setToTags} placeholder="Add tag…" />
          </div>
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
