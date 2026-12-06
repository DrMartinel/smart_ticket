"use client";

// The frame around every signed-in page: an auto-collapsing icon rail on desktop that expands on
// hover (or when pinned) to show new chat, recent conversations, navigation and account; on a
// narrow screen it opens as a drawer from a slim top bar.

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Fragment, useEffect, useRef, useState } from "react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { BookOpen, Building2, Cloud, History, LogOut, Menu, Pin, PinOff, Plus, Ticket, X } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";
import { AGENT_USE, DEPARTMENT_READ, INFRA_READ_OWN } from "@/lib/session";
import { useAssistant } from "./AssistantProvider";
import ConversationHistory from "./ConversationHistory";
import NotificationBell from "./NotificationBell";
import SignOutDialog from "./SignOutDialog";
import { ThemeLangControls } from "./ThemeLangControls";
import { useTours } from "./tour/TourProvider";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const BARE = ["/login", "/auth"];
const HOVER_OPEN_MS = 80;
const HOVER_CLOSE_MS = 180;

function SidebarBody({
  collapsed = false,
  pinned = false,
  onTogglePin,
  onBellOpenChange,
  onDialogOpenChange,
}: {
  collapsed?: boolean;
  pinned?: boolean;
  onTogglePin?: () => void;
  onBellOpenChange?: (open: boolean) => void;
  onDialogOpenChange?: (open: boolean) => void;
}) {
  const { user, logout } = useAuth();
  const { t } = useI18n();
  const [confirmingSignOut, setConfirmingSignOut] = useState(false);
  const assistant = useAssistant();
  const path = usePathname();
  const router = useRouter();
  const canChat = !!user?.permissions?.includes(AGENT_USE);
  const currentId = assistant.rows.find((r) => r.kind === "server")?.turn.conversation_id ?? null;
  const links = [
    { href: "/tickets", label: t("nav.myTickets"), icon: Ticket },
    ...(user?.permissions?.includes(INFRA_READ_OWN) ? [{ href: "/cloud", label: t("nav.cloud"), icon: Cloud }] : []),
    ...(user?.permissions?.includes(DEPARTMENT_READ) ? [{ href: "/department", label: t("nav.department"), icon: Building2 }] : []),
    { href: "/guides", label: t("nav.guides"), icon: BookOpen, tour: "guides-link" },
  ];
  const onProfile = path.startsWith("/profile");

  const setConfirm = (next: boolean) => {
    setConfirmingSignOut(next);
    onDialogOpenChange?.(next);
  };

  return (
    <div className={cn("flex h-full min-h-0 flex-col gap-4", collapsed ? "items-center px-2 py-3" : "p-3")}>
      <div className={cn("flex shrink-0 items-center", collapsed ? "justify-center" : "justify-between gap-1")}>
        <Link href="/" title={t("brand.title")} className={cn("group flex min-w-0 items-center gap-2.5 rounded-md", collapsed ? "p-0" : "px-1")}>
          <span aria-hidden className="flex size-7 shrink-0 items-center justify-center rounded-md bg-primary font-display text-sm font-semibold text-primary-foreground transition-transform duration-150 group-hover:scale-105">
            S
          </span>
          {!collapsed && (
            <span className="flex min-w-0 flex-col leading-tight">
              <span className="truncate text-sm font-semibold">{t("brand.title")}</span>
              <span className="truncate text-2xs text-muted-foreground">{t("brand.subtitle")}</span>
            </span>
          )}
        </Link>
        {!collapsed && onTogglePin && (
          <button
            type="button"
            onClick={onTogglePin}
            aria-label={pinned ? t("nav.unpin") : t("nav.pin")}
            title={pinned ? t("nav.unpin") : t("nav.pin")}
            className="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            {pinned ? <PinOff className="size-4" aria-hidden /> : <Pin className="size-4" aria-hidden />}
          </button>
        )}
      </div>

      {canChat && (
        <Button
          variant="outline"
          size={collapsed ? "sm" : "default"}
          title={collapsed ? t("nav.newChat") : undefined}
          aria-label={collapsed ? t("nav.newChat") : undefined}
          onClick={() => {
            void assistant.startNew();
            router.push("/");
          }}
          disabled={assistant.rows.some((r) => r.kind === "sending")}
          className={collapsed ? "size-9 p-0" : "justify-start"}
        >
          <Plus aria-hidden /> {!collapsed && t("nav.newChat")}
        </Button>
      )}

      <nav aria-label={t("nav.mainAria")} className={cn("flex flex-col gap-0.5", collapsed ? "items-center" : "w-full")}>
        {links.map(({ href, label, icon: Icon, tour }) => {
          const active = path.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              data-slot="nav-item"
              data-tour={tour}
              title={collapsed ? label : undefined}
              aria-label={collapsed ? label : undefined}
              aria-current={active ? "page" : undefined}
              className={cn(
                "inline-flex items-center rounded-md text-sm font-medium transition-colors",
                collapsed ? "size-9 justify-center" : "h-9 gap-2 px-2",
                active ? "bg-primary-soft text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              {!collapsed && label}
            </Link>
          );
        })}
      </nav>

      {canChat && !collapsed ? (
        <ConversationHistory
          history={assistant.history}
          error={assistant.historyError}
          currentId={path === "/" ? currentId : null}
          onOpen={(id) => {
            void assistant.open(id);
            router.push("/");
          }}
          onDelete={assistant.deleteConversations}
        />
      ) : (
        <div className="flex flex-1 flex-col items-center pt-2">
          {canChat && collapsed && (assistant.history?.length ?? 0) > 0 && (
            <span
              title={t("nav.recentTooltip", { count: assistant.history?.length ?? 0 })}
              className="flex size-9 items-center justify-center rounded-md text-muted-foreground/70"
            >
              <History className="size-4" aria-hidden />
            </span>
          )}
        </div>
      )}

      <div
        className={cn(
          "mt-auto flex shrink-0 flex-col gap-2 border-t border-border pt-3",
          collapsed ? "items-center" : "w-full",
        )}
      >
        <ThemeLangControls compact={collapsed} variant="sidebar" className={collapsed ? "" : "justify-between px-1"} />
        <div className={cn("flex", collapsed ? "flex-col items-center gap-1.5" : "w-full items-center gap-1")}>
          {collapsed ? (
            <>
              <NotificationBell compact onOpenChange={onBellOpenChange} />
              {user && (
                <Link
                  href="/profile"
                  title={user.username}
                  aria-label={user.username}
                  aria-current={onProfile ? "page" : undefined}
                  className="flex size-8 items-center justify-center rounded-full bg-muted font-mono text-xs font-medium uppercase text-foreground hover:bg-primary-soft hover:text-primary"
                >
                  {user.username.slice(0, 2)}
                </Link>
              )}
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setConfirm(true)}
                className="size-9 p-0 text-muted-foreground"
                title={t("nav.signOut")}
                aria-label={t("nav.signOut")}
              >
                <LogOut className="size-4" aria-hidden />
              </Button>
            </>
          ) : (
            <>
              {user && (
                <Link
                  href="/profile"
                  aria-current={onProfile ? "page" : undefined}
                  className="min-w-0 flex-1 truncate rounded-md px-2 py-1.5 text-sm text-muted-foreground hover:text-foreground"
                >
                  {user.username}
                </Link>
              )}
              <NotificationBell onOpenChange={onBellOpenChange} />
              <Button variant="ghost" size="sm" onClick={() => setConfirm(true)} className="text-muted-foreground" title={t("nav.signOut")} aria-label={t("nav.signOut")}>
                <LogOut aria-hidden />
              </Button>
            </>
          )}
        </div>
        <SignOutDialog open={confirmingSignOut} onConfirm={logout} onClose={() => setConfirm(false)} />
      </div>
    </div>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const { t } = useI18n();
  const { expandSidebar, phaseKey } = useTours();
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [bellOpen, setBellOpen] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const hoverTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    return () => {
      if (hoverTimer.current) clearTimeout(hoverTimer.current);
    };
  }, []);

  if (!user || BARE.some((p) => path.startsWith(p))) return <>{children}</>;

  const expanded = pinned || hovered || focused || bellOpen || dialogOpen || expandSidebar;

  const onEnter = () => {
    if (hoverTimer.current) clearTimeout(hoverTimer.current);
    hoverTimer.current = setTimeout(() => setHovered(true), HOVER_OPEN_MS);
  };

  const onLeave = () => {
    if (hoverTimer.current) clearTimeout(hoverTimer.current);
    hoverTimer.current = setTimeout(() => setHovered(false), HOVER_CLOSE_MS);
  };

  return (
    <div className="flex h-dvh">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-card focus:px-3 focus:py-2 focus:text-sm focus:shadow-float"
      >
        {t("nav.skipToContent")}
      </a>

      {/* Layout spacer: stays 56px when auto-collapsing so chat never shifts on hover */}
      <div
        aria-hidden
        className={cn(
          "hidden shrink-0 transition-[width] duration-200 ease-out md:block",
          pinned ? "w-64" : "w-14",
        )}
      />

      {/* Desktop auto-collapsing icon rail */}
      <aside
        onMouseEnter={onEnter}
        onMouseLeave={onLeave}
        onFocusCapture={() => setFocused(true)}
        onBlurCapture={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setFocused(false);
        }}
        className={cn(
          "fixed inset-y-0 left-0 z-30 hidden overflow-x-hidden border-r border-border bg-card transition-[width,box-shadow] duration-200 ease-out md:block",
          expanded ? "w-64" : "w-14",
          expanded && !pinned && "shadow-float",
        )}
      >
        <SidebarBody
          collapsed={!expanded}
          pinned={pinned}
          onTogglePin={() => setPinned((p) => !p)}
          onBellOpenChange={setBellOpen}
          onDialogOpenChange={setDialogOpen}
        />
      </aside>

      <DialogPrimitive.Root open={open} onOpenChange={setOpen}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-foreground/40 duration-200 ease-out data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:duration-150 md:hidden" />
          <DialogPrimitive.Content className="fixed inset-y-0 left-0 z-50 h-full w-72 max-w-[85vw] border-r border-border bg-card shadow-float duration-200 ease-out outline-none data-[state=open]:animate-in data-[state=open]:slide-in-from-left data-[state=closed]:animate-out data-[state=closed]:slide-out-to-left data-[state=closed]:duration-150 md:hidden">
            <DialogPrimitive.Title className="sr-only">{t("nav.menuTitle")}</DialogPrimitive.Title>
            <DialogPrimitive.Description className="sr-only">{t("nav.menuDesc")}</DialogPrimitive.Description>
            <DialogPrimitive.Close asChild>
              <Button variant="ghost" size="sm" aria-label={t("nav.closeMenu")} className="absolute right-2 top-2">
                <X aria-hidden />
              </Button>
            </DialogPrimitive.Close>
            <SidebarBody />
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>
      </DialogPrimitive.Root>

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border bg-card px-3 md:hidden">
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => setOpen(true)} aria-label={t("nav.openMenu")}>
              <Menu aria-hidden />
            </Button>
            <span className="text-sm font-semibold">{t("brand.title")}</span>
          </div>
          <ThemeLangControls variant="header" />
        </div>
        <Fragment key={phaseKey}>{children}</Fragment>
      </div>
    </div>
  );
}
