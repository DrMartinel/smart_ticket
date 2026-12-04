"use client";

// Work: the tickets as figures, a list or a board, with the ticket open in a panel beside them.

import Link from "next/link";
import { ChartNoAxesColumn, Columns3, List } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import Deadline from "@/components/Deadline";
import { useVisibleTeams } from "@/components/TeamPicker";
import { DepartmentPicker, teamNodes } from "@/components/DepartmentPicker";
import TicketBoard from "@/components/ticket/TicketBoard";
import TicketTable from "@/components/ticket/TicketTable";
import TicketSummary from "@/components/ticket/TicketSummary";
import TicketPanel from "@/components/ticket/TicketPanel";
import { useTours } from "@/components/tour/TourProvider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { nextStep } from "@/lib/next-step";
import { P, can } from "@/lib/permissions";
import type { StaffTicketPage, StaffTicketRow } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 50;
// The width from which the panel leaves room for the list (Tailwind's xl).
const PANEL_FITS = "(min-width: 1280px)";

const TABS = [
  { key: "work", label: "My work" },
  { key: "review", label: "Review" },
  { key: "open", label: "All" },
  { key: "resolved", label: "Finished" },
];
const LAYOUTS = [
  { key: "summary", label: "Summary", icon: ChartNoAxesColumn },
  { key: "list", label: "List", icon: List },
  { key: "board", label: "Board", icon: Columns3 },
];
const TITLE: Record<string, string> = { all: "Every ticket" };
const EMPTY: Record<string, string> = {
  review: "Nothing is waiting for review.",
  open: "No open tickets.",
  resolved: "No finished tickets.",
};
// Addresses of the lists this page replaced.
const OLD_VIEW: Record<string, string> = { mine: "work", team: "work" };

const STEPS = [
  { key: "review", label: "Review" },
  { key: "take", label: "Take" },
  { key: "work", label: "Being worked on" },
  { key: "waiting", label: "Waiting for a reply" },
];
const PRIORITIES = [
  { key: "P1", label: "Urgent" },
  { key: "P2", label: "High" },
  { key: "P3", label: "Normal" },
  { key: "P4", label: "Low" },
];
const FILTERS = ["team", "priority", "step", "due_soon", "owner"];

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
  const toast = useToast();
  const { active: touring } = useTours();
  const teams = useVisibleTeams(user);
  const asked = search.get("view") ?? "work";
  const view = OLD_VIEW[asked] ?? asked;
  const open = search.get("ticket");
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [page, setPage] = useState(1);
  // The pages read so far, by what was asked for, and the newest totals.
  const [pagesRead, setPagesRead] = useState<Record<string, StaffTicketPage>>({});
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [wide, setWide] = useState<boolean | null>(null);
  const [taking, setTaking] = useState(false);
  // The move a dropped card asks for, and how many the board has made.
  const [moveAsked, setMoveAsked] = useState<{ ticket: string; status: string } | null>(null);
  const [boardMoves, setBoardMoves] = useState(0);

  const finished = view === "resolved" || view === "all";
  const chosen = LAYOUTS.find((l) => l.key === search.get("layout"))?.key ?? "list";
  const layout = finished ? "list" : chosen;
  const board = layout === "board";
  const filters = new URLSearchParams(FILTERS.flatMap((key) => (search.get(key) ? [[key, search.get(key)!]] : [])));
  const narrowed = finished ? "" : filters.toString();

  useEffect(() => {
    const fits = window.matchMedia(PANEL_FITS);
    const read = () => setWide(fits.matches);
    read();
    fits.addEventListener("change", read);
    return () => fits.removeEventListener("change", read);
  }, []);

  useEffect(() => setPage(1), [view, narrowed, submitted]);

  const params = new URLSearchParams(narrowed);
  params.set("view", view);
  params.set("page", String(page));
  params.set("limit", layout !== "list" ? "1" : String(PAGE_SIZE));
  if (submitted) params.set("q", submitted);
  const asking = params.toString();
  const data = pagesRead[asking] ?? null;

  useEffect(() => {
    if (!user) return;
    let current = true;
    setError(false);
    api
      .get<StaffTicketPage>(`/api/tickets?${asking}`)
      .then((result) => {
        if (!current) return;
        setPagesRead((all) => ({ ...all, [asking]: result }));
        setCounts(result.counts);
      })
      .catch(() => current && setError(true));
    return () => {
      current = false;
    };
  }, [user, asking, attempt]);

  const refresh = useCallback(() => setAttempt((n) => n + 1), []);

  if (!user) return null;

  const rows = data?.items ?? [];
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));
  const show = (next: string, ticket?: string | null, as = chosen) => {
    const params = new URLSearchParams(filters);
    params.set("view", next);
    if (as !== "list") params.set("layout", as);
    if (ticket) params.set("ticket", ticket);
    return `/tickets?${params}`;
  };
  const setFilter = (key: string, value: string) => {
    const params = new URLSearchParams(search);
    if (value) params.set(key, value);
    else params.delete(key);
    params.set("view", view);
    router.replace(`/tickets?${params}`, { scroll: false });
  };
  const openTicket = (id: string, moveTo?: string) => {
    setMoveAsked(moveTo ? { ticket: id, status: moveTo } : null);
    router.push(show(view, id), { scroll: false });
  };

  const take = async (t: StaffTicketRow) => {
    setTaking(true);
    try {
      await api.post(`/api/tickets/${t.public_id}/take`, { expected_version: t.version });
      toast.success(`${t.public_id} is yours.`);
      openTicket(t.public_id);
    } catch (err) {
      toast.error(
        err instanceof ApiError && err.code === "already_assigned"
          ? `Someone took ${t.public_id} a moment ago.`
          : `Couldn't take ${t.public_id}. Try again.`,
      );
    } finally {
      setTaking(false);
      refresh();
    }
  };

  const follow = (e: React.MouseEvent, id: string) => {
    if (touring || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    openTicket(id);
  };
  const takeButton = (t: StaffTicketRow) =>
    view === "work" && !t.assignee && can(user, P.ticketsTake) && (t.stage === "work" || t.review?.may_decide) ? (
      <Button size="sm" variant="outline" disabled={taking} aria-label={`Take ${t.public_id}`} onClick={() => void take(t)}>
        Take
      </Button>
    ) : null;

  // One ticket in the narrow list beside the panel.
  const line = (t: StaffTicketRow) => (
    <li key={t.public_id} className={cn("flex items-center gap-2 hover:bg-muted/60", t.public_id === open && "bg-muted")}>
      <Link
        href={`/tickets/${t.public_id}`}
        scroll={false}
        data-ticket={t.public_id}
        aria-current={t.public_id === open ? "true" : undefined}
        onClick={(e) => follow(e, t.public_id)}
        className="grid min-h-12 min-w-0 flex-1 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 px-2 py-2 text-sm"
      >
        <span className="col-span-2 truncate" title={t.subject_masked}>
          {t.priority === "P1" && <span className="mr-2 font-semibold">Urgent</span>}
          {t.priority === "P2" && <span className="mr-2 font-medium">High</span>}
          {t.reopened_count > 0 && !t.status.is_completed && (
            <Badge variant="warn" className="mr-2">
              Reopened
            </Badge>
          )}
          {t.subject_masked}
        </span>
        <span className="text-xs text-muted-foreground">{nextStep(t, user.username)}</span>
        <span className="text-right text-xs">
          <Deadline badge={t.sla} />
        </span>
      </Link>
      <span className="mr-2 empty:hidden">{takeButton(t)}</span>
    </li>
  );

  const list = (items: StaffTicketRow[], label: string) =>
    open ? (
      <ul className="divide-y divide-border border-y border-border">{items.map(line)}</ul>
    ) : (
      <TicketTable user={user} label={label} rows={items} teams={teams} onFollow={follow} onOpen={openTicket} onChanged={refresh} take={takeButton} />
    );

  const inNoTeam = (user.teams ?? []).length === 0;
  const anyFilter = Boolean(narrowed || submitted);
  const mine = rows.filter((t) => t.assignee);
  const unowned = rows.filter((t) => !t.assignee);
  const section = (title: string, items: StaffTicketRow[], empty: string) =>
    (items.length > 0 || page === 1) && (
      <section className="flex flex-col gap-2">
        <h2 className="text-sm font-semibold">{title}</h2>
        {items.length > 0 ? list(items, title) : <p className="py-2 text-sm text-muted-foreground">{empty}</p>}
      </section>
    );

  return (
    <div
      inert={open !== null && wide === false}
      className={cn(
        "w-full transition-[padding] duration-200",
        open ? "xl:pr-[calc(min(56vw,960px)-16px)]" : !board && "mx-auto max-w-[1500px]",
        board && "flex min-h-[70dvh] flex-col lg:h-[calc(100dvh-3.5rem)]",
      )}
    >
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
                {counts[t.key] !== undefined && <span className="num ml-1.5 text-xs text-muted-foreground">{counts[t.key]}</span>}
              </Link>
            ))}
          </nav>
        )}
        {!finished && (
          <nav aria-label="How to show them" className="flex gap-1 text-sm" data-tour="work-layout">
            {LAYOUTS.filter((l) => l.key !== "board" || can(user, P.ticketsAllCategories)).map((l) => (
              <Link
                key={l.key}
                href={show(view, open, l.key)}
                scroll={false}
                aria-current={l.key === layout ? "page" : undefined}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5",
                  l.key === layout ? "bg-muted font-medium" : "text-muted-foreground hover:text-foreground",
                )}
              >
                <l.icon className="size-4" aria-hidden />
                {l.label}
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

      {!finished && (
        <div className="mb-4 flex flex-wrap gap-2" data-tour="work-filters">
          <DepartmentPicker size="sm" className="w-auto" aria-label="Team" nodes={teamNodes(teams)} value={filters.get("team") ?? ""} blank="Any team" onValueChange={(v) => setFilter("team", v)} />
          <Choice label="Priority" value={filters.get("priority") ?? ""} any="Any priority" onChange={(v) => setFilter("priority", v)} options={PRIORITIES} />
          <Choice label="Next step" value={filters.get("step") ?? ""} any="Any step" onChange={(v) => setFilter("step", v)} options={STEPS} />
          <Choice label="Deadline" value={filters.get("due_soon") ?? ""} any="Any deadline" onChange={(v) => setFilter("due_soon", v)} options={[{ key: "true", label: "Late or due soon" }]} />
          {filters.get("owner") && <Choice label="Owner" value={filters.get("owner")!} any="Anyone" onChange={(v) => setFilter("owner", v)} options={[]} />}
        </div>
      )}

      {board ? (
        <TicketBoard
          user={user}
          view={view}
          filters={narrowed}
          query={submitted}
          teams={teams}
          open={open}
          attempt={attempt}
          onOpen={openTicket}
          onMoved={() => {
            setBoardMoves((n) => n + 1);
            refresh();
          }}
        />
      ) : layout === "summary" ? (
        <TicketSummary
          view={view}
          filters={narrowed}
          query={submitted}
          attempt={attempt}
          listOf={(more) => {
            const params = new URLSearchParams(filters);
            params.set("view", view);
            for (const [filter, value] of Object.entries(more)) params.set(filter, value);
            return `/tickets?${params}`;
          }}
        />
      ) : error ? (
        <ErrorState title="Couldn't load tickets" onRetry={refresh}>
          Check your connection and try again.
        </ErrorState>
      ) : !data ? (
        <LoadingState rows={8} label="Loading tickets" />
      ) : rows.length === 0 && (view !== "work" || anyFilter) ? (
        <EmptyState
          title={submitted ? `Nothing matches "${submitted}"` : narrowed ? "Nothing matches these filters" : (EMPTY[view] ?? "No tickets yet.")}
          action={
            submitted && !finished ? (
              <Button asChild variant="outline">
                <Link href={show("all")}>Search finished tickets too</Link>
              </Button>
            ) : narrowed ? (
              <Button asChild variant="outline">
                <Link href={`/tickets?view=${view}`}>Clear filters</Link>
              </Button>
            ) : undefined
          }
        />
      ) : view === "work" ? (
        <div data-tour="work-list" className="flex flex-col gap-6">
          {section("Mine", mine, anyFilter ? "None of yours match." : "Nothing is yours right now.")}
          {section(
            "My teams, nobody yet",
            unowned,
            inNoTeam
              ? "You're not in a team, so no team's tickets show here. Ask your team lead or a manager to add you."
              : anyFilter
                ? "None match."
                : "Every ticket in your teams has an owner.",
          )}
        </div>
      ) : (
        <div data-tour="work-list">{list(rows, TITLE[view] ?? "Tickets")}</div>
      )}

      {layout === "list" && pages > 1 && (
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

      <TicketPanel
        id={open}
        moveTo={moveAsked && moveAsked.ticket === open ? moveAsked.status : null}
        changes={boardMoves}
        onMoveShown={() => setMoveAsked(null)}
        onClose={() => router.push(show(view), { scroll: false })}
        onChanged={refresh}
        onOpen={openTicket}
      />
    </div>
  );
}

function Choice({
  label,
  value,
  any,
  options,
  onChange,
}: {
  label: string;
  value: string;
  any: string;
  options: { key: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <Select value={value} onValueChange={(v) => onChange(v)}>
      <SelectTrigger className="w-auto" size="sm" aria-label={label}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="">{any}</SelectItem>
        {value && !options.some((o) => o.key === value) && <SelectItem value={value}>{value}</SelectItem>}
        {options.map((o) => (
          <SelectItem key={o.key} value={o.key}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
