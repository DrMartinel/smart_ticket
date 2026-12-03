"use client";

// The work list: one line per ticket, most urgent first, with the ticket open in a panel beside it.

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import Deadline from "@/components/Deadline";
import TicketPanel from "@/components/ticket/TicketPanel";
import { useTours } from "@/components/tour/TourProvider";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { api } from "@/lib/api";
import { useRequireAuth, type CurrentUser } from "@/lib/auth";
import { byUrgency, nextStep, ownerText } from "@/lib/next-step";
import { P, can } from "@/lib/permissions";
import type { StaffTicketPage, StaffTicketRow } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 50;
const BATCH = 200;
const MAX_BATCHES = 5;

const TABS = [
  { key: "mine", label: "Mine" },
  { key: "team", label: "Team" },
  { key: "open", label: "All" },
];
const TITLE: Record<string, string> = { review: "Needs review", resolved: "Finished tickets", all: "Every ticket" };
const EMPTY: Record<string, string> = {
  mine: "Nothing is yours right now.",
  team: "Nothing is waiting for your team.",
  review: "Nothing is waiting for review.",
  open: "No open tickets.",
};

/** Every open ticket in a view, up to the newest MAX_BATCHES × BATCH, most urgent first. */
async function readAll(view: string, query: string): Promise<StaffTicketPage> {
  const read = (page: number) => {
    const params = new URLSearchParams({ view, page: String(page), limit: String(BATCH) });
    if (query) params.set("q", query);
    return api.get<StaffTicketPage>(`/api/tickets?${params}`);
  };
  const first = await read(1);
  const batches = Math.min(MAX_BATCHES, Math.ceil(first.total / BATCH));
  const rest = await Promise.all(Array.from({ length: Math.max(0, batches - 1) }, (_, i) => read(i + 2)));
  const rows = new Map<string, StaffTicketRow>([first, ...rest].flatMap((p) => p.items).map((t) => [t.public_id, t]));
  return { ...first, items: [...rows.values()].sort(byUrgency) };
}

/** Whether a ticket is the person's, their team's, or a review they can decide. */
function concerns(ticket: StaffTicketRow, user: CurrentUser): boolean {
  if (ticket.assignee === user.username) return true;
  if (ticket.review && can(user, P.reviewQueue)) return true;
  return (user.teams ?? []).some((t) => t.team === ticket.assigned_team);
}

export default function TicketsPage() {
  return (
    <Suspense>
      <Work />
    </Suspense>
  );
}

function Work() {
  const user = useRequireAuth();
  const router = useRouter();
  const search = useSearchParams();
  const { active: touring } = useTours();
  const view = search.get("view") ?? "mine";
  const open = search.get("ticket");
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<StaffTicketPage | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const finished = view === "resolved" || view === "all";
  const serverPage = finished ? page : 1;

  useEffect(() => setPage(1), [view, submitted]);
  useEffect(() => setData(null), [view, submitted, serverPage]);

  useEffect(() => {
    if (!user) return;
    let current = true;
    setError(false);
    const request = finished
      ? api.get<StaffTicketPage>(
          `/api/tickets?${new URLSearchParams({ view, page: String(serverPage), limit: String(PAGE_SIZE), ...(submitted ? { q: submitted } : {}) })}`,
        )
      : readAll(view === "team" ? "open" : view, submitted);
    request.then((result) => current && setData(result)).catch(() => current && setError(true));
    return () => {
      current = false;
    };
  }, [user, view, finished, serverPage, submitted, attempt]);

  const refresh = useCallback(() => setAttempt((n) => n + 1), []);

  if (!user) return null;

  const found = !data ? [] : view === "team" ? data.items.filter((t) => concerns(t, user)) : data.items;
  const rows = finished ? found : found.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const pages = Math.max(1, Math.ceil((finished ? (data?.total ?? 0) : found.length) / PAGE_SIZE));
  const show = (next: string, ticket?: string) =>
    `/tickets?${new URLSearchParams({ view: next, ...(ticket ? { ticket } : {}) })}`;

  return (
    <div className={cn("w-full transition-[padding] duration-200", open ? "xl:pr-[580px]" : "mx-auto max-w-[900px]")}>
      <header className="mb-4 flex flex-wrap items-center gap-x-6 gap-y-3">
        <h1 className="font-display text-xl font-semibold">{TITLE[view] ?? "Work"}</h1>
        {!TITLE[view] && (
          <nav aria-label="Which tickets" className="flex gap-1 text-sm">
            {TABS.map((t) => (
              <Link
                key={t.key}
                href={show(t.key)}
                aria-current={t.key === view ? "page" : undefined}
                className={cn(
                  "rounded-md px-3 py-1.5",
                  t.key === view ? "bg-muted font-medium" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {t.label}
              </Link>
            ))}
          </nav>
        )}
        <form
          role="search"
          className="ml-auto w-full sm:w-56"
          onSubmit={(e) => {
            e.preventDefault();
            setSubmitted(query.trim());
          }}
        >
          <Input
            type="search"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              if (!e.target.value) setSubmitted("");
            }}
            placeholder="Search"
            aria-label="Search tickets by ID or subject"
          />
        </form>
      </header>

      {error ? (
        <ErrorState title="Couldn't load tickets" onRetry={refresh}>
          Check your connection and try again.
        </ErrorState>
      ) : !data ? (
        <LoadingState rows={8} label="Loading tickets" />
      ) : rows.length === 0 ? (
        <EmptyState
          title={submitted ? `Nothing matches "${submitted}"` : (EMPTY[view] ?? "No tickets yet.")}
          action={
            view === "mine" && !submitted ? (
              <Button asChild variant="outline">
                <Link href={show("team")}>See your team&apos;s tickets</Link>
              </Button>
            ) : submitted && !finished ? (
              <Button asChild variant="outline">
                <Link href={show("all")}>Search finished tickets too</Link>
              </Button>
            ) : undefined
          }
        />
      ) : (
        <ul data-tour="work-list" className="divide-y divide-border border-y border-border">
          {rows.map((t) => {
            const step = nextStep(t, user.username, can(user, P.reviewQueue)).label;
            return (
              <li key={t.public_id}>
                <Link
                  href={`/tickets/${t.public_id}`}
                  scroll={false}
                  data-ticket={t.public_id}
                  aria-current={t.public_id === open ? "true" : undefined}
                  onClick={(e) => {
                    if (touring || e.metaKey || e.ctrlKey || e.shiftKey) return;
                    e.preventDefault();
                    router.push(show(view, t.public_id), { scroll: false });
                  }}
                  className={cn(
                    "grid min-h-12 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 px-2 py-2 text-sm hover:bg-muted/60 sm:grid-cols-[84px_minmax(0,1fr)_72px_88px]",
                    t.public_id === open && "bg-muted",
                  )}
                >
                  <span className="text-xs text-muted-foreground sm:text-sm">{step}</span>
                  <span className="order-first col-span-2 truncate sm:order-none sm:col-span-1" title={t.subject_masked}>
                    {t.priority === "P1" && <span className="mr-2 font-semibold">Urgent</span>}
                    {t.subject_masked}
                  </span>
                  <span className="text-right text-xs sm:text-sm">
                    <Deadline badge={t.sla} />
                  </span>
                  <span className="hidden truncate text-right text-muted-foreground sm:block">
                    {t.assignee ? ownerText(t, user.username) : <span title="Nobody yet">–</span>}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}

      {data && !finished && data.total > data.items.length && (
        <p className="mt-3 text-xs text-muted-foreground">Only the newest {data.items.length} tickets are shown.</p>
      )}
      {pages > 1 && (
        <footer className="mt-4 flex items-center justify-end gap-2 text-sm">
          <span className="num mr-2 text-muted-foreground">
            {page} / {pages}
          </span>
          <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous
          </Button>
          <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>
            Next
          </Button>
        </footer>
      )}

      <TicketPanel id={open} onClose={() => router.push(show(view), { scroll: false })} onChanged={refresh} />
    </div>
  );
}
