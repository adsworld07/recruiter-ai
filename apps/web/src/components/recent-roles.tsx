"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { onRolesChanged } from "@/lib/messages-events";
import { deriveRolesList, type EnrichedRole } from "@/lib/home-tasks";

const SHOWN = 5;

// Each page mounts its own sidebar. Keep the last list, for the same person only, so it doesn't blink on every move.
let last: { userKey: string; roles: EnrichedRole[] } | null = null;

/** The open roles changed most recently: live ones and drafts, never closed ones. */
export function recentRoles(goals: api.HiringGoalOut[]): EnrichedRole[] {
  return deriveRolesList(goals, null)
    .filter((r) => !r.isClosed)
    .sort((a, b) => (b.updatedAt ?? "").localeCompare(a.updatedAt ?? ""))
    .slice(0, SHOWN);
}

export function useRecentRoles(userKey: string): EnrichedRole[] {
  const pathname = usePathname();
  const [roles, setRoles] = useState<EnrichedRole[]>(() => (last?.userKey === userKey ? last.roles : []));
  useEffect(() => {
    let stale = false;
    // After the page's own requests: a shortcut never goes ahead of the work.
    const load = async () => {
      try {
        const next = recentRoles(await api.listHiringGoals());
        if (stale) return;
        last = { userKey, roles: next };
        setRoles(next);
      } catch {
        /* a shortcut: the Roles page says what went wrong */
      }
    };
    const timer = setTimeout(load, 0);
    const off = onRolesChanged(() => void load());
    return () => { stale = true; clearTimeout(timer); off(); };
  }, [userKey, pathname]);
  return roles;
}

export function RecentRoles({ roles }: { roles: EnrichedRole[] }) {
  const pathname = usePathname();
  if (roles.length === 0) return null;
  return (
    <nav className="sidebar-nav sidebar-group" aria-labelledby="sidebar-recent">
      <h2 className="sidebar-group-title" id="sidebar-recent">Recent roles</h2>
      {roles.map((r) => {
        const active = pathname === `/goals/${r.id}`;
        return (
          <Link key={r.id} href={r.actionHref} title={r.title} aria-current={active ? "page" : undefined}
            className={`sidebar-nav-item sidebar-recent ${active ? "active" : ""}`}>
            <span className="sidebar-recent-title">{r.title}</span>
            {!r.isLive && <span className="sidebar-recent-state">Draft</span>}
          </Link>
        );
      })}
    </nav>
  );
}
