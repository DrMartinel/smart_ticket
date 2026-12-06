"use client";

// Work: the tickets of one tab (mine, a team's, security's holds, everyone's) as a board, a list
// or figures, with the ticket open in a panel beside them.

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
import { useI18n, type MessageKey } from "@/lib/i18n";
import { nextStep } from "@/lib/next-step";
import { P, can } from "@/lib/permissions";
import type { ScopeTabOut, StaffTicketPage, StaffTicketRow } from "@/lib/types/generated";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 50;
// The width from which the panel leaves room for the list (Tailwind's xl).
const PANEL_FITS = "(min-width: 1280px)";

const LAYOUTS = [
  { key: "board", labelKey: "work.layout.board" as MessageKey, icon: Columns3 },
  { key: "list", labelKey: "work.layout.list" as MessageKey, icon: List },
  { key: "summary", labelKey: "work.layout.summary" as MessageKey, icon: ChartNoAxesColumn },
];
const MINE: ScopeTabOut = { key: "mine", label: "Mine", count: 0 };
const PRIORITIES: { key: string; labelKey: MessageKey }[] = [
  { key: "P1", labelKey: "priority.P1" },
  { key: "P2", labelKey: "priority.P2" },
  { key: "P3", labelKey: "priority.P3" },
  { key: "P4", labelKey: "priority.P4" },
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
  const { t: tr } = useI18n();
  const router = useRouter();
  const search = useSearchParams();
  const toast = useToast();
  const { active: touring } = useTours();
  const teams = useVisibleTeams(user);
  const scope = search.get("scope") ?? "mine";
  const open = search.get("ticket");
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [page, setPage] = useState(1);
  // The pages read so far, by what was asked for.
  const [pagesRead, setPagesRead] = useState<Record<string, StaffTicketPage>>({});
  const [scopes, setScopes] = useState<ScopeTabOut[] | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [wide, setWide] = useState<boolean | null>(null);
  const [taking, setTaking] = useState(false);
  // The move a dropped card asks for, and how many the board has made.
  const [moveAsked, setMoveAsked] = useState<{ ticket: string; status: string } | null>(null);
  const [boardMoves, setBoardMoves] = useState(0);

  const layout = LAYOUTS.find((l) => l.key === search.get("layout"))?.key ?? "board";
  const board = layout === "board";
  const filters = new URLSearchParams(FILTERS.flatMap((key) => (search.get(key) ? [[key, search.get(key)!]] : [])));
  const narrowed = filters.toString();

  useEffect(() => {
    const fits = window.matchMedia(PANEL_FITS);
    const read = () => setWide(fits.matches);
    read();
    fits.addEventListener("change", read);
    return () => fits.removeEventListener("change", read);
  }, []);

  useEffect(() => setPage(1), [scope, narrowed, submitted]);

  useEffect(() => {
    if (!user) return;
    let current = true;
    api
      .get<ScopeTabOut[]>("/api/tickets/scopes")
      .then((tabs) => current && setScopes(tabs))
      .catch(() => current && setScopes([MINE]));
    return () => {
      current = false;
    };
  }, [user, attempt]);

  const params = new URLSearchParams(narrowed);
  params.set("scope", scope);
  params.set("page", String(page));
  params.set("limit", String(PAGE_SIZE));
  if (submitted) params.set("q", submitted);
  const asking = params.toString();
  const data = pagesRead[asking] ?? null;

  useEffect(() => {
    if (!user || layout !== "list") return;
    let current = true;
    setError(false);
    api
      .get<StaffTicketPage>(`/api/tickets?${asking}`)
      .then((result) => current && setPagesRead((all) => ({ ...all, [asking]: result })))
      .catch(() => current && setError(true));
    return () => {
      current = false;
    };
  }, [user, asking, layout, attempt]);

  const refresh = useCallback(() => setAttempt((n) => n + 1), []);

  if (!user) return null;

  const tabs = scopes ?? [MINE];
  // An address kept from before, or a tab that has since emptied, still shows as a tab.
  const shownTabs = tabs.some((t) => t.key === scope) ? tabs : [...tabs, { key: scope, label: scopeName(scope), count: 0 }];
  const rows = data?.items ?? [];
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));
  const show = (next: string, ticket?: string | null, as = layout) => {
    const params = new URLSearchParams(filters);
    if (next !== "mine") params.set("scope", next);
    if (as !== "board") params.set("layout", as);
    if (ticket) params.set("ticket", ticket);
    const query = params.toString();
    return query ? `/tickets?${query}` : "/tickets";
  };
  const setFilter = (key: string, value: string) => {
    const params = new URLSearchParams(search);
    if (value) params.set(key, value);
    else params.delete(key);
    router.replace(`/tickets?${params}`, { scroll: false });
  };
  const openTicket = (id: string, moveTo?: string) => {
    setMoveAsked(moveTo ? { ticket: id, status: moveTo } : null);
    router.push(show(scope, id), { scroll: false });
  };

  const take = async (t: StaffTicketRow) => {
    setTaking(true);
    try {
      await api.post(`/api/tickets/${t.public_id}/take`, { expected_version: t.version });
      toast.success(tr("work.took", { id: t.public_id }));
      openTicket(t.public_id);
    } catch (err) {
      toast.error(
        err instanceof ApiError && err.code === "already_assigned"
          ? tr("work.alreadyTook", { id: t.public_id })
          : tr("work.takeError", { id: t.public_id }),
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
    !t.assignee && !t.status.is_completed && can(user, P.ticketsTake) && (t.stage === "work" || t.review?.may_decide) ? (
      <Button size="sm" variant="outline" disabled={taking} aria-label={`${tr("work.take")} ${t.public_id}`} onClick={() => void take(t)}>
        {tr("work.take")}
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
          {t.priority === "P1" && <span className="mr-2 font-semibold">{tr("priority.P1")}</span>}
          {t.priority === "P2" && <span className="mr-2 font-medium">{tr("priority.P2")}</span>}
          {t.reopened_count > 0 && !t.status.is_completed && (
            <Badge variant="warn" className="mr-2">
              {tr("board.reopened")}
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

  const tabName = shownTabs.find((t) => t.key === scope)?.label ?? "Tickets";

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
        <h1 className="font-display text-xl font-semibold">{tr("work.title")}</h1>
        <nav aria-label={tr("work.whoseTickets")} className="flex flex-wrap gap-1 text-sm">
          {shownTabs.map((t) => (
            <Link
              key={t.key}
              href={show(t.key)}
              aria-current={t.key === scope ? "page" : undefined}
              className={cn(
                "rounded-md px-3 py-1.5",
                t.key === scope ? "bg-muted font-medium" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {t.key === "mine" ? tr("work.scope.mine") : t.key === "security" ? tr("work.scope.security") : t.key === "everyone" ? tr("work.scope.everyone") : t.label}
              <span className="num ml-1.5 text-xs text-muted-foreground">{t.count}</span>
            </Link>
          ))}
        </nav>
        <nav aria-label={tr("work.howToShow")} className="flex gap-1 text-sm" data-tour="work-layout">
          {LAYOUTS.map((l) => (
            <Link
              key={l.key}
              href={show(scope, open, l.key)}
              scroll={false}
              aria-current={l.key === layout ? "page" : undefined}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5",
                l.key === layout ? "bg-muted font-medium" : "text-muted-foreground hover:text-foreground",
              )}
            >
              <l.icon className="size-4" aria-hidden />
              {tr(l.labelKey)}
            </Link>
          ))}
        </nav>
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
            placeholder={tr("work.searchPlaceholder")}
            aria-label={tr("work.searchAria")}
          />
        </form>
      </header>

      <div className="mb-4 flex flex-wrap gap-2" data-tour="work-filters">
        <DepartmentPicker size="sm" className="w-auto" aria-label={tr("work.teamFilter")} nodes={teamNodes(teams)} value={filters.get("team") ?? ""} blank={tr("work.allTeams")} onValueChange={(v) => setFilter("team", v)} />
        <Choice label={tr("work.priorityFilter")} value={filters.get("priority") ?? ""} any={tr("work.allPriorities")} onChange={(v) => setFilter("priority", v)} options={PRIORITIES.map((p) => ({ key: p.key, label: tr(p.labelKey) }))} />
        <Choice label={tr("work.deadlineFilter")} value={filters.get("due_soon") ?? ""} any={tr("work.anyDeadline")} onChange={(v) => setFilter("due_soon", v)} options={[{ key: "true", label: tr("work.dueSoon") }]} />
        {filters.get("owner") && <Choice label={tr("work.ownerFilter")} value={filters.get("owner")!} any={tr("work.anyone")} onChange={(v) => setFilter("owner", v)} options={[]} />}
      </div>

      {board ? (
        <TicketBoard
          user={user}
          scope={scope}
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
          scope={scope}
          filters={narrowed}
          query={submitted}
          attempt={attempt}
          listOf={(more) => {
            const params = new URLSearchParams(filters);
            if (scope !== "mine") params.set("scope", scope);
            params.set("layout", "list");
            for (const [filter, value] of Object.entries(more)) params.set(filter, value);
            return `/tickets?${params}`;
          }}
        />
      ) : error ? (
        <ErrorState title={tr("work.loadError")} onRetry={refresh}>
          {tr("work.loadErrorDesc")}
        </ErrorState>
      ) : !data ? (
        <LoadingState rows={8} label={tr("work.loading")} />
      ) : rows.length === 0 ? (
        <EmptyState
          title={submitted ? tr("work.emptySearch", { q: submitted }) : narrowed ? tr("work.emptyFilters") : scope === "mine" ? tr("work.emptyMine") : tr("work.emptyTitle")}
          action={
            narrowed ? (
              <Button asChild variant="outline">
                <Link href={show(scope)}>{tr("work.clearFilters")}</Link>
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div data-tour="work-list">{list(rows, tabName)}</div>
      )}

      {layout === "list" && pages > 1 && (
        <footer className="mt-4 flex items-center justify-end gap-2 text-sm">
          <span className="num mr-2 text-muted-foreground">
            {page} / {pages}
          </span>
          <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            {tr("work.prev")}
          </Button>
          <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>
            {tr("work.next")}
          </Button>
        </footer>
      )}

      <TicketPanel
        id={open}
        moveTo={moveAsked && moveAsked.ticket === open ? moveAsked.status : null}
        changes={boardMoves}
        onMoveShown={() => setMoveAsked(null)}
        onClose={() => router.push(show(scope), { scroll: false })}
        onChanged={refresh}
        onOpen={openTicket}
      />
    </div>
  );
}

/** The name of a tab the person no longer has, from its key. */
function scopeName(key: string): string {
  const [kind, team] = key.split(":");
  if (team) return team;
  return { mine: "Mine", security: "Security holds", everyone: "Everyone" }[kind] ?? key;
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
