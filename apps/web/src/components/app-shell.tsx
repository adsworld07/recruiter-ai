"use client";

import { useAuth } from "@/lib/auth-context";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Home, Briefcase, Users, Settings as SettingsIcon, PanelLeftClose, PanelLeftOpen, LogOut, Plus, ChevronsUpDown, Gauge, type LucideIcon } from "lucide-react";
import { ReactNode, useEffect, useRef, useState } from "react";
import { BrandMark, PRODUCT_NAME, Wordmark } from "./brand-mark";
import { RecentRoles, useRecentRoles } from "./recent-roles";
import { ReportProblem } from "./report-problem";
import { VerifyEmailBanner } from "./verify-email-banner";
import { SessionEndedDialog } from "./session-ended-dialog";

type NavItem = { label: string; href: string; icon: LucideIcon; match: (p: string) => boolean };

/** The places. Labels match the page titles they open, so the nav and the page never disagree. */
const NAV_ITEMS: NavItem[] = [
  { label: "Home", href: "/", icon: Home, match: (p) => p === "/" },
  {
    label: "Roles",
    href: "/hiring",
    icon: Briefcase,
    match: (p) => p.startsWith("/hiring") || (p.startsWith("/goals/") && p !== "/goals/new"),
  },
  {
    label: "People",
    href: "/candidates",
    icon: Users,
    match: (p) => p.startsWith("/candidates") || p.startsWith("/applications"),
  },
];

const SETTINGS_ITEM: NavItem = {
  label: "Settings",
  href: "/settings",
  icon: SettingsIcon,
  match: (p) => p.startsWith("/settings"),
};

/** D30: Recruiter AI staff only (the staff admin dashboard). */
const ADMIN_ITEM: NavItem = {
  label: "Admin",
  href: "/admin",
  icon: Gauge,
  match: (p) => p.startsWith("/admin"),
};

const COLLAPSE_KEY = "recruiter_ai.sidebar";

// Storage can be unavailable (private mode, blocked site data): the sidebar must still work.
function readCollapsePref(): "collapsed" | "expanded" | null {
  try {
    const v = typeof window !== "undefined" ? window.localStorage.getItem(COLLAPSE_KEY) : null;
    return v === "collapsed" || v === "expanded" ? v : null;
  } catch {
    return null;
  }
}

function writeCollapsePref(v: "collapsed" | "expanded") {
  try {
    window.localStorage.setItem(COLLAPSE_KEY, v);
  } catch {
    /* keep the in-memory choice */
  }
}

function initials(name?: string | null, email?: string | null) {
  const source = (name || email || "U").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return source.charAt(0).toUpperCase();
}

export default function AppShell({ children, fullWidth }: { children: ReactNode; fullWidth?: boolean }) {
  const { user, loading, logout } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  // The recruiter's explicit choice wins everywhere. Without one, the Search Room
  // starts collapsed (it needs the width) and every other page starts expanded.
  const [collapsePref, setCollapsePref] = useState<"collapsed" | "expanded" | null>(() => readCollapsePref());
  const isRoom = pathname.startsWith("/goals/") && pathname !== "/goals/new";
  const isCollapsed = collapsePref ? collapsePref === "collapsed" : isRoom;
  const toggleCollapsed = () => {
    const next = isCollapsed ? "expanded" : "collapsed";
    setCollapsePref(next);
    writeCollapsePref(next);
  };
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!loading && !user) {
      // Come back to this page after signing in.
      const here = window.location.pathname + window.location.search;
      router.push(here && here !== "/" ? `/login?next=${encodeURIComponent(here)}` : "/login");
    }
  }, [loading, user, router]);

  useEffect(() => {
    setMenuOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    // Tabbing out of the menu closes it, like clicking outside does.
    const onFocus = (e: FocusEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    document.addEventListener("focusin", onFocus);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("focusin", onFocus);
    };
  }, [menuOpen]);

  const handleLogout = async () => {
    await logout();
    router.push("/login");
  };

  if (loading || !user) {
    return null;
  }

  const renderItem = (item: NavItem) => (
    <SidebarItem key={item.href} item={item} active={item.match(pathname)} collapsed={isCollapsed} />
  );

  const mobileItems = user.platform_role ? [...NAV_ITEMS, ADMIN_ITEM, SETTINGS_ITEM] : [...NAV_ITEMS, SETTINGS_ITEM];

  return (
    <div className="dashboard-shell">
      <a href="#main-content" className="skip-link">
        Skip to content
      </a>
      <SessionEndedDialog email={user.email} />

      <aside className={`dashboard-sidebar ${isCollapsed ? "collapsed" : ""}`} aria-label="Primary">
        <div className="sidebar-brand">
          {isCollapsed ? (
            // Collapsed: the mark stays visible and is the way back to the full sidebar.
            <button
              type="button"
              className="sidebar-expand"
              onClick={toggleCollapsed}
              aria-label="Expand sidebar"
              data-tip="Expand sidebar"
            >
              <BrandMark />
              <PanelLeftOpen size={16} className="sidebar-expand-icon" aria-hidden="true" />
            </button>
          ) : (
            <>
              <Link href="/" className="brand-link" aria-label={`${PRODUCT_NAME} home`}>
                <BrandMark />
                <Wordmark />
              </Link>
              <button
                type="button"
                className="icon-button"
                onClick={toggleCollapsed}
                aria-label="Collapse sidebar"
                title="Collapse sidebar"
              >
                <PanelLeftClose size={16} aria-hidden="true" />
              </button>
            </>
          )}
        </div>

        <SidebarPlaces collapsed={isCollapsed} userKey={user.email} />

        <div className="sidebar-footer" ref={menuRef}>
          <nav className="sidebar-nav" aria-label="Workspace">
            {user.platform_role && renderItem(ADMIN_ITEM)}
            {renderItem(SETTINGS_ITEM)}
            <ReportProblem collapsed={isCollapsed} />
          </nav>
          <button
            type="button"
            className="sidebar-account"
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((v) => !v)}
            data-tip={isCollapsed && !menuOpen ? user.name || user.email : undefined}
            // Its name is its text, never an aria-label that differs from what shows (WCAG 2.5.3):
            // open, the name and email; collapsed, a hidden line under the initials.
          >
            <span className="avatar" aria-hidden="true">
              {initials(user.name, user.email)}
            </span>
            {isCollapsed && <span className="sr-only">Account: {user.name || user.email}</span>}
            {!isCollapsed && (
              <>
                <span className="sidebar-account-text">
                  <span className="sidebar-account-name">{user.name || "Your account"}</span>
                  <span className="sidebar-account-email"><EmailText email={user.email} /></span>
                </span>
                <ChevronsUpDown size={14} aria-hidden="true" className="sidebar-account-chevron" />
              </>
            )}
          </button>
          {menuOpen && (
            <div className="account-menu" role="menu" aria-label="Account">
              <div className="account-menu-header">
                <div className="sidebar-account-name">{user.name || "Your account"}</div>
                <div className="sidebar-account-email"><EmailText email={user.email} /></div>
              </div>
              <Link href="/settings" role="menuitem" className="sidebar-nav-item">
                <SettingsIcon aria-hidden="true" />
                Account settings
              </Link>
              <button type="button" role="menuitem" className="sidebar-nav-item menu-danger" onClick={handleLogout}>
                <LogOut aria-hidden="true" />
                Log out
              </button>
            </div>
          )}
        </div>
      </aside>

      <header className="mobile-topbar">
        <Link href="/" className="brand-link" aria-label={`${PRODUCT_NAME} home`}>
          <BrandMark />
          <Wordmark />
        </Link>
        <div className="mobile-topbar-actions">
          <ReportProblem className="icon-button" collapsed />
          <Link href="/goals/new" className="btn btn-primary btn-sm" aria-label="New role">
            <Plus size={15} aria-hidden="true" />
            New role
          </Link>
        </div>
      </header>

      <main
        id="main-content"
        tabIndex={-1}
        className={`dashboard-main ${fullWidth ? "full-bleed" : ""}`}
      >
        {user.email_verified === false && <VerifyEmailBanner email={user.email} />}
        {children}
      </main>

      <nav className="mobile-tabbar" aria-label="Main">
        {mobileItems.map((item) => {
          const active = item.match(pathname);
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`mobile-tab ${active ? "active" : ""}`}
              aria-current={active ? "page" : undefined}
            >
              <Icon aria-hidden="true" />
              {item.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}

function SidebarItem({ item, active, collapsed }: { item: NavItem; active: boolean; collapsed: boolean }) {
  const Icon = item.icon;
  return (
    <Link
      href={item.href}
      className={`sidebar-nav-item ${active ? "active" : ""}`}
      aria-current={active ? "page" : undefined}
      aria-label={collapsed ? item.label : undefined}
      data-tip={collapsed ? item.label : undefined}
    >
      <Icon aria-hidden="true" />
      {!collapsed && <span>{item.label}</span>}
    </Link>
  );
}

/** New role, the places, then the roles last worked on. This part scrolls on a short screen; the rest stays put. */
function SidebarPlaces({ collapsed, userKey }: { collapsed: boolean; userKey: string }) {
  const pathname = usePathname();
  const roles = useRecentRoles(userKey);
  // One row is lit: the open role itself when it is listed, otherwise its place.
  const roleListed = !collapsed && roles.some((r) => pathname === `/goals/${r.id}`);
  return (
    <div className="sidebar-places">
      <nav className="sidebar-nav" aria-label="Main">
        <Link href="/goals/new" className="sidebar-nav-item sidebar-new" aria-label="New role"
          aria-current={pathname === "/goals/new" ? "page" : undefined} data-tip={collapsed ? "New role" : undefined}>
          <Plus aria-hidden="true" />
          {!collapsed && <span>New role</span>}
        </Link>
        {NAV_ITEMS.map((item) => (
          <SidebarItem key={item.href} item={item} active={item.match(pathname) && !roleListed} collapsed={collapsed} />
        ))}
      </nav>
      {!collapsed && <RecentRoles roles={roles} />}
    </div>
  );
}

/** The whole address, never cut off: it may wrap, first after the "@". */
function EmailText({ email }: { email: string }) {
  const at = email.indexOf("@");
  if (at < 0) return <>{email}</>;
  return <>{email.slice(0, at)}@<wbr />{email.slice(at + 1)}</>;
}
