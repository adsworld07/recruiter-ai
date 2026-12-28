"use client";

/** Everyone in the workspace, once each, with every role they are in (B-12).
 * The search reads names, emails, roles and resumes, and shows the line it found. */

import AppShell from "@/components/app-shell";
import * as api from "@/lib/api";
import { candidateDisplayName } from "@/lib/canonical-state";
import Link from "next/link";
import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, RefreshCw, Search } from "lucide-react";

export default function PeoplePage() {
  const [people, setPeople] = useState<api.Person[]>([]);
  const [total, setTotal] = useState(0);
  const [query, setQuery] = useState("");
  const [partial, setPartial] = useState(false);
  const [similar, setSimilar] = useState(false);
  const [shownFor, setShownFor] = useState("");
  const [loading, setLoading] = useState(true);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // With no role yet, the one next step is creating one, not another empty page.
  const [hasRoles, setHasRoles] = useState<boolean | null>(null);
  useEffect(() => {
    let live = true;
    api.listHiringGoals().then((g) => live && setHasRoles(g.length > 0), () => live && setHasRoles(true));
    return () => { live = false; };
  }, []);
  const latest = useRef(0);

  const load = useCallback(async (q: string, after = 0) => {
    const mine = ++latest.current;
    setError(null);
    if (after) setMore(true);
    try {
      const out = await api.searchPeople(q, after);
      if (mine !== latest.current) return; // a later search has taken over
      setPeople((now) => (after ? [...now, ...out.people.filter((p) => !now.some((x) => x.candidate_id === p.candidate_id))] : out.people));
      setTotal(out.total);
      setPartial(!!out.partial);
      setSimilar(!!out.similar);
      setShownFor(q);
    } catch (err) {
      if (mine === latest.current) setError(err instanceof Error ? err.message : "Couldn't load people.");
    } finally {
      if (mine === latest.current) { setLoading(false); setMore(false); }
    }
  }, []);
  const first = useRef(true);
  useEffect(() => {
    const q = query.trim();
    if (first.current) { first.current = false; void load(q); return; }
    const t = setTimeout(() => void load(q), 250);
    return () => clearTimeout(t);
  }, [query, load]);

  return (
    <AppShell>
      <div className="page">
        <header className="page-header">
          <div>
            <h1>People</h1>
            <p className="page-subtitle">Everyone you have on file, with every role they are in.</p>
          </div>
        </header>

        {error && (
          <div className="notice error" role="alert" style={{ marginBottom: 24 }}>
            <span style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <AlertCircle size={18} className="notice-icon" aria-hidden="true" />
              {error}
            </span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void load(query.trim())}>
              <RefreshCw size={14} aria-hidden="true" /> Retry
            </button>
          </div>
        )}

        {!loading && !(total === 0 && !shownFor && !query && !error) && (
          <div className="section-head">
            <span className="list-row-meta" role="status">{error ? "" : `${total} ${total === 1 ? "person" : "people"}`}</span>
            <label className="search-field" style={{ flex: "0 1 360px" }}>
              <span className="sr-only">Search people</span>
              <Search size={15} aria-hidden="true" />
              <input type="search" placeholder="Name, role, or anything on a resume" value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
          </div>
        )}

        {loading ? (
          <div aria-busy="true" aria-label="Loading people" style={{ display: "grid", gap: 12 }}>
            <div className="skeleton" style={{ height: 32, width: 320 }} />
            <div className="skeleton" style={{ height: 260 }} />
          </div>
        ) : error ? null : people.length === 0 ? (
          shownFor ? (
            <div className="empty-panel">
              <h2>Nobody matches “{shownFor}”</h2>
              <p>Try one word, such as a skill or a company.</p>
            </div>
          ) : (
            <div className="empty-panel">
              <h2>No people yet</h2>
              <p>People appear here once someone applies to a role or you add their resume.</p>
              {hasRoles === false ? (
                <Link href="/goals/new" className="btn btn-primary">Create your first role</Link>
              ) : (
                <Link href="/hiring" className="btn btn-secondary">Go to roles</Link>
              )}
            </div>
          )
        ) : (
          <>
            {similar && <p className="list-row-meta" style={{ margin: "0 0 12px" }}>{`Nobody matches “${shownFor}”. Did you mean:`}</p>}
            {partial && <p className="list-row-meta" style={{ margin: "0 0 12px" }}>Nobody matches all of that. These resumes mention some of it, closest first.</p>}
            <div className="list-card">
              {people.map((p, i) => (
                <Fragment key={p.candidate_id}>
                  {p.near && !people[i - 1]?.near && <p className="list-row-meta" style={{ margin: 0, padding: "16px 0 8px" }}>All but one of those words:</p>}
                  <PersonRow person={p} />
                </Fragment>
              ))}
            </div>
            {people.length < total && (
              <div style={{ marginTop: 16, textAlign: "center" }}>
                <button type="button" className="btn btn-secondary" disabled={more} onClick={() => void load(shownFor, people.length)}>{more ? "Loading…" : "Show more"}</button>
              </div>
            )}
          </>
        )}
      </div>
    </AppShell>
  );
}

function PersonRow({ person }: { person: api.Person }) {
  const name = candidateDisplayName(person.name, person.resume_filename);
  return (
    <div className="list-row" style={{ cursor: "default" }}>
      <span className="avatar avatar-soft" aria-hidden="true">{initialsOf(person.name ?? "?")}</span>
      <div className="list-row-main">
        <span className="list-row-title">{name}</span>
        {person.also_listed && <span style={{ fontSize: 13, color: "var(--color-text-secondary)" }}>Here twice: another entry has the same email address.</span>}
        {person.quote && <blockquote style={{ margin: "2px 0 4px", paddingLeft: 8, borderLeft: "2px solid var(--color-border)", fontSize: 13, color: "var(--color-text-secondary)", overflowWrap: "anywhere" }}>{person.quote}</blockquote>}
        <span style={{ display: "flex", flexWrap: "wrap", gap: "4px 16px", fontSize: 13 }}>
          {person.roles.map((r) => (
            <Link key={r.application_id} href={`/goals/${r.hiring_goal_id}?tab=candidates&candidate=${r.application_id}`} className="text-link">
              {r.title} · {r.phase}{r.role_status === "closed" || r.role_status === "achieved" ? " (role closed)" : ""}
            </Link>
          ))}
        </span>
      </div>
    </div>
  );
}

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  return (parts[0] || "?").slice(0, 1).toUpperCase();
}
