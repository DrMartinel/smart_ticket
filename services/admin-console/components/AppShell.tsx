"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { Dialog as DialogPrimitive } from "radix-ui";
import {
  AlarmClock,
  BarChart3,
  Bell,
  BookOpen,
  Briefcase,
  Building2,
  CalendarClock,
  CheckCheck,
  ChevronDown,
  CircleHelp,
  ClipboardCheck,
  Clock,
  Columns3,
  Ellipsis,
  FileLock2,
  GitBranch,
  Inbox,
  KeyRound,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  Pin,
  PinOff,
  Server,
  Shield,
  ShieldAlert,
  Siren,
  SlidersHorizontal,
  Tags,
  Terminal,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";
import { useAuth, type CurrentUser } from "@/lib/auth";
import { adminGroups, areaOf, isActive, type AdminLink } from "@/lib/areas";
import { P, can } from "@/lib/permissions";
import { cn } from "@/lib/utils";
import { ConfirmDialog } from "@/components/ui/confirm";
import AgentPanel from "./AgentPanel";
import NotificationBell from "./NotificationBell";
import { useTours } from "./tour/TourProvider";

function adminIconFor(link: AdminLink): LucideIcon {
  if (link.href.startsWith("/admin/dashboard")) return LayoutDashboard;
  if (link.href.startsWith("/admin/reports")) return BarChart3;
  if (link.href.startsWith("/admin/security")) return ShieldAlert;
  if (link.href.startsWith("/admin/kb")) return BookOpen;
  if (link.href.startsWith("/admin/settings/rollout") || link.href.startsWith("/admin/settings/thresholds"))
    return SlidersHorizontal;
  if (link.href.startsWith("/admin/settings/categories")) return Tags;
  if (link.href.startsWith("/admin/settings/customers")) return Building2;
  if (link.href.startsWith("/admin/settings/workflows")) return GitBranch;
  if (link.href.startsWith("/admin/settings/sla")) return Clock;
  if (
    link.href.startsWith("/admin/settings/people") ||
    link.href.startsWith("/admin/settings/departments") ||
    link.href.startsWith("/admin/settings/teams") ||
    link.href.startsWith("/admin/settings/roles") ||
    link.href.startsWith("/admin/settings/access-reviews")
  )
    return Users;
  if (
    link.href.startsWith("/admin/settings/notifications") ||
    link.href.startsWith("/admin/settings/deliveries") ||
    link.href.startsWith("/admin/settings/webhooks")
  )
    return Bell;
  if (link.href.startsWith("/admin/settings/runbooks")) return Terminal;
  return Layers;
}

const MORE_PREFIXES = ["/board", "/sla", "/incidents", "/teams", "/kb", "/infra", "/security", "/guides", "/me"];

const HOVER_OPEN_MS = 80;
const HOVER_CLOSE_MS = 180;

export default function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "";
  const search = useSearchParams();
  const { user } = useAuth();
  const { expandSidebar, phaseKey } = useTours();
  const [drawer, setDrawer] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [bellOpen, setBellOpen] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const hoverTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => setDrawer(false), [pathname, search]);
  useEffect(() => {
    return () => {
      if (hoverTimer.current) clearTimeout(hoverTimer.current);
    };
  }, []);

  if (pathname === "/login" || !user) return <>{children}</>;

  const area = areaOf(pathname);
  const home = area === "admin" ? "/admin" : "/tickets";
  const expanded = pinned || hovered || focused || bellOpen || dialogOpen || expandSidebar;
  const collapsed = !expanded;

  const onEnter = () => {
    if (hoverTimer.current) clearTimeout(hoverTimer.current);
    hoverTimer.current = setTimeout(() => setHovered(true), HOVER_OPEN_MS);
  };

  const onLeave = () => {
    if (hoverTimer.current) clearTimeout(hoverTimer.current);
    hoverTimer.current = setTimeout(() => setHovered(false), HOVER_CLOSE_MS);
  };

  const drawerNav = (
    <Navigation
      user={user}
      pathname={pathname}
      collapsed={false}
      tourRunning={expandSidebar}
    />
  );

  return (
    <div className="flex min-h-dvh flex-col lg:flex-row">
      <a
        href="#main"
        className="sr-only z-[70] rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-40 flex h-14 items-center justify-between gap-2 border-b border-border bg-card/95 px-2 backdrop-blur-sm lg:hidden">
        <button
          type="button"
          onClick={() => setDrawer(true)}
          aria-label="Open navigation"
          className="inline-flex size-11 items-center justify-center rounded-md text-foreground hover:bg-muted"
        >
          <Menu className="size-5" />
        </button>
        <Link href={home} className="min-w-0 flex-1 truncate">
          <Brand collapsed={false} />
        </Link>
        <NotificationBell />
      </header>

      <DialogPrimitive.Root open={drawer} onOpenChange={setDrawer}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-[rgb(22_21_19/0.45)] data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:animate-in data-[state=open]:fade-in-0 lg:hidden" />
          <DialogPrimitive.Content className="fixed inset-y-0 left-0 z-50 flex w-[min(300px,86vw)] flex-col bg-card shadow-float duration-200 data-[state=closed]:animate-out data-[state=closed]:slide-out-to-left data-[state=open]:animate-in data-[state=open]:slide-in-from-left lg:hidden">
            <DialogPrimitive.Title className="sr-only">Navigation</DialogPrimitive.Title>
            <DialogPrimitive.Description className="sr-only">The console&apos;s pages</DialogPrimitive.Description>
            <div className="flex h-14 items-center justify-between border-b border-border pr-2 pl-5">
              <Brand collapsed={false} />
              <DialogPrimitive.Close aria-label="Close navigation" className="inline-flex size-11 items-center justify-center rounded-md hover:bg-muted">
                <X className="size-5" />
              </DialogPrimitive.Close>
            </div>
            {drawerNav}
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>
      </DialogPrimitive.Root>

      {/* Layout spacer: stays slim (56px) when auto-collapsing so content never shifts on hover */}
      <div
        aria-hidden
        className={cn(
          "hidden shrink-0 transition-[width] duration-200 ease-out lg:block",
          pinned ? "w-60" : "w-14",
        )}
      />

      {/* Desktop auto-collapsing icon rail; expands as an overlay on hover or keyboard focus */}
      <aside
        onMouseEnter={onEnter}
        onMouseLeave={onLeave}
        onFocusCapture={() => setFocused(true)}
        onBlurCapture={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setFocused(false);
        }}
        className={cn(
          "fixed inset-y-0 left-0 z-30 hidden h-dvh flex-col overflow-x-hidden border-r border-border bg-card transition-[width,box-shadow] duration-200 ease-out lg:flex",
          expanded ? "w-60" : "w-14",
          expanded && !pinned && "shadow-float",
        )}
      >
        <div
          className={cn(
            "flex h-16 shrink-0 items-center",
            collapsed ? "justify-center px-2" : "justify-between gap-1 pr-2 pl-4",
          )}
        >
          <Link href={home} className="min-w-0" title="Smart Ticket">
            <Brand collapsed={collapsed} />
          </Link>
          {!collapsed && (
            <div className="flex shrink-0 items-center gap-0.5">
              <NotificationBell onOpenChange={setBellOpen} />
              <button
                type="button"
                onClick={() => setPinned((p) => !p)}
                aria-label={pinned ? "Unpin sidebar (auto-collapse)" : "Pin sidebar open"}
                title={pinned ? "Unpin sidebar (auto-collapse)" : "Pin sidebar open"}
                className="inline-flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                {pinned ? <PinOff className="size-4" aria-hidden /> : <Pin className="size-4" aria-hidden />}
              </button>
            </div>
          )}
        </div>
        <Navigation
          user={user}
          pathname={pathname}
          collapsed={collapsed}
          tourRunning={expandSidebar}
          onBellOpenChange={setBellOpen}
          onDialogOpenChange={setDialogOpen}
        />
      </aside>

      <main id="main" tabIndex={-1} className="min-w-0 flex-1 px-4 py-5 outline-none sm:px-6 sm:py-6 lg:px-8 lg:py-7">
        <Fragment key={phaseKey}>{children}</Fragment>
      </main>
      {area !== "admin" && can(user, P.agentUse) && can(user, P.ticketsRead) && <AgentPanel />}
    </div>
  );
}

function Brand({ collapsed }: { collapsed: boolean }) {
  return (
    <span className="flex items-center gap-2.5">
      <span aria-hidden className="flex size-7 shrink-0 items-center justify-center rounded-md bg-primary font-display text-sm font-semibold text-primary-foreground">
        S
      </span>
      {!collapsed && (
        <span className="min-w-0 leading-tight">
          <span className="block truncate text-sm font-semibold">Smart Ticket</span>
          <span className="eyebrow block !text-[10px] !leading-3">Support console</span>
        </span>
      )}
    </span>
  );
}

function Navigation({
  user,
  pathname,
  collapsed,
  tourRunning,
  onBellOpenChange,
  onDialogOpenChange,
}: {
  user: CurrentUser;
  pathname: string;
  collapsed: boolean;
  tourRunning: boolean;
  onBellOpenChange?: (open: boolean) => void;
  onDialogOpenChange?: (open: boolean) => void;
}) {
  const { logout } = useAuth();
  const [confirmingSignOut, setConfirmingSignOut] = useState(false);
  const area = areaOf(pathname);
  const admin = adminGroups(user);
  const [moreOpen, setMoreOpen] = useState<boolean | null>(null);
  const inMore = MORE_PREFIXES.some((p) => pathname.startsWith(p));
  const moreIsOpen = tourRunning || (moreOpen ?? inMore);
  const allTeams = can(user, P.teamsManage);

  const youItems = (
    <>
      <NavItem href="/guides" icon={CircleHelp} label="Guides" collapsed={collapsed} active={pathname === "/guides"} quiet tour="guides-link">
        Guides
      </NavItem>
      <NavItem href="/me/notifications" icon={Bell} label="My notifications" collapsed={collapsed} active={pathname === "/me/notifications"} quiet>
        My notifications
      </NavItem>
      {can(user, P.availabilityOwn) && (
        <NavItem href="/me/availability" icon={CalendarClock} label="My availability" collapsed={collapsed} active={pathname === "/me/availability"} quiet>
          My availability
        </NavItem>
      )}
      <NavItem href="/me/access" icon={KeyRound} label="My access" collapsed={collapsed} active={pathname === "/me/access"} quiet>
        My access
      </NavItem>
      {can(user, P.reviewRespond) && (
        <NavItem href="/me/access-reviews" icon={ClipboardCheck} label="Access reviews" collapsed={collapsed} active={pathname === "/me/access-reviews"} quiet>
          Access reviews
        </NavItem>
      )}
    </>
  );

  const setConfirm = (open: boolean) => {
    setConfirmingSignOut(open);
    onDialogOpenChange?.(open);
  };

  return (
    <>
      {admin.length > 0 &&
        (collapsed ? (
          <div className="mb-3 flex justify-center px-2" data-tour="area-switch">
            <Link
              href={area === "admin" ? "/tickets" : "/admin"}
              title={area === "admin" ? "Admin area — switch to Workspace" : "Workspace — switch to Admin"}
              aria-label={area === "admin" ? "Switch to Workspace" : "Switch to Admin"}
              className="flex size-9 items-center justify-center rounded-md bg-muted text-foreground hover:bg-primary-soft hover:text-primary"
            >
              {area === "admin" ? <Shield className="size-4" aria-hidden /> : <Briefcase className="size-4" aria-hidden />}
            </Link>
          </div>
        ) : (
          <div className="mx-3 mt-3 mb-4 grid grid-cols-2 rounded-md bg-muted p-0.5 text-xs lg:mt-0" data-tour="area-switch">
            <AreaTab href="/tickets" active={area === "workspace"}>
              Workspace
            </AreaTab>
            <AreaTab href="/admin" active={area === "admin"}>
              Admin
            </AreaTab>
          </div>
        ))}

      <nav
        aria-label="Main"
        className={cn("scrollbar-none flex-1 overflow-y-auto pt-1 text-sm", collapsed ? "px-2" : "px-3")}
      >
        {area === "admin" ? (
          admin.map((g) => (
            <Group key={g.label} label={g.label} collapsed={collapsed}>
              {g.links.map((l) => (
                <NavItem
                  key={l.href}
                  href={l.href}
                  icon={adminIconFor(l)}
                  label={l.label}
                  collapsed={collapsed}
                  active={isActive(l, pathname)}
                >
                  {l.label}
                </NavItem>
              ))}
            </Group>
          ))
        ) : (
          <>
            <ul className="mb-1" data-tour="nav-tickets">
              <NavItem href="/tickets" icon={Inbox} label="Work" collapsed={collapsed} active={pathname.startsWith("/tickets")}>
                Work
              </NavItem>
            </ul>
            <div className={collapsed ? "mb-3" : "mb-5"}>
              <button
                type="button"
                data-slot="nav-item"
                aria-expanded={moreIsOpen}
                title={collapsed ? "More" : undefined}
                aria-label={collapsed ? "More" : undefined}
                onClick={() => setMoreOpen(!moreIsOpen)}
                className={cn(
                  "flex items-center rounded-md transition-colors duration-150 hover:bg-muted",
                  collapsed ? "mx-auto size-9 justify-center" : "w-full gap-2.5 px-2 py-1.5",
                )}
              >
                <Ellipsis className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                {!collapsed && <span className="min-w-0 flex-1 truncate text-left">More</span>}
                {!collapsed && (
                  <ChevronDown
                    className={cn("size-4 shrink-0 text-muted-foreground transition-transform duration-150", moreIsOpen && "rotate-180")}
                    aria-hidden
                  />
                )}
              </button>
            </div>
            {moreIsOpen && (
              <>
                <Group label="Lists" collapsed={collapsed}>
                  <NavItem href="/tickets?view=resolved" icon={CheckCheck} label="Finished tickets" collapsed={collapsed} active={false}>
                    Finished tickets
                  </NavItem>
                  {can(user, P.ticketsAllCategories) && (
                    <NavItem href="/board" icon={Columns3} label="Board" collapsed={collapsed} active={pathname.startsWith("/board")}>
                      Board
                    </NavItem>
                  )}
                  {can(user, P.slaRead) && (
                    <NavItem href="/sla" icon={AlarmClock} label="Late or due soon" collapsed={collapsed} active={pathname === "/sla"}>
                      Late or due soon
                    </NavItem>
                  )}
                  {can(user, P.incidentsRead) && (
                    <NavItem href="/incidents" icon={Siren} label="Incidents" collapsed={collapsed} active={pathname.startsWith("/incidents")}>
                      Incidents
                    </NavItem>
                  )}
                </Group>
            {can(user, P.teamsRead) && ((user.teams ?? []).length > 0 || allTeams) && (
              <Group label="Teams" collapsed={collapsed}>
                {(user.teams ?? []).map((t) => (
                  <NavItem
                    key={t.team}
                    href={`/teams/${t.team}`}
                    icon={Users}
                    label={t.team}
                    collapsed={collapsed}
                    active={pathname === `/teams/${t.team}` || pathname.startsWith(`/teams/${t.team}/`)}
                  >
                    {t.team}
                    {t.role === "lead" && <span className="ml-1.5 text-xs font-normal text-muted-foreground">lead</span>}
                  </NavItem>
                ))}
                {allTeams && (user.teams ?? []).length === 0 && (
                  <NavItem href="/teams" icon={Users} label="All teams" collapsed={collapsed} active={pathname.startsWith("/teams")}>
                    All teams
                  </NavItem>
                )}
              </Group>
            )}
            <Group label="Knowledge" collapsed={collapsed}>
              <NavItem href="/kb" icon={BookOpen} label="Help pages" collapsed={collapsed} active={pathname.startsWith("/kb")}>
                Help pages
              </NavItem>
            </Group>
            {can(user, P.infraRead) && (
              <Group label="Cloud" collapsed={collapsed}>
                <NavItem href="/infra" icon={Server} label="Resources" collapsed={collapsed} active={pathname.startsWith("/infra")}>
                  Resources
                </NavItem>
              </Group>
            )}
            {(can(user, P.securityQueue) || can(user, P.piiAccessLog)) && (
              <Group label="Security" collapsed={collapsed}>
                {can(user, P.securityQueue) && (
                  <NavItem href="/security/alerts" icon={ShieldAlert} label="Alerts" collapsed={collapsed} active={pathname.startsWith("/security/alerts")}>
                    Alerts
                  </NavItem>
                )}
                {can(user, P.piiAccessLog) && (
                  <NavItem href="/security/access-log" icon={FileLock2} label="PII access log" collapsed={collapsed} active={pathname.startsWith("/security/access-log")}>
                    PII access log
                  </NavItem>
                )}
              </Group>
            )}
                <Group label="You" collapsed={collapsed}>
                  {youItems}
                </Group>
              </>
            )}
          </>
        )}
      </nav>

      <div
        className={cn("border-t border-border py-3 text-sm", collapsed ? "flex flex-col items-center gap-1.5 px-2" : "px-3")}
        data-tour="account"
      >
        {collapsed ? (
          <>
            <NotificationBell compact onOpenChange={onBellOpenChange} />
            <span
              title={`${user.username} (${user.role})`}
              className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted font-mono text-xs font-medium uppercase"
            >
              {user.username.slice(0, 2)}
            </span>
            <button
              type="button"
              data-slot="nav-item"
              title="Sign out"
              aria-label="Sign out"
              onClick={() => setConfirm(true)}
              className="flex size-9 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground"
            >
              <LogOut className="size-4" aria-hidden />
            </button>
          </>
        ) : (
          <>
            <div className="flex items-center gap-2.5 px-2 pb-2">
              <span aria-hidden className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted font-mono text-xs font-medium uppercase">
                {user.username.slice(0, 2)}
              </span>
              <span className="min-w-0">
                <span className="block truncate font-medium">{user.username}</span>
                <span className="block text-xs capitalize text-muted-foreground">{user.role}</span>
              </span>
            </div>
            <ul className="flex flex-col gap-0.5 text-[13px]">
              {area === "admin" && youItems}
              <li>
                <button
                  data-slot="nav-item"
                  onClick={() => setConfirm(true)}
                  className="flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground"
                >
                  <LogOut className="size-4 shrink-0" aria-hidden />
                  Sign out
                </button>
              </li>
            </ul>
          </>
        )}
      </div>
      <ConfirmDialog
        open={confirmingSignOut}
        title="Sign out?"
        confirmLabel="Sign out"
        onConfirm={logout}
        onClose={() => setConfirm(false)}
      >
        You&apos;ll be signed out of the support console and of your company account in this browser.
      </ConfirmDialog>
    </>
  );
}

function AreaTab({ href, active, children }: { href: string; active: boolean; children: ReactNode }) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex min-h-8 items-center justify-center rounded-[5px] text-center transition-colors duration-150",
        active ? "bg-card font-medium text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
      )}
    >
      {children}
    </Link>
  );
}

function Group({ label, collapsed, children }: { label: string; collapsed: boolean; children: ReactNode }) {
  return (
    <div className={collapsed ? "mb-3" : "mb-5"} data-tour={`nav-${label.toLowerCase()}`}>
      {collapsed ? (
        <div className="mx-1 mb-2 border-t border-border/60 first:hidden" aria-hidden />
      ) : (
        <p className="eyebrow px-2 pb-1.5">{label}</p>
      )}
      <ul className="flex flex-col gap-0.5">{children}</ul>
    </div>
  );
}

function NavItem({
  href,
  active,
  count,
  icon: Icon,
  label,
  collapsed,
  emphasise = false,
  quiet = false,
  tour,
  children,
}: {
  href: string;
  active: boolean;
  count?: number;
  icon?: LucideIcon;
  label?: string;
  collapsed: boolean;
  emphasise?: boolean;
  quiet?: boolean;
  tour?: string;
  children: ReactNode;
}) {
  return (
    <li>
      <Link
        href={href}
        data-slot="nav-item"
        data-tour={tour}
        title={collapsed ? (count !== undefined ? `${label ?? ""} (${count})` : label) : undefined}
        aria-label={collapsed ? label : undefined}
        aria-current={active ? "page" : undefined}
        className={cn(
          "relative flex items-center rounded-md transition-colors duration-150",
          collapsed ? "mx-auto size-9 justify-center" : "gap-2.5 px-2 py-1.5",
          active
            ? cn(
                "bg-primary-soft font-medium text-primary",
                !collapsed && "before:absolute before:inset-y-1.5 before:-left-3 before:w-0.5 before:rounded-r before:bg-primary",
              )
            : quiet
              ? "text-muted-foreground hover:bg-muted hover:text-foreground"
              : "hover:bg-muted",
        )}
      >
        {Icon && <Icon className={cn("size-4 shrink-0", active ? "text-primary" : "text-muted-foreground")} aria-hidden />}
        {collapsed && emphasise && count !== undefined && count > 0 && (
          <span className="absolute top-1.5 right-1.5 size-2 rounded-full bg-warn" aria-hidden />
        )}
        {!collapsed && <span className="min-w-0 flex-1 truncate">{children}</span>}
        {!collapsed && count !== undefined && (
          <span
            className={cn(
              "num rounded-sm px-1.5 text-xs",
              emphasise && count > 0 ? "bg-warn-soft font-medium text-warn" : "text-muted-foreground",
            )}
          >
            {count}
          </span>
        )}
      </Link>
    </li>
  );
}
