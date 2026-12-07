"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { Dialog as DialogPrimitive } from "radix-ui";
import {
  BarChart3,
  Bell,
  BookOpen,
  Briefcase,
  Building2,
  CalendarClock,
  CircleHelp,
  ClipboardCheck,
  Clock,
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
  Settings,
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
import { useI18n, type MessageKey } from "@/lib/i18n";
import { P, can } from "@/lib/permissions";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { ConfirmDialog } from "@/components/ui/confirm";
import AgentPanel from "./AgentPanel";
import NotificationBell from "./NotificationBell";
import { ThemeLangControls } from "./ThemeLangControls";
import { useTours } from "./tour/TourProvider";

const ADMIN_GROUP_KEYS: Record<string, MessageKey> = {
  Insights: "admin.group.Insights",
  Governance: "admin.group.Governance",
  Settings: "admin.group.Settings",
};

const ADMIN_LINK_KEYS: Record<string, MessageKey> = {
  Dashboard: "admin.link.Dashboard",
  Reports: "admin.link.Reports",
  "Security alerts": "admin.link.Security alerts",
  "Help pages": "admin.link.Help pages",
  "Authority queue": "admin.link.Authority queue",
  "All help pages": "admin.link.All help pages",
  "Authority log": "admin.link.Authority log",
  Rollout: "admin.link.Rollout",
  Thresholds: "admin.link.Thresholds",
  Categories: "admin.link.Categories",
  Customers: "admin.link.Customers",
  Workflows: "admin.link.Workflows",
  SLA: "admin.link.SLA",
  Policies: "admin.link.Policies",
  Calendars: "admin.link.Calendars",
  Holidays: "admin.link.Holidays",
  "People & access": "admin.link.People & access",
  People: "admin.link.People",
  Departments: "admin.link.Departments",
  Roles: "admin.link.Roles",
  "Access reviews": "admin.link.Access reviews",
  Notifications: "admin.link.Notifications",
  Matrix: "admin.link.Matrix",
  "Delivery log": "admin.link.Delivery log",
  Webhooks: "admin.link.Webhooks",
  Runbooks: "admin.link.Runbooks",
};

function adminIconFor(link: AdminLink): LucideIcon {
  if (link.href.startsWith("/admin/dashboard")) return LayoutDashboard;
  if (link.href.startsWith("/admin/reports")) return BarChart3;
  if (link.href.startsWith("/admin/security")) return ShieldAlert;
  if (link.href.startsWith("/admin/kb")) return BookOpen;
  if (link.href.startsWith("/admin/settings/rollout") || link.href.startsWith("/admin/settings/thresholds"))
    return SlidersHorizontal;
  if (link.href.startsWith("/admin/settings/tags") || link.href.startsWith("/admin/settings/categories")) return Tags;
  if (link.href.startsWith("/admin/settings/customers")) return Building2;
  if (link.href.startsWith("/admin/settings/workflows")) return GitBranch;
  if (link.href.startsWith("/admin/settings/sla")) return Clock;
  if (
    link.href.startsWith("/admin/settings/people") ||
    link.href.startsWith("/admin/settings/departments") ||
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

const HOVER_OPEN_MS = 80;
const HOVER_CLOSE_MS = 180;

export default function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "";
  const search = useSearchParams();
  const { user } = useAuth();
  const { t } = useI18n();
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
    />
  );

  return (
    <div className="flex min-h-dvh flex-col lg:flex-row">
      <a
        href="#main"
        className="sr-only z-[70] rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        {t("nav.skipToContent")}
      </a>

      <header className="sticky top-0 z-40 flex h-14 items-center justify-between gap-2 border-b border-border bg-card/95 px-2 backdrop-blur-sm lg:hidden">
        <button
          type="button"
          onClick={() => setDrawer(true)}
          aria-label={t("nav.openNav")}
          className="inline-flex size-11 items-center justify-center rounded-md text-foreground hover:bg-muted"
        >
          <Menu className="size-5" />
        </button>
        <Link href={home} className="min-w-0 flex-1 truncate">
          <Brand collapsed={false} />
        </Link>
        <ThemeLangControls variant="header" />
        <NotificationBell />
      </header>

      <DialogPrimitive.Root open={drawer} onOpenChange={setDrawer}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-[rgb(22_21_19/0.45)] duration-200 ease-out data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:duration-150 data-[state=open]:animate-in data-[state=open]:fade-in-0 lg:hidden" />
          <DialogPrimitive.Content className="fixed inset-y-0 left-0 z-50 flex w-[min(300px,86vw)] flex-col bg-card shadow-float duration-200 ease-out data-[state=closed]:animate-out data-[state=closed]:slide-out-to-left data-[state=closed]:duration-150 data-[state=open]:animate-in data-[state=open]:slide-in-from-left lg:hidden">
            <DialogPrimitive.Title className="sr-only">{t("nav.navTitle")}</DialogPrimitive.Title>
            <DialogPrimitive.Description className="sr-only">{t("nav.navDesc")}</DialogPrimitive.Description>
            <div className="flex h-14 items-center justify-between border-b border-border pr-2 pl-5">
              <Brand collapsed={false} />
              <DialogPrimitive.Close aria-label={t("nav.closeNav")} className="inline-flex size-11 items-center justify-center rounded-md hover:bg-muted">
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
          <Link href={home} className="min-w-0" title={t("brand.title")}>
            <Brand collapsed={collapsed} />
          </Link>
          {!collapsed && (
            <div className="flex shrink-0 items-center gap-0.5">
              <NotificationBell onOpenChange={setBellOpen} />
              <button
                type="button"
                onClick={() => setPinned((p) => !p)}
                aria-label={pinned ? t("nav.unpin") : t("nav.pin")}
                title={pinned ? t("nav.unpin") : t("nav.pin")}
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
  const { t } = useI18n();
  return (
    <span className="flex items-center gap-2.5">
      <span aria-hidden className="flex size-7 shrink-0 items-center justify-center rounded-md bg-primary font-display text-sm font-semibold text-primary-foreground">
        S
      </span>
      {!collapsed && (
        <span className="min-w-0 leading-tight">
          <span className="block truncate text-sm font-semibold">{t("brand.title")}</span>
          <span className="eyebrow block !text-[10px] !leading-3">{t("brand.subtitle")}</span>
        </span>
      )}
    </span>
  );
}

function Navigation({
  user,
  pathname,
  collapsed,
  onBellOpenChange,
  onDialogOpenChange,
}: {
  user: CurrentUser;
  pathname: string;
  collapsed: boolean;
  onBellOpenChange?: (open: boolean) => void;
  onDialogOpenChange?: (open: boolean) => void;
}) {
  const { logout } = useAuth();
  const { t: tr } = useI18n();
  const [youOpen, setYouOpen] = useState(false);
  const [confirmingSignOut, setConfirmingSignOut] = useState(false);
  const area = areaOf(pathname);
  const admin = adminGroups(user);
  const allTeams = can(user, P.teamsManage);

  const youItems = (
    <ul className="flex flex-col gap-0.5 text-[13px]" onClick={() => setYou(false)}>
      <NavItem href="/guides" icon={CircleHelp} label={tr("nav.guides")} collapsed={false} active={pathname === "/guides"} quiet>
        {tr("nav.guides")}
      </NavItem>
      <NavItem href="/me/notifications" icon={Bell} label={tr("nav.myNotifications")} collapsed={false} active={pathname === "/me/notifications"} quiet>
        {tr("nav.myNotifications")}
      </NavItem>
      {can(user, P.availabilityOwn) && (
        <NavItem href="/me/availability" icon={CalendarClock} label={tr("nav.myAvailability")} collapsed={false} active={pathname === "/me/availability"} quiet>
          {tr("nav.myAvailability")}
        </NavItem>
      )}
      <NavItem href="/me/access" icon={KeyRound} label={tr("nav.myAccess")} collapsed={false} active={pathname === "/me/access"} quiet>
        {tr("nav.myAccess")}
      </NavItem>
      {can(user, P.reviewRespond) && (
        <NavItem href="/me/access-reviews" icon={ClipboardCheck} label={tr("nav.accessReviews")} collapsed={false} active={pathname === "/me/access-reviews"} quiet>
          {tr("nav.accessReviews")}
        </NavItem>
      )}
    </ul>
  );

  const setYou = (open: boolean) => {
    setYouOpen(open);
    onDialogOpenChange?.(open);
  };

  const youMenu = (
    <Popover open={youOpen} onOpenChange={setYou}>
      <PopoverTrigger asChild>
        <button
          type="button"
          title={tr("nav.yourSettings")}
          aria-label={tr("nav.yourSettings")}
          data-tour="guides-link"
          className="flex size-9 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground"
        >
          <Settings className="size-4" aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent side="right" align="end" sideOffset={8} collisionPadding={8} className="w-56 p-2" aria-label={tr("nav.yourSettings")}>
        {youItems}
      </PopoverContent>
    </Popover>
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
              title={area === "admin" ? tr("nav.switchToWorkspace") : tr("nav.switchToAdmin")}
              aria-label={area === "admin" ? tr("nav.switchToWorkspace") : tr("nav.switchToAdmin")}
              className="flex size-9 items-center justify-center rounded-md bg-muted text-foreground hover:bg-primary-soft hover:text-primary"
            >
              {area === "admin" ? <Shield className="size-4" aria-hidden /> : <Briefcase className="size-4" aria-hidden />}
            </Link>
          </div>
        ) : (
          <div className="mx-3 mt-3 mb-4 grid grid-cols-2 rounded-md bg-muted p-0.5 text-xs lg:mt-0" data-tour="area-switch">
            <AreaTab href="/tickets" active={area === "workspace"}>
              {tr("nav.workspace")}
            </AreaTab>
            <AreaTab href="/admin" active={area === "admin"}>
              {tr("nav.admin")}
            </AreaTab>
          </div>
        ))}

      <nav
        aria-label="Main"
        className={cn("scrollbar-none flex-1 overflow-y-auto pt-1 text-sm", collapsed ? "px-2" : "px-3")}
      >
        {area === "admin" ? (
          admin.map((g) => {
            const groupLabel = ADMIN_GROUP_KEYS[g.label] ? tr(ADMIN_GROUP_KEYS[g.label]) : g.label;
            return (
              <Group key={g.label} label={groupLabel} tourKey={g.label} collapsed={collapsed}>
                {g.links.map((l) => {
                  const linkLabel = ADMIN_LINK_KEYS[l.label] ? tr(ADMIN_LINK_KEYS[l.label]) : l.label;
                  return (
                    <NavItem
                      key={l.href}
                      href={l.href}
                      icon={adminIconFor(l)}
                      label={linkLabel}
                      collapsed={collapsed}
                      active={isActive(l, pathname)}
                    >
                      {linkLabel}
                    </NavItem>
                  );
                })}
              </Group>
            );
          })
        ) : (
          <>
            <ul className={cn("flex flex-col gap-0.5", collapsed ? "mb-3" : "mb-5")} data-tour="nav-tickets">
              <NavItem href="/tickets" icon={Inbox} label={tr("nav.work")} collapsed={collapsed} active={pathname.startsWith("/tickets")}>
                {tr("nav.work")}
              </NavItem>
              {can(user, P.incidentsRead) && (
                <NavItem href="/incidents" icon={Siren} label={tr("nav.incidents")} collapsed={collapsed} active={pathname.startsWith("/incidents")}>
                  {tr("nav.incidents")}
                </NavItem>
              )}
            </ul>
            {can(user, P.teamsRead) && ((user.teams ?? []).length > 0 || allTeams) && (
              <Group label={tr("nav.teams")} tourKey="teams" collapsed={collapsed}>
                {(user.teams ?? []).map((t) => (
                  <NavItem
                    key={t.team}
                    href={`/teams/${t.team}/workload`}
                    icon={Users}
                    label={t.name || t.team}
                    collapsed={collapsed}
                    active={pathname.startsWith(`/teams/${t.team}/`)}
                  >
                    {t.name || t.team}
                    {t.role === "lead" && <span className="ml-1.5 text-xs font-normal text-muted-foreground">{tr("nav.lead")}</span>}
                  </NavItem>
                ))}
                {allTeams && (
                  <NavItem href="/teams" icon={Users} label={tr("nav.allTeams")} collapsed={collapsed} active={pathname.startsWith("/teams") && !(user.teams ?? []).some((t) => pathname.startsWith(`/teams/${t.team}/`))}>
                    {tr("nav.allTeams")}
                  </NavItem>
                )}
              </Group>
            )}
            <Group label={tr("nav.knowledge")} tourKey="knowledge" collapsed={collapsed}>
              <NavItem href="/kb" icon={BookOpen} label={tr("nav.helpPages")} collapsed={collapsed} active={pathname.startsWith("/kb")}>
                {tr("nav.helpPages")}
              </NavItem>
            </Group>
            {can(user, P.infraRead) && (
              <Group label={tr("nav.cloud")} tourKey="cloud" collapsed={collapsed}>
                <NavItem href="/infra" icon={Server} label={tr("nav.resources")} collapsed={collapsed} active={pathname.startsWith("/infra")}>
                  {tr("nav.resources")}
                </NavItem>
              </Group>
            )}
            {(can(user, P.securityQueue) || can(user, P.piiAccessLog)) && (
              <Group label={tr("nav.security")} tourKey="security" collapsed={collapsed}>
                {can(user, P.securityQueue) && (
                  <NavItem href="/security/alerts" icon={ShieldAlert} label={tr("nav.alerts")} collapsed={collapsed} active={pathname.startsWith("/security/alerts")}>
                    {tr("nav.alerts")}
                  </NavItem>
                )}
                {can(user, P.piiAccessLog) && (
                  <NavItem href="/security/access-log" icon={FileLock2} label={tr("nav.piiAccessLog")} collapsed={collapsed} active={pathname.startsWith("/security/access-log")}>
                    {tr("nav.piiAccessLog")}
                  </NavItem>
                )}
              </Group>
            )}
          </>
        )}
      </nav>

      <div
        className={cn("border-t border-border py-3 text-sm", collapsed ? "flex flex-col items-center gap-1.5 px-2" : "px-3")}
        data-tour="account"
      >
        <ThemeLangControls compact={collapsed} variant="sidebar" className={collapsed ? "mb-1" : "mb-2.5 justify-between"} />
        {collapsed ? (
          <>
            <NotificationBell compact onOpenChange={onBellOpenChange} />
            <span
              title={`${user.username} (${user.role})`}
              className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted font-mono text-xs font-medium uppercase"
            >
              {user.username.slice(0, 2)}
            </span>
            {youMenu}
            <button
              type="button"
              data-slot="nav-item"
              title={tr("nav.signOut")}
              aria-label={tr("nav.signOut")}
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
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{user.username}</span>
                <span className="block text-xs capitalize text-muted-foreground">{user.role}</span>
              </span>
              {youMenu}
            </div>
            <ul className="flex flex-col gap-0.5 text-[13px]">
              <li>
                <button
                  data-slot="nav-item"
                  onClick={() => setConfirm(true)}
                  className="flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground"
                >
                  <LogOut className="size-4 shrink-0" aria-hidden />
                  {tr("nav.signOut")}
                </button>
              </li>
            </ul>
          </>
        )}
      </div>
      <ConfirmDialog
        open={confirmingSignOut}
        title={tr("nav.signOutTitle")}
        confirmLabel={tr("nav.signOut")}
        onConfirm={logout}
        onClose={() => setConfirm(false)}
      >
        {tr("nav.signOutDesc")}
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

function Group({ label, tourKey, collapsed, children }: { label: string; tourKey?: string; collapsed: boolean; children: ReactNode }) {
  return (
    <div className={collapsed ? "mb-3" : "mb-5"} data-tour={`nav-${(tourKey ?? label).toLowerCase()}`}>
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
