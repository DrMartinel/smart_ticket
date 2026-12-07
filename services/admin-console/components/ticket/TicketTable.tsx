"use client";

// Tickets as a table whose status, priority and owner change from the row.

import Link from "next/link";
import { useState } from "react";
import { ChevronDown } from "lucide-react";
import Deadline from "@/components/Deadline";
import PriorityDialog from "@/components/PriorityDialog";
import ReassignDialog from "@/components/ReassignDialog";
import { PriorityChip } from "@/components/SlaBadge";
import StatusChip from "@/components/StatusChip";
import { type OpenTicket, useQuickMove } from "@/components/ticket/useQuickMove";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import type { CurrentUser } from "@/lib/auth";
import { dateTime, relativeTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { TicketMove } from "@/lib/lifecycle";
import { nextStep, ownerText, teamText } from "@/lib/next-step";
import { P, can } from "@/lib/permissions";
import type { ReassignOptionsOut, StaffTicketRow } from "@/lib/types/generated";

const EDIT =
  "inline-flex min-h-8 max-w-full items-center gap-1 rounded-md px-1.5 text-left hover:bg-muted focus-visible:bg-muted disabled:opacity-60";

export default function TicketTable({
  user,
  label,
  rows,
  teams,
  onFollow,
  onOpen,
  onChanged,
  take,
}: {
  user: CurrentUser;
  label: string;
  rows: StaffTicketRow[];
  teams: { slug: string; name: string }[];
  // A plain click on a ticket's link.
  onFollow: (e: React.MouseEvent, id: string) => void;
  onOpen: OpenTicket;
  onChanged: () => void;
  // The button that takes a ticket, when this person may.
  take: (ticket: StaffTicketRow) => React.ReactNode;
}) {
  const { t: tr } = useI18n();
  const toast = useToast();
  const [priorityOf, setPriorityOf] = useState<StaffTicketRow | null>(null);
  const [giving, setGiving] = useState<{ ticket: StaffTicketRow; options: ReassignOptionsOut } | null>(null);
  const [asking, setAsking] = useState(false);

  const give = async (ticket: StaffTicketRow) => {
    setAsking(true);
    try {
      const options = await api.get<ReassignOptionsOut>(`/api/tickets/${ticket.public_id}/reassign-options`);
      if (options.teams.length === 0) toast.info("Only the owner, the team lead or a manager can give this ticket away.");
      else setGiving({ ticket, options });
    } catch {
      toast.error("Couldn't check who may have this ticket. Try again.");
    } finally {
      setAsking(false);
    }
  };

  const done = () => {
    setPriorityOf(null);
    setGiving(null);
    onChanged();
  };

  const head = "px-2 py-2 text-left text-xs font-medium text-muted-foreground";
  return (
    <>
      <table className="w-full table-fixed border-y border-border text-sm">
        <caption className="sr-only">{label}</caption>
        <thead className="border-b border-border">
          <tr>
            <th scope="col" className={head}>{tr("table.ticket")}</th>
            <th scope="col" className={`${head} hidden w-44 md:table-cell`}>{tr("table.status")}</th>
            <th scope="col" className={`${head} hidden w-32 md:table-cell`}>{tr("table.priority")}</th>
            <th scope="col" className={`${head} hidden w-36 lg:table-cell`}>{tr("table.owner")}</th>
            <th scope="col" className={`${head} hidden w-28 xl:table-cell`}>{tr("table.team")}</th>
            <th scope="col" className={`${head} hidden w-32 lg:table-cell`}>{tr("table.deadline")}</th>
            <th scope="col" className={`${head} hidden w-32 2xl:table-cell`}>{tr("table.requester")}</th>
            <th scope="col" className={`${head} hidden w-24 xl:table-cell`}>{tr("table.opened")}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {rows.map((t) => {
            const taking = take(t);
            return (
              <tr key={t.public_id} className="hover:bg-muted/40">
                <td className="px-2 py-2">
                  <Link
                    href={`/tickets/${t.public_id}`}
                    scroll={false}
                    data-ticket={t.public_id}
                    onClick={(e) => onFollow(e, t.public_id)}
                    className="block min-w-0"
                  >
                    <span className="block truncate font-medium" title={t.subject_masked}>
                      {t.reopened_count > 0 && !t.status.is_completed && (
                        <Badge variant="warn" className="mr-2">
                          {tr("table.reopened")}
                        </Badge>
                      )}
                      {t.subject_masked}
                    </span>
                    <span className="mt-0.5 flex flex-wrap gap-x-2 text-xs text-muted-foreground">
                      <span>{nextStep(t, user.username)}</span>
                      <span className="num">{t.public_id}</span>
                      {(t.tags && t.tags.length > 0 ? t.tags : t.category ? [t.category] : []).map((slug, idx) => (
                        <span key={slug} className={idx === 0 ? "font-medium text-foreground/80" : ""}>
                          #{slug}
                        </span>
                      ))}
                      <span className="contents md:hidden">
                        <StatusChip name={t.status.name} color={t.status.color} />
                        {t.priority && <PriorityChip priority={t.priority} />}
                      </span>
                      <span className="contents lg:hidden">
                        <span>{ownerText(t, user.username)}</span>
                        <Deadline badge={t.sla} />
                      </span>
                    </span>
                  </Link>
                  {taking && <span className="mt-1.5 block lg:hidden">{taking}</span>}
                </td>
                <td className="hidden px-1 py-2 md:table-cell">
                  {t.stage === "review" ? (
                    <span className="px-1.5">
                      <StatusChip name={t.status.name} color={t.status.color} />
                    </span>
                  ) : (
                    <StatusMenu user={user} ticket={t} onOpen={onOpen} onChanged={onChanged} />
                  )}
                </td>
                <td className="hidden px-1 py-2 md:table-cell">
                  {can(user, P.ticketsPriority) && !t.status.is_completed ? (
                    <button type="button" className={EDIT} aria-label={`Change the priority of ${t.public_id}`} onClick={() => setPriorityOf(t)}>
                      <PriorityChip priority={t.priority} />
                      <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
                    </button>
                  ) : (
                    <span className="px-1.5">
                      <PriorityChip priority={t.priority} />
                    </span>
                  )}
                </td>
                <td className="hidden px-1 py-2 lg:table-cell">
                  {taking ??
                    (can(user, P.ticketsReassign) && !t.status.is_completed ? (
                      <button
                        type="button"
                        className={EDIT}
                        disabled={asking}
                        aria-label={`Change the owner of ${t.public_id}, now ${ownerText(t, user.username)}`}
                        onClick={() => void give(t)}
                      >
                        <span className="truncate">{ownerText(t, user.username)}</span>
                        <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
                      </button>
                    ) : (
                      <span className="block truncate px-1.5">{ownerText(t, user.username)}</span>
                    ))}
                </td>
                <td className="hidden truncate px-2 py-2 text-muted-foreground xl:table-cell">
                  {t.assigned_team ? teamText(t.assigned_team, teams) : "None"}
                </td>
                <td className="hidden px-2 py-2 text-xs lg:table-cell [&_*]:whitespace-normal">
                  <Deadline badge={t.sla} />
                </td>
                <td className="hidden truncate px-2 py-2 text-muted-foreground 2xl:table-cell" title={t.reporter}>
                  {t.reporter}
                </td>
                <td className="hidden truncate px-2 py-2 text-xs text-muted-foreground xl:table-cell" title={dateTime(t.created_at)}>
                  {relativeTime(t.created_at)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {priorityOf && (
        <PriorityDialog
          open
          onClose={() => setPriorityOf(null)}
          onDone={done}
          ticket={{
            public_id: priorityOf.public_id,
            subject: priorityOf.subject_masked,
            category: priorityOf.category,
            priority: priorityOf.priority ?? null,
            version: priorityOf.version,
            sla: priorityOf.sla,
          }}
        />
      )}
      {giving && (
        <ReassignDialog
          open
          options={giving.options}
          onClose={() => setGiving(null)}
          onDone={done}
          ticket={{
            public_id: giving.ticket.public_id,
            subject: giving.ticket.subject_masked,
            team: giving.ticket.assigned_team,
            assignee: giving.ticket.assignee,
            category: giving.ticket.category,
            tags: giving.ticket.tags,
            version: giving.ticket.version,
          }}
        />
      )}
    </>
  );
}

/** A ticket's status, and the statuses it may move to. */
function StatusMenu({
  user,
  ticket,
  onOpen,
  onChanged,
}: {
  user: CurrentUser;
  ticket: StaffTicketRow;
  onOpen: OpenTicket;
  onChanged: () => void;
}) {
  const quickMove = useQuickMove(user, onOpen);
  const [open, setOpen] = useState(false);
  const [moves, setMoves] = useState<TicketMove[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [moving, setMoving] = useState(false);

  const show = (next: boolean) => {
    setOpen(next);
    if (!next) return;
    setMoves(null);
    setFailed(false);
    api
      .get<TicketMove[]>(`/api/lifecycle/tickets/${ticket.public_id}/transitions`)
      .then(setMoves)
      .catch(() => setFailed(true));
  };

  const choose = async (move: TicketMove) => {
    setOpen(false);
    setMoving(true);
    const outcome = await quickMove(ticket, move);
    setMoving(false);
    if (outcome !== "opened") onChanged();
  };

  return (
    <Popover open={open} onOpenChange={show}>
      <PopoverTrigger asChild>
        <button type="button" className={EDIT} disabled={moving} aria-label={`Change the status of ${ticket.public_id}, now ${ticket.status.name}`}>
          <span className="min-w-0 truncate">
            <StatusChip name={ticket.status.name} color={ticket.status.color} />
          </span>
          <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-64 p-1">
        {failed ? (
          <p className="px-3 py-2 text-sm">
            Couldn&apos;t load the moves.{" "}
            <Button variant="link" size="inline" onClick={() => show(true)}>
              Try again
            </Button>
          </p>
        ) : !moves ? (
          <p role="status" className="px-3 py-2 text-sm text-muted-foreground">
            Loading…
          </p>
        ) : moves.length === 0 ? (
          <p className="px-3 py-2 text-sm text-muted-foreground">No moves you can make right now.</p>
        ) : (
          <ul>
            {moves.map((m) => (
              <li key={`${m.status.id}:${m.transition_id ?? ""}`}>
                <button
                  type="button"
                  className="flex w-full flex-col rounded-sm px-3 py-2 text-left hover:bg-muted focus-visible:bg-muted focus-visible:outline-none"
                  onClick={() => void choose(m)}
                >
                  <StatusChip name={m.status.name} color={m.status.color} />
                  {m.transition_name && <span className="pl-3.5 text-xs text-muted-foreground">{m.transition_name}</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
      </PopoverContent>
    </Popover>
  );
}
