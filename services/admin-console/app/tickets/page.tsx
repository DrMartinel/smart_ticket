"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useRequireAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import { byUrgency, nextStep, ownerText, statusText, teamText } from "@/lib/next-step";
import { dateTime, humanize, relativeTime } from "@/lib/format";
import { VIEWS } from "@/lib/views";
import NextStepBadge from "@/components/NextStepBadge";
import { useVisibleTeams } from "@/components/TeamPicker";
import StatusChip from "@/components/StatusChip";
import SlaBadge, { PriorityChip } from "@/components/SlaBadge";
import type { StaffTicketPage, StaffTicketRow } from "@/lib/types/generated";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Input } from "@/components/ui/input";
import Link from "next/link";
import { CheckCheck, Inbox, Layers, ListChecks, Search, SearchX, UserRound, type LucideIcon } from "lucide-react";
import { Page, PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";

type TicketPage = StaffTicketPage;

const PAGE_SIZE = 50;
// Views shown most urgent first: every ticket is read, then sorted here.
const URGENT_FIRST = new Set(["review", "mine", "open"]);
const BATCH = 200;
const MAX_BATCHES = 5;

async function readAll(view: string, query: string): Promise<TicketPage> {
  const read = (page: number) => {
    const params = new URLSearchParams({ view, page: String(page), limit: String(BATCH) });
    if (query) params.set("q", query);
    return api.get<TicketPage>(`/api/tickets?${params}`);
  };
  const first = await read(1);
  const batches = Math.min(MAX_BATCHES, Math.ceil(first.total / BATCH));
  const rest = await Promise.all(Array.from({ length: Math.max(0, batches - 1) }, (_, i) => read(i + 2)));
  const rows = new Map<string, StaffTicketRow>([first, ...rest].flatMap((p) => p.items).map((t) => [t.public_id, t]));
  return { ...first, items: [...rows.values()].sort(byUrgency) };
}

const EMPTY: Record<string, { icon: LucideIcon; title: string; body: string }> = {
  review: { icon: ListChecks, title: "Nothing is waiting for review", body: "When the system sends a ticket to a person, it appears here for someone to decide." },
  mine: { icon: UserRound, title: "You have no open tickets", body: "Take one from your team's queue, or decide one in Needs review." },
  open: { icon: Inbox, title: "No open tickets", body: "New tickets from the chat and the form land here once they have been sorted." },
  resolved: { icon: CheckCheck, title: "No resolved tickets yet", body: "Tickets show up here once they are answered or closed." },
  all: { icon: Layers, title: "No tickets yet", body: "Tickets appear as soon as someone asks a question in IT Help or submits the form." },
};

const DESCRIPTION: Record<string, string> = {
  review: "Tickets the system sent to a person. Open one to decide what happens.",
  mine: "Open tickets you own.",
  open: "Every ticket that isn't resolved yet.",
  resolved: "Tickets that were answered or closed.",
  all: "Every ticket, newest first.",
};

export default function TicketsPage() {
  const user = useRequireAuth();
  const search = useSearchParams();
  const view = search.get("view") ?? "review";
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<TicketPage | null>(null);
  const { categories } = useCategories();
  const teams = useVisibleTeams(user);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => setPage(1), [view, submitted]);

  const urgentFirst = URGENT_FIRST.has(view);
  const serverPage = urgentFirst ? 1 : page;

  useEffect(() => {
    if (!user) return;
    let current = true;
    setData(null);
    setError(null);
    const params = new URLSearchParams({ view, page: String(serverPage), limit: String(PAGE_SIZE) });
    if (submitted) params.set("q", submitted);
    const request = urgentFirst ? readAll(view, submitted) : api.get<TicketPage>(`/api/tickets?${params}`);
    request
      .then((result) => current && setData(result))
      .catch(() => current && setError("The ticket service didn't respond. Check your connection and try again."));
    return () => {
      current = false;
    };
  }, [user, view, urgentFirst, serverPage, submitted, attempt]);

  if (!user) return null;

  const title = VIEWS.find((v) => v.key === view)?.label ?? "Tickets";
  const loaded = data ? (urgentFirst ? data.items.length : data.total) : 0;
  const pages = Math.max(1, Math.ceil(loaded / PAGE_SIZE));
  const rows = !data ? [] : urgentFirst ? data.items.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE) : data.items;
  const categoryName = (slug: string) => categories.find((c) => c.slug === slug)?.name ?? humanize(slug);

  const retry = () => setAttempt((n) => n + 1);
  const empty = EMPTY[view] ?? EMPTY.all;

  return (
    <Page>
      <PageHeader
        eyebrow="Workspace / Tickets"
        title={title}
        description={
          data ? (
            <>
              <span className="num">{data.total}</span> ticket{data.total === 1 ? "" : "s"}
              {submitted && <> matching &ldquo;{submitted}&rdquo;</>}
              {urgentFirst && ", most urgent first"}
              {urgentFirst && data.total > data.items.length && <> (the newest {data.items.length} are shown)</>}
            </>
          ) : (
            DESCRIPTION[view] ?? DESCRIPTION.all
          )
        }
        actions={
          <form
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              setSubmitted(query.trim());
            }}
            className="flex w-full gap-2 sm:w-auto"
          >
            <div className="relative min-w-0 flex-1 sm:w-72 sm:flex-none">
              <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <Input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Ticket ID or subject"
                aria-label="Search tickets by ID or subject"
                className="pl-9"
              />
            </div>
            <Button variant="outline" type="submit">
              Search
            </Button>
          </form>
        }
      />

      {error && <ErrorState title="Couldn't load tickets" onRetry={retry}>{error}</ErrorState>}

      {!error && !data && (
        <Card className="px-4 py-3">
          <LoadingState rows={6} label="Loading tickets" />
        </Card>
      )}

      {data && data.items.length === 0 && (
        <Card>
          {submitted ? (
            <EmptyState
              icon={SearchX}
              title={`No tickets match "${submitted}"`}
              action={
                <Button
                  variant="outline"
                  onClick={() => {
                    setQuery("");
                    setSubmitted("");
                  }}
                >
                  Clear search
                </Button>
              }
            >
              Search looks at ticket IDs and subjects in this view. Try the ID (e.g. TCK-2026-00412) or{" "}
              <Link href="/tickets?view=all" className="text-primary underline-offset-2 hover:underline">
                all tickets
              </Link>
              .
            </EmptyState>
          ) : (
            <EmptyState icon={empty.icon} title={empty.title}>
              {empty.body}
            </EmptyState>
          )}
        </Card>
      )}

      {data && data.items.length > 0 && (
        <Card className="overflow-hidden">
          <ul className="divide-y divide-border md:hidden">
            {rows.map((t) => (
              <li key={t.public_id}>
                <Link href={`/tickets/${t.public_id}`} className="block px-4 py-3 transition-colors duration-150 hover:bg-muted/50">
                  <span className="flex items-start justify-between gap-3">
                    <span className="min-w-0 font-medium leading-snug">{t.subject_masked}</span>
                    <span className="num shrink-0 pt-0.5 text-xs text-muted-foreground" title={dateTime(t.created_at)}>
                      {relativeTime(t.created_at)}
                    </span>
                  </span>
                  <span className="mt-1 block truncate text-xs text-muted-foreground">
                    <span className="num">{t.public_id}</span> · {t.reporter}
                    {t.category && ` · ${categoryName(t.category)}`}
                  </span>
                  {t.proposed_handoff_summary && (
                    <span className="mt-1 block text-xs">
                      <span className="text-proposal">Assistant&apos;s summary:</span> {t.proposed_handoff_summary}
                    </span>
                  )}
                  <span className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                    <NextStepBadge ticket={t} user={user} />
                    {t.priority && <PriorityChip priority={t.priority} />}
                    <SlaBadge badge={t.sla} />
                    <span className="text-xs text-muted-foreground">Owner: {ownerText(t, user.username)}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          <Table className="hidden min-w-[860px] table-fixed md:table">
            <TableHeader>
              <TableRow>
                <TableHead>Ticket</TableHead>
                <TableHead className="w-44">Next step</TableHead>
                <TableHead className="w-28">Priority</TableHead>
                <TableHead className="w-40">Deadline</TableHead>
                <TableHead className="w-36">Owner</TableHead>
                <TableHead className="hidden w-28 text-right xl:table-cell">Created</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((t) => (
                <TableRow key={t.public_id} className="relative align-top">
                  <TableCell className="py-3">
                    <Link
                      href={`/tickets/${t.public_id}`}
                      className="block truncate font-medium after:absolute after:inset-0 hover:text-primary"
                      title={t.subject_masked}
                    >
                      {t.subject_masked}
                    </Link>
                    <p className="mt-0.5 truncate text-xs text-muted-foreground">
                      <span className="num">{t.public_id}</span> · {t.reporter}
                      {t.category && ` · ${categoryName(t.category)}`}
                    </p>
                    {t.proposed_handoff_summary && (
                      <p className="mt-0.5 truncate text-xs" title={t.proposed_handoff_summary}>
                        <span className="text-proposal">Assistant&apos;s summary:</span> {t.proposed_handoff_summary}
                      </p>
                    )}
                  </TableCell>
                  <TableCell className="py-3">
                    <NextStepBadge ticket={t} user={user} />
                    {nextStep(t, user.username, true).label !== statusText(t.status.name) && (
                      <p className="mt-1 text-xs text-muted-foreground">
                        <StatusChip name={t.status.name} color={t.status.color} />
                      </p>
                    )}
                  </TableCell>
                  <TableCell className="py-3">
                    <PriorityChip priority={t.priority} />
                  </TableCell>
                  <TableCell className="py-3">
                    <SlaBadge badge={t.sla} />
                  </TableCell>
                  <TableCell className="py-3">
                    <span className={t.assignee ? "" : "text-muted-foreground"}>{ownerText(t, user.username)}</span>
                    {t.assigned_team && <p className="truncate text-xs text-muted-foreground">{teamText(t.assigned_team, teams)}</p>}
                  </TableCell>
                  <TableCell className="num hidden py-3 text-right text-xs whitespace-nowrap text-muted-foreground xl:table-cell" title={dateTime(t.created_at)}>
                    {relativeTime(t.created_at)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {pages > 1 && (
            <footer className="flex items-center justify-between gap-3 border-t border-border px-4 py-2.5 text-sm">
              <span className="text-muted-foreground">
                Page <span className="num">{page}</span> of <span className="num">{pages}</span>
              </span>
              <span className="flex gap-2">
                <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  Previous
                </Button>
                <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                  Next
                </Button>
              </span>
            </footer>
          )}
        </Card>
      )}
    </Page>
  );
}
