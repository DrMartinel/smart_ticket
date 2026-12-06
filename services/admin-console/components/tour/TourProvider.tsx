"use client";

// Runs the step-by-step guides: which one is open, on which step, sandboxed mock data, and completion.

import {
  Fragment,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { TOURS, FIRST_TOUR } from "@/lib/tours";
import { isTourDemoPath, syncTourMock } from "@/lib/tour-mock";
import { Presence } from "@/components/ui/motion";
import TourOffer from "./TourOffer";
import TourOverlay from "./TourOverlay";
import type { Tour } from "./types";

interface Run {
  id: string;
  step: number;
  language?: "vi" | "en";
}

interface TourState {
  /** The guides this user may take. */
  tours: Tour[];
  done: string[];
  start: (id: string) => void;
  /** Whether a guide is currently running in sandboxed sample-data mode. */
  active: boolean;
  /** Keep the auto-collapsing sidebar expanded while the current step targets it. */
  expandSidebar: boolean;
  /** Changes when a step switches mock phase so the page reloads its updated sample state. */
  phaseKey: string;
}

const TourContext = createContext<TourState>({
  tours: [],
  done: [],
  start: () => undefined,
  active: false,
  expandSidebar: false,
  phaseKey: "live",
});

const RUN_KEY = "smart-ticket:tour-run";
const doneKey = (userId: string) => `smart-ticket:tours-done:${userId}`;
const SIDEBAR_TARGETS = /^(aside\b|\[data-tour="(area-switch|nav-|account|guides-link))/;

function read<T>(storage: () => Storage, key: string, fallback: T): T {
  try {
    const raw = storage().getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(storage: () => Storage, key: string, value: unknown) {
  try {
    if (value === null) storage().removeItem(key);
    else storage().setItem(key, JSON.stringify(value));
  } catch {
    // Storage is blocked: the guide runs unremembered.
  }
}

/** Whether the current page is the one `href` names, query included. */
function isAt(href: string, pathname: string, search: URLSearchParams): boolean {
  const url = new URL(href, "http://x");
  if (url.pathname !== pathname) return false;
  return [...url.searchParams].every(([k, v]) => search.get(k) === v);
}

export function TourProvider({ children }: { children: ReactNode }) {
  const { locale, setLocale } = useI18n();
  const { user } = useAuth();
  const router = useRouter();
  const pathname = usePathname() ?? "";
  const search = useSearchParams();
  const [run, setRun] = useState<Run | null>(null);
  const [done, setDone] = useState<string[]>([]);
  const [offering, setOffering] = useState(false);
  const returnToRef = useRef<string | null>(null);

  const tours = useMemo(
    () =>
      user
        ? TOURS.filter((t) => t.audience(user)).map((t) => ({
            ...t,
            steps: t.steps.filter((s) => !s.when || s.when(user)),
          }))
        : [],
    [user],
  );
  const tour = run ? tours.find((t) => t.id === run.id) ?? null : null;
  const step = tour && run ? tour.steps[run.step] ?? null : null;
  const active = Boolean(tour && step && run && user);

  // Sync sandboxed mock data synchronously before children mount/remount on key change.
  syncTourMock(active ? user : null, active && tour ? tour.id : null, active && step ? step.mockPhase ?? null : null);

  useEffect(() => {
    return () => syncTourMock(null, null, null);
  }, []);

  const settledFor = useRef<string | null>(null);

  useEffect(() => {
    if (!user) {
      if (settledFor.current) write(() => sessionStorage, RUN_KEY, null);
      settledFor.current = null;
      syncTourMock(null, null, null);
      setRun(null);
      setOffering(false);
      return;
    }
    if (settledFor.current === user.id || /^\/(login|auth)/.test(pathname)) return;
    settledFor.current = user.id;
    const seen = read<string[]>(() => localStorage, doneKey(user.id), []);
    setDone(seen);
    const saved = read<Run | null>(() => sessionStorage, RUN_KEY, null);
    if (saved) setRun(saved);
    else if (!seen.includes(FIRST_TOUR)) setOffering(true);
    // Settles the guide state once per sign-in.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id, pathname]);

  useEffect(() => {
    if (settledFor.current) write(() => sessionStorage, RUN_KEY, run);
  }, [run]);

  const resolvedDemoHref = useMemo(() => {
    if (!step?.demoHref || !user) return null;
    return typeof step.demoHref === "function" ? step.demoHref(user) : step.demoHref;
  }, [step, user]);

  useEffect(() => {
    if (!step) return;
    const qs = search ?? new URLSearchParams();
    if (step.href && !isAt(step.href, pathname, qs)) {
      router.push(step.href);
      return;
    }
    if (step.path && !new RegExp(step.path).test(pathname) && resolvedDemoHref && !step.wait) {
      router.push(resolvedDemoHref);
    }
    // Opens the step's page when the step starts.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run?.id, run?.step]);

  const finish = useCallback(() => {
    if (user && run) {
      const next = [...new Set([...done, run.id])];
      setDone(next);
      write(() => localStorage, doneKey(user.id), next);
    }
    syncTourMock(null, null, null);
    setRun(null);
    if (isTourDemoPath(pathname)) {
      router.replace(returnToRef.current ?? "/guides");
    }
    returnToRef.current = null;
  }, [user, run, done, pathname, router]);

  const start = useCallback(
    (id: string) => {
      if (!isTourDemoPath(pathname)) {
        const qs = search?.toString();
        returnToRef.current = qs ? `${pathname}?${qs}` : pathname;
      }
      setOffering(false);
      setRun({ id, step: 0 });
    },
    [pathname, search],
  );

  const answerOffer = (language: "vi" | "en" | null) => {
    setOffering(false);
    if (language) {
      setLocale(language);
      start(FIRST_TOUR);
      setRun({ id: FIRST_TOUR, step: 0, language });
    } else if (user) {
      const next = [...new Set([...done, FIRST_TOUR])];
      setDone(next);
      write(() => localStorage, doneKey(user.id), next);
    }
  };

  const openSample = useCallback(() => {
    if (resolvedDemoHref) router.push(resolvedDemoHref);
  }, [resolvedDemoHref, router]);

  const expandSidebar = Boolean(active && (step?.expandSidebar || (step?.target && SIDEBAR_TARGETS.test(step.target))));
  const sandboxModeKey = active && tour ? `tour:${tour.id}` : "live";
  const phaseKey = active && tour ? `${tour.id}:${step?.mockPhase ?? "default"}` : "live";

  const value = useMemo<TourState>(
    () => ({ tours, done, start, active, expandSidebar, phaseKey }),
    [tours, done, start, active, expandSidebar, phaseKey],
  );

  return (
    <TourContext.Provider value={value}>
      <Fragment key={sandboxModeKey}>{children}</Fragment>
      <Presence
        show={Boolean(offering && !run && user)}
        className="fixed right-4 bottom-4 z-30 w-[min(360px,calc(100vw-2rem))]"
        enterClassName="motion-toast-in"
        exitClassName="motion-toast-out"
      >
        <TourOffer onAnswer={answerOffer} />
      </Presence>
      {tour && step && run && user && (
        <TourOverlay
          key={run.id}
          step={step}
          index={run.step}
          count={tour.steps.length}
          language={locale}
          sandbox
          onBack={() => setRun({ ...run, step: Math.max(0, run.step - 1) })}
          onNext={() => (run.step + 1 >= tour.steps.length ? finish() : setRun({ ...run, step: run.step + 1 }))}
          onOpenSample={resolvedDemoHref ? openSample : undefined}
          onClose={finish}
          pathname={pathname}
        />
      )}
    </TourContext.Provider>
  );
}

export function useTours(): TourState {
  return useContext(TourContext);
}
