"use client";

// The work list: one line per ticket, most urgent first, with the ticket open in a panel beside it.

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import Deadline from "@/components/Deadline";
import { useVisibleTeams } from "@/components/TeamPicker";
import TicketPanel from "@/components/ticket/TicketPanel";
import { useTours } from "@/components/tour/TourProvider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { nextStep, ownerText } from "@/lib/next-step";
import { P, can } from "@/lib/permissions";
import type { StaffTicketPage, StaffTicketRow } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 50;
// The width from which a ticket opens beside the list (Tailwind's xl).
const PANEL_FITS = "(min-width: 1280px)";

const TABS = [
  { key: "work", label: "My work" },
  { key: "review", label: "Review" },
  { key: "open", label: "All" },
];
const TITLE: Record<string, string> = { resolved: "Finished tickets", all: "Every ticket" };
const EMPTY: Record<string, string> = {
  review: "Nothing is waiting for review.",
  open: "No open tickets.",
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
const FILTERS = ["team", "priority", "step", "due_soon"];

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
  const [data, setData] = useState<StaffTicketPage | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [wide, setWide] = useState<boolean | null>(null);
  const [taking, setTaking] = useState(false);

  const finished = view === "resolved" || view === "all";
  const filters = new URLSearchParams(FILTERS.flatMap((key) => (search.get(key) ? [[key, search.get(key)!]] : [])));
  const narrowed = finished ? "" : filters.toString();

  useEffect(() => {
    const fits = window.matchMedia(PANEL_FITS);
    const read = () => setWide(fits.matches);
    read();
    fits.addEventListener("change", read);
    return () => fits.removeEventListener("change", read);
  }, []);

  useEffect(() => {
    if (open && wide === false) router.replace(`/tickets/${open}`);
  }, [open, wide, router]);

  useEffect(() => setPage(1), [view, narrowed, submitted]);
  useEffect(() => setData(null), [view, narrowed, page, submitted]);

  useEffect(() => {
    if (!user) return;
    let current = true;
    setError(false);
    const params = new URLSearchParams(narrowed);
    params.set("view", view);
    params.set("page", String(page));
    params.set("limit", String(PAGE_SIZE));
    if (submitted) params.set("q", submitted);
    api
      .get<StaffTicketPage>(`/api/tickets?${params}`)
      .then((result) => current && setData(result))
      .catch(() => current && setError(true));
    return () => {
      current = false;
    };
  }, [user, view, narrowed, page, submitted, attempt]);

  const refresh = useCallback(() => setAttempt((n) => n + 1), []);

  if (!user) return null;

  const rows = data?.items ?? [];
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));
  const show = (next: string, ticket?: string) => {
    const params = new URLSearchParams(finished ? "" : filters);
    params.set("view", next);
    if (ticket) params.set("ticket", ticket);
    return `/tickets?${params}`;
  };
  const setFilter = (key: string, value: string) => {
    const params = new URLSearchParams(filters);
    if (value) params.set(key, value);
    else params.delete(key);
    params.set("view", view);
    router.replace(`/tickets?${params}`, { scroll: false });
  };
  const openTicket = (id: string) => {
    if (wide) router.push(show(view, id), { scroll: false });
    else router.push(`/tickets/${id}`);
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

  const line = (t: StaffTicketRow) => {
    const takes =
      view === "work" &&
      !t.assignee &&
      can(user, P.ticketsTake) &&
      (t.stage === "work" || Boolean(t.review?.may_decide));
    return (
      <li key={t.public_id} className={cn("flex items-center gap-2 hover:bg-muted/60", t.public_id === open && "bg-muted")}>
        <Link
          href={`/tickets/${t.public_id}`}
          scroll={false}
          data-ticket={t.public_id}
          aria-current={t.public_id === open ? "true" : undefined}
          onClick={(e) => {
            if (touring || !wide || e.metaKey || e.ctrlKey || e.shiftKey) return;
            e.preventDefault();
            openTicket(t.public_id);
          }}
          className="grid min-h-12 min-w-0 flex-1 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 px-2 py-2 text-sm sm:grid-cols-[84px_minmax(0,1fr)_auto_88px]"
        >
          <span className="text-xs text-muted-foreground sm:text-sm">{nextStep(t, user.username)}</span>
          <span className="order-first col-span-2 truncate sm:order-none sm:col-span-1" title={t.subject_masked}>
            {t.priority === "P1" && <span className="mr-2 font-semibold">Urgent</span>}
            {t.priority === "P2" && <span className="mr-2 font-medium">High</span>}
            {t.reopened_count > 0 && !t.status.is_completed && (
              <Badge variant="warn" className="mr-2">
                Reopened
              </Badge>
            )}
            {t.subject_masked}
          </span>
          <span className="text-right text-xs">
            <Deadline badge={t.sla} />
          </span>
          <span className="hidden truncate text-right text-muted-foreground sm:block">{ownerText(t, user.username)}</span>
        </Link>
        {takes && (
          <Button size="sm" variant="outline" className="mr-2" disabled={taking} aria-label={`Take ${t.public_id}`} onClick={() => void take(t)}>
            Take
          </Button>
        )}
      </li>
    );
  };

  const list = (items: StaffTicketRow[]) => <ul className="divide-y divide-border border-y border-border">{items.map(line)}</ul>;

  const inNoTeam = (user.teams ?? []).length === 0;
  const anyFilter = Boolean(narrowed || submitted);
  const mine = rows.filter((t) => t.assignee);
  const unowned = rows.filter((t) => !t.assignee);
  const section = (title: string, items: StaffTicketRow[], empty: string) =>
    (items.length > 0 || page === 1) && (
      <section className="flex flex-col gap-2">
        <h2 className="text-sm font-semibold">{title}</h2>
        {items.length > 0 ? list(items) : <p className="py-2 text-sm text-muted-foreground">{empty}</p>}
      </section>
    );

  return (
    <div className={cn("w-full transition-[padding] duration-200", open ? "xl:pr-[580px]" : "mx-auto max-w-[1000px]")}>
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
                {data?.counts[t.key] !== undefined && <span className="num ml-1.5 text-xs text-muted-foreground">{data.counts[t.key]}</span>}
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
          <Choice label="Team" value={filters.get("team") ?? ""} any="Any team" onChange={(v) => setFilter("team", v)} options={teams.map((t) => ({ key: t.slug, label: t.name }))} />
          <Choice label="Priority" value={filters.get("priority") ?? ""} any="Any priority" onChange={(v) => setFilter("priority", v)} options={PRIORITIES} />
          <Choice label="Next step" value={filters.get("step") ?? ""} any="Any step" onChange={(v) => setFilter("step", v)} options={STEPS} />
          <Choice label="Deadline" value={filters.get("due_soon") ?? ""} any="Any deadline" onChange={(v) => setFilter("due_soon", v)} options={[{ key: "true", label: "Late or due soon" }]} />
        </div>
      )}

      {error ? (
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
        <div data-tour="work-list">{list(rows)}</div>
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

      <TicketPanel id={wide ? open : null} onClose={() => router.push(show(view), { scroll: false })} onChanged={refresh} onOpen={openTicket} />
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
    <NativeSelect size="sm" aria-label={label} wrapperClassName="w-auto" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{any}</option>
      {value && !options.some((o) => o.key === value) && <option value={value}>{value}</option>}
      {options.map((o) => (
        <option key={o.key} value={o.key}>
          {o.label}
        </option>
      ))}
    </NativeSelect>
  );
}
