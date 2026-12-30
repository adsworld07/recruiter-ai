"use client";

import { useAuth } from "@/lib/auth-context";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { LayoutList, Briefcase, Users, Settings as SettingsIcon, LogOut, Plus, ChevronDown, Gauge, type LucideIcon } from "lucide-react";
import { ReactNode, RefObject, useEffect, useRef, useState } from "react";
import { BrandMark, PRODUCT_NAME, Wordmark } from "./brand-mark";
import { RecentRoles, useRecentRoles } from "./recent-roles";
import { ReportProblem } from "./report-problem";
import { VerifyEmailBanner } from "./verify-email-banner";
import { SessionEndedDialog } from "./session-ended-dialog";

type NavItem = { label: string; href: string; icon: LucideIcon; match: (p: string) => boolean };

/** The places. Labels match the page titles they open, so the navigation and the page never disagree. */
const NAV_ITEMS: NavItem[] = [
  { label: "Overview", href: "/", icon: LayoutList, match: (p) => p === "/" },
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

const SETTINGS_ITEM: NavItem = { label: "Settings", href: "/settings", icon: SettingsIcon, match: (p) => p.startsWith("/settings") };

/** Recruiter AI staff only. */
const ADMIN_ITEM: NavItem = { label: "Admin", href: "/admin", icon: Gauge, match: (p) => p.startsWith("/admin") };

function initials(name?: string | null, email?: string | null) {
  const source = (name || email || "U").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return source.charAt(0).toUpperCase();
}

/** A menu closes on Escape, on a click outside it and when focus leaves it. */
function useMenu(ref: RefObject<HTMLElement | null>) {
  const [open, setOpen] = useState(false);
  const pathname = usePathname();
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const onAway = (e: Event) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onAway);
    document.addEventListener("focusin", onAway);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onAway);
      document.removeEventListener("focusin", onAway);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, ref]);
  return [open, setOpen] as const;
}

export default function AppShell({ children, fullWidth }: { children: ReactNode; fullWidth?: boolean }) {
  const { user, loading } = useAuth();
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !user) {
      // Come back to this page after signing in.
      const here = window.location.pathname + window.location.search;
      router.push(here && here !== "/" ? `/login?next=${encodeURIComponent(here)}` : "/login");
    }
  }, [loading, user, router]);

  if (loading || !user) return null;

  const places = user.platform_role ? [...NAV_ITEMS, ADMIN_ITEM] : NAV_ITEMS;

  return (
    <div className="shell">
      <a href="#main-content" className="skip-link">
        Skip to content
      </a>
      <SessionEndedDialog email={user.email} />

      <header className="topbar">
        <div className="topbar-inner">
          <Link href="/" className="brand-link" aria-label={`${PRODUCT_NAME} home`}>
            <BrandMark />
            <Wordmark />
          </Link>
          <nav className="topnav" aria-label="Main">
            {places.map((item) => (
              <div key={item.href} className="topnav-place">
                <Link href={item.href} className={`topnav-link ${item.match(pathname) ? "active" : ""}`} aria-current={item.match(pathname) ? "page" : undefined}>
                  {item.label}
                </Link>
                {item.href === "/hiring" && <RecentRolesMenu userKey={user.email} />}
              </div>
            ))}
          </nav>
          <div className="topbar-side">
            <Link href="/goals/new" className="btn btn-primary btn-sm" aria-current={pathname === "/goals/new" ? "page" : undefined}>
              <Plus size={15} aria-hidden="true" />
              New role
            </Link>
            <ReportProblem />
            <AccountMenu />
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className={`main ${fullWidth ? "full-bleed" : ""}`}>
        {user.email_verified === false && <VerifyEmailBanner email={user.email} />}
        {children}
      </main>

      {/* A phone: the same places along the foot of the screen. */}
      <nav className="tabbar" aria-label="Main, phone">
        {[...places, SETTINGS_ITEM].map((item) => {
          const active = item.match(pathname);
          const Icon = item.icon;
          return (
            <Link key={item.href} href={item.href} className={`tabbar-link ${active ? "active" : ""}`} aria-current={active ? "page" : undefined}>
              <Icon aria-hidden="true" />
              {item.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}

/** The roles last worked on, one press from any page. Nothing is shown when there are none. */
function RecentRolesMenu({ userKey }: { userKey: string }) {
  const roles = useRecentRoles(userKey);
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useMenu(ref);
  if (roles.length === 0) return null;
  return (
    <div ref={ref}>
      <button type="button" className="icon-button topnav-more" aria-label="Recent roles" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <ChevronDown size={15} aria-hidden="true" />
      </button>
      {open && (
        <div className="menu-pop">
          <RecentRoles roles={roles} onOpen={() => setOpen(false)} />
        </div>
      )}
    </div>
  );
}

function AccountMenu() {
  const { user, logout } = useAuth();
  const router = useRouter();
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useMenu(ref);
  if (!user) return null;
  const handleLogout = async () => {
    await logout();
    router.push("/login");
  };
  return (
    <div className="account" ref={ref}>
      <button type="button" className="account-button" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <span className="avatar" aria-hidden="true">{initials(user.name, user.email)}</span>
        <span className="sr-only">Account: {user.name || user.email}</span>
      </button>
      {open && (
        <div className="menu-pop" role="group" aria-label="Account">
          <div className="menu-head">
            <div className="account-name">{user.name || "Your account"}</div>
            <div className="account-email"><EmailText email={user.email} /></div>
          </div>
          <Link href="/settings" className="menu-item">
            <SettingsIcon size={16} aria-hidden="true" />
            Settings
          </Link>
          <button type="button" className="menu-item menu-danger" onClick={handleLogout}>
            <LogOut size={16} aria-hidden="true" />
            Log out
          </button>
        </div>
      )}
    </div>
  );
}

/** The whole address, never cut off: it may wrap, first after the "@". */
function EmailText({ email }: { email: string }) {
  const at = email.indexOf("@");
  if (at < 0) return <>{email}</>;
  return <>{email.slice(0, at)}@<wbr />{email.slice(at + 1)}</>;
}
