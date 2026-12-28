"use client";

import AppShell from "@/components/app-shell";
import { AttentionPill, RoleStatusBadge, roleMeta } from "@/components/role-status";
import * as api from "@/lib/api";
import { deriveRolesList } from "@/lib/home-tasks";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { AlertCircle, ChevronRight, Plus, RefreshCw, Search } from "lucide-react";

type Filter = "all" | "live" | "draft" | "closed";

function relativeDate(iso?: string | null): string | null {
  if (!iso) return null;
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return null;
  const days = Math.floor((Date.now() - then) / 86_400_000);
  if (days <= 0) return "Updated today";
  if (days === 1) return "Updated yesterday";
  if (days < 30) return `Updated ${days} days ago`;
  return `Updated ${new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
}

export default function RolesPage() {
  const [goals, setGoals] = useState<api.HiringGoalOut[]>([]);
  const [steps, setSteps] = useState<api.NextStepsOut | null>(null);
  const [signals, setSignals] = useState<Record<string, api.RoleSignals>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const [gs, next] = await Promise.all([api.listHiringGoals(), api.getNextSteps()]);
      setGoals(gs);
      setSteps(next);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load your roles.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    api.getRoleSignals().then(setSignals, () => undefined); // extra: the list stands without it
  }, []);

  const roles = useMemo(() => deriveRolesList(goals, steps), [goals, steps]);
  const counts = useMemo(
    () => ({
      all: roles.length,
      live: roles.filter((r) => r.isLive).length,
      draft: roles.filter((r) => !r.isLive && !r.isClosed).length,
      closed: roles.filter((r) => r.isClosed).length,
    }),
    [roles]
  );
  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return roles
      .filter((r) => (filter === "live" ? r.isLive : filter === "draft" ? !r.isLive && !r.isClosed : filter === "closed" ? r.isClosed : true))
      .filter((r) => !q || r.title.toLowerCase().includes(q) || (r.location || "").toLowerCase().includes(q))
      // Roles that need you first, then the busiest.
      .sort((a, b) => b.attentionCount - a.attentionCount || Number(b.isLive) - Number(a.isLive) || Number(a.isClosed) - Number(b.isClosed) || b.candidateCount - a.candidateCount);
  }, [roles, filter, query]);

  return (
    <AppShell>
      <div className="page">
        <header className="page-header">
          <div>
            <h1>Roles</h1>
            <p className="page-subtitle">Every role you are hiring for. Roles that need you are listed first.</p>
          </div>
          <div className="page-header-actions new-role-action" hidden={!loading && !error && roles.length === 0}>
            <Link href="/goals/new" className="btn btn-primary">
              <Plus size={16} aria-hidden="true" />
              New role
            </Link>
          </div>
        </header>

        {error && (
          <div className="notice error" role="alert" style={{ marginBottom: 24 }}>
            <span style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <AlertCircle size={18} className="notice-icon" aria-hidden="true" />
              {error}
            </span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={load}>
              <RefreshCw size={14} aria-hidden="true" /> Retry
            </button>
          </div>
        )}

        {loading ? (
          <div aria-busy="true" aria-label="Loading roles" style={{ display: "grid", gap: 12 }}>
            <div className="skeleton" style={{ height: 32, width: 260 }} />
            <div className="skeleton" style={{ height: 220 }} />
          </div>
        ) : error ? null : roles.length === 0 ? (
          <div className="empty-panel">
            <h2>No roles yet</h2>
            <p>Describe who you are hiring and your Twin drafts the job description and what to look for.</p>
            <Link href="/goals/new" className="btn btn-primary">
              <Plus size={16} aria-hidden="true" /> Create your first role
            </Link>
          </div>
        ) : (
          <>
            <div className="section-head">
              <div className="segmented" role="group" aria-label="Filter roles">
                {(["all", "live", "draft", "closed"] as const).map((f) => (
                  <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}>
                    {f === "all" ? "All" : f === "live" ? "Live" : f === "draft" ? "Drafts" : "Closed"}
                    <span className="tabular" style={{ marginLeft: 6, opacity: 0.6 }}>{counts[f]}</span>
                  </button>
                ))}
              </div>
              <label className="search-field">
                <span className="sr-only">Search roles</span>
                <Search size={15} aria-hidden="true" />
                <input
                  type="search"
                  placeholder="Search by title or location"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
            </div>

            {visible.length === 0 ? (
              <div className="empty-panel">
                <h2>No roles match</h2>
                <p>Try a different search, or another filter.</p>
              </div>
            ) : (
              <div className="list-card">
                {visible.map((role) => {
                  const updated = relativeDate(role.updatedAt);
                  return (
                    <Link key={role.id} href={role.actionHref} className="list-row">
                      <div className="list-row-main">
                        <h2 className="list-row-title">{role.title}</h2>
                        <span className="list-row-meta">
                          {roleMeta(role).map((part, i) => (
                            <span key={part} className={i > 0 ? "dot" : undefined}>{part}</span>
                          ))}
                          {updated && <span className="dot">{updated}</span>}
                        </span>
                        {(signals[role.id]?.health ?? signals[role.id]?.suggestion) && (
                          <span className="list-row-meta">{(signals[role.id].health ?? signals[role.id].suggestion)!.text}</span>
                        )}
                      </div>
                      <div className="list-row-side">
                        <AttentionPill count={role.attentionCount} />
                        <RoleStatusBadge role={role} />
                        <ChevronRight size={16} className="list-row-chevron" aria-hidden="true" />
                      </div>
                    </Link>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>
    </AppShell>
  );
}
