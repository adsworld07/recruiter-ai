"use client";

import AppShell from "@/components/app-shell";
import { Plus, Search, ArrowRight, CheckCircle2, AlertCircle, ChevronRight, RefreshCw } from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { AttentionPill, RoleStatusBadge, roleMeta } from "@/components/role-status";
import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import * as api from "@/lib/api";
import { useLookAgain } from "@/lib/use-look-again";
import { DoneByTwin } from "@/components/hiring-workspace/done-by-twin";
import { Texture } from "@/components/texture";
import { TwinSinceLine } from "@/components/twin-since-line";
import { TwinGlyph } from "@/components/twin-glyph";
import { TwinDid } from "@/components/step-words";
import { briefing, deriveActionRequiredTasks, deriveRolesList, deriveWaitingOn, needsYouPeople, readingNow } from "@/lib/home-tasks";
import { needsYouWords } from "@/lib/needs-you-words";
import { firstName } from "@/lib/first-name";

type RoleFilter = "all" | "live" | "draft" | "closed";
const ROLE_FILTERS: [RoleFilter, string][] = [["all", "All"], ["live", "Live"], ["draft", "Drafts"], ["closed", "Closed"]];
const LIST_LIMIT = 6;

function greeting(name?: string | null) {
  const h = new Date().getHours();
  const part = h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
  const first = firstName(name);
  return first ? `${part}, ${first}` : part;
}

/** "since 12 Dec"; nothing for today. */
function sinceWhen(iso: string | null): string | null {
  const t = iso ? new Date(iso) : null;
  if (!t || Number.isNaN(t.getTime()) || Date.now() - t.getTime() < 86_400_000) return null;
  return `since ${t.toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
}

export default function HomePage() {
  const router = useRouter();
  const { user } = useAuth();
  const [goals, setGoals] = useState<api.HiringGoalOut[]>([]);
  const [steps, setSteps] = useState<api.NextStepsOut | null>(null);
  const [signals, setSignals] = useState<Record<string, api.RoleSignals>>({});
  const [showAllTasks, setShowAllTasks] = useState(false);
  const [showAllWaiting, setShowAllWaiting] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [roleFilter, setRoleFilter] = useState<RoleFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");

  async function loadDashboard() {
    setLoading(true);
    setError(null);
    try {
      // Both or neither: Home must never say "all caught up" on half the facts.
      const [allGoals, next] = await Promise.all([api.listHiringGoals(), api.getNextSteps()]);
      setGoals(allGoals);
      setSteps(next);
    } catch (err: any) {
      console.error("Failed to load dashboard data", err);
      setError(err?.message || "Failed to load workspace data. Please retry.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadDashboard();
    api.getRoleSignals().then(setSignals, () => undefined); // extra: Home stands without it
  }, []);

  // Coming back to Home shows what happened meanwhile, without the loading screen.
  useLookAgain(() => {
    Promise.all([api.listHiringGoals(), api.getNextSteps()]).then(([all, next]) => { setGoals(all); setSteps(next); }, () => undefined);
  });

  const allTasks = useMemo(() => deriveActionRequiredTasks(goals, steps), [goals, steps]);
  // D48: "Needs you" is people; finishing a role's setup is listed on its own, below.
  const actionTasks = useMemo(() => allTasks.filter((t) => t.kind !== undefined), [allTasks]);
  const setupTasks = useMemo(() => allTasks.filter((t) => t.kind === undefined), [allTasks]);
  const peopleCount = needsYouPeople(steps);
  const reading = readingNow(steps);
  const liveRoles = useMemo(() => goals.filter((g) => g.status === "published").map((g) => ({ id: g.id, title: g.public_job?.public_title || g.title || "Untitled role" })), [goals]);

  // When the reading shown under "Now:" is done, count again: what was just read joins "Since you were last here".
  const wasReading = useRef(0);
  const [sinceRefresh, setSinceRefresh] = useState(0);
  useEffect(() => {
    if (wasReading.current > 0 && reading === 0) setSinceRefresh((n) => n + 1);
    wasReading.current = reading;
  }, [reading]);

  // "Now:" is real work: while résumés are being read, look again every 15 seconds, and stop when they are done.
  useEffect(() => {
    if (reading <= 0) return;
    const t = window.setTimeout(() => { api.getNextSteps().then(setSteps, () => undefined); }, 15_000);
    return () => window.clearTimeout(t);
  }, [reading, steps]);
  const waiting = useMemo(() => deriveWaitingOn(steps), [steps]);
  const allRoles = useMemo(() => deriveRolesList(goals, steps), [goals, steps]);
  const shownTasks = showAllTasks ? actionTasks : actionTasks.slice(0, LIST_LIMIT);
  const shownWaiting = showAllWaiting ? waiting : waiting.slice(0, LIST_LIMIT);

  // Filtered roles
  const filteredRoles = useMemo(() => {
    return allRoles.filter((role) => {
      if (roleFilter === "live" && !role.isLive) return false;
      if (roleFilter === "draft" && (role.isLive || role.isClosed)) return false;
      if (roleFilter === "closed" && !role.isClosed) return false;
      if (searchQuery.trim()) {
        const query = searchQuery.toLowerCase();
        return (
          role.title.toLowerCase().includes(query) ||
          (role.location && role.location.toLowerCase().includes(query))
        );
      }
      return true;
    });
  }, [allRoles, roleFilter, searchQuery]);

  const hasRoles = allRoles.length > 0;
  const visibleRoles = filteredRoles.slice(0, LIST_LIMIT);

  return (
    <AppShell>
      <div className="page">
        <header className="page-header">
          <div>
            <h1>{greeting(user?.name)}</h1>
            <p className="page-subtitle">
              {loading ? "\u00a0" : error && !hasRoles ? "Your roles couldn't be loaded just now. Nothing has changed." : !hasRoles ? "Your workspace is ready. Describe your first role and your Twin starts work." : briefing(goals, steps)}
            </p>
          </div>
          <div className="page-header-actions new-role-action" hidden={!loading && !hasRoles && !error}>
            {/* Outlined: the ink buttons on this page are the things that need you. */}
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => router.push("/goals/new")}>
              <Plus size={16} aria-hidden="true" />
              New role
            </button>
          </div>
        </header>

        {error && (
          <div className="notice error" role="alert" style={{ marginBottom: 24 }}>
            <span style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <AlertCircle size={18} className="notice-icon" aria-hidden="true" />
              <span>{error}</span>
            </span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={loadDashboard}>
              <RefreshCw size={14} aria-hidden="true" /> Retry
            </button>
          </div>
        )}

        {loading ? (
          <div className="stack-lg" aria-busy="true" aria-label="Loading your workspace">
            <div className="skeleton" style={{ height: 76 }} />
            <div className="skeleton" style={{ height: 72 }} />
            <div className="skeleton" style={{ height: 180 }} />
          </div>
        ) : error && !hasRoles ? null : !hasRoles ? (
          <section className="onboard" aria-labelledby="onboard-title">
            <div className="onboard-art" aria-hidden="true"><Texture tone="slate" /></div>
            <div>
              <h2 id="onboard-title">Describe your first role</h2>
              <p className="onboard-lede">
                Tell your Twin who you are hiring in plain words. It drafts the job description and
                what to look for; you confirm both before anything goes live.
              </p>
              <button type="button" className="btn btn-primary" onClick={() => router.push("/goals/new")}>
                <Plus size={16} aria-hidden="true" /> Create your first role
              </button>
            </div>
            <ol className="onboard-steps" aria-label="How Recruiter AI works">
              <li>
                <div>
                  <strong>Describe the role</strong>
                  <span>A few sentences is enough. Your Twin asks if something is unclear.</span>
                </div>
              </li>
              <li>
                <div>
                  <strong>Your Twin reads every resume</strong>
                  <span>Each requirement is checked against quotes from the resume itself.</span>
                </div>
              </li>
              <li>
                <div>
                  <strong>You decide, with the evidence</strong>
                  <span>Nobody is contacted or turned away without your say.</span>
                </div>
              </li>
            </ol>
          </section>
        ) : (
          <div className="stack-lg">
            {/* D48: the Twin first. What it did since the last visit, counted from the record. */}
            <TwinSinceLine roles={liveRoles} refresh={sinceRefresh} working={reading > 0} />

            {/* "Now:" only while real work runs: résumés whose reading job is open. */}
            {reading > 0 && (
              <p className="twin-now" role="status">
                <TwinGlyph />
                <span className="twin-now-label">Now:</span>
                <span>
                  I&apos;m reading <span className="twin-count">{reading}</span> {reading === 1 ? "resume" : "resumes"}.
                </span>
              </p>
            )}

            <section aria-labelledby="needs-you-title">
              <div className="section-head">
                <div className="section-head-left">
                  <h2 id="needs-you-title" className="block-title">
                    <span className="needs-label">Needs you</span>
                    {peopleCount > 0 && (
                      <span className="needs-count">
                        {" · "}<span className="count">{peopleCount}</span> {peopleCount === 1 ? "person" : "people"}
                      </span>
                    )}
                  </h2>
                </div>
              </div>

              {actionTasks.length === 0 ? (
                <div className="notice">
                  <CheckCircle2 size={20} className="notice-icon" aria-hidden="true" />
                  <div>
                    <strong>All caught up</strong>
                    I keep reading new candidates and will bring anything that needs you here.
                  </div>
                </div>
              ) : (
                <>
                  <ul className="list-card needs-list">
                    {shownTasks.map((task) => {
                      const words = needsYouWords({ kind: task.kind ?? "", label: task.explanation }, { name: task.personName ?? task.title, count: task.count ?? 1 });
                      return (
                        <li key={task.id} className="needs-row" onClick={() => router.push(task.actionHref)}>
                          <div className="needs-main">
                            <span className="needs-who">
                              <span className="list-row-title">{task.title}</span>
                              {task.roleTitle && (
                                <span className="dot">
                                  <Link href={`/goals/${task.goalId}`} className="list-row-role" onClick={(e) => e.stopPropagation()}>
                                    {task.roleTitle}
                                  </Link>
                                </span>
                              )}
                            </span>
                            {words.did && (words.by === "others" ? <span className="needs-did">{words.did}</span> : <TwinDid className="needs-did">{words.did}</TwinDid>)}
                            <span className="needs-next">{words.next}</span>
                          </div>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm needs-action"
                            aria-label={`${task.actionLabel}: ${task.title}`}
                            onClick={(e) => { e.stopPropagation(); router.push(task.actionHref); }}
                          >
                            {task.actionLabel}
                            <ArrowRight size={14} aria-hidden="true" />
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                  <p className="needs-foot">Nothing reaches a candidate or client until you approve it.</p>
                </>
              )}
              {actionTasks.length > LIST_LIMIT && (
                <ShowAll open={showAllTasks} total={actionTasks.length} onToggle={() => setShowAllTasks((v) => !v)} />
              )}
            </section>

            {setupTasks.length > 0 && (
              <section aria-labelledby="setup-title">
                <div className="section-head">
                  <div className="section-head-left">
                    <h2 id="setup-title" className="block-title">Roles to finish</h2>
                    <span className="section-count">{setupTasks.length}</span>
                  </div>
                </div>
                <ul className="list-card needs-list">
                  {setupTasks.map((task) => (
                    <li key={task.id} className="needs-row" onClick={() => router.push(task.actionHref)}>
                      <div className="needs-main">
                        <span className="list-row-title">{task.title}</span>
                        <span className="needs-next">{task.explanation}</span>
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        aria-label={`${task.actionLabel}: ${task.title}`}
                        onClick={(e) => { e.stopPropagation(); router.push(task.actionHref); }}
                      >
                        {task.actionLabel}
                        <ArrowRight size={14} aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {waiting.length > 0 && (
              <section aria-labelledby="waiting-title">
                <div className="section-head">
                  <div className="section-head-left">
                    <h2 id="waiting-title" className="block-title">Waiting on others</h2>
                    <span className="section-count">{waiting.length}</span>
                  </div>
                </div>
                <div className="list-card">
                  {shownWaiting.map((w) => {
                    const since = sinceWhen(w.since);
                    return (
                      <Link key={w.id} href={w.href} className="list-row">
                        <div className="list-row-main">
                          <span className="list-row-title">{w.title}</span>
                          <span className="list-row-meta">
                            <span>{w.explanation}</span>
                            <span className="dot">{w.roleTitle}</span>
                            {since && <span className="dot">{since}</span>}
                          </span>
                        </div>
                        <div className="list-row-side">
                          <ChevronRight size={16} className="list-row-chevron" aria-hidden="true" />
                        </div>
                      </Link>
                    );
                  })}
                </div>
                {waiting.length > LIST_LIMIT && (
                  <ShowAll open={showAllWaiting} total={waiting.length} onToggle={() => setShowAllWaiting((v) => !v)} />
                )}
              </section>
            )}

            <div id="done-by-twin">
              <DoneByTwin />
            </div>

            <section aria-labelledby="roles-title">
              <div className="section-head">
                <div className="section-head-left">
                  <h2 id="roles-title" className="block-title">Your roles</h2>
                  <div className="segmented" role="group" aria-label="Filter roles">
                    {ROLE_FILTERS.map(([filter, label]) => (
                      <button
                        key={filter}
                        type="button"
                        aria-pressed={roleFilter === filter}
                        onClick={() => setRoleFilter(filter)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
                <label className="search-field">
                  <span className="sr-only">Search roles</span>
                  <Search size={15} aria-hidden="true" />
                  <input
                    type="search"
                    placeholder="Search roles…"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                  />
                </label>
              </div>

              {filteredRoles.length === 0 ? (
                <div className="empty-panel">
                  <h3>No roles match</h3>
                  <p>Try a different search, or another filter.</p>
                </div>
              ) : (
                <div className="list-card">
                  {visibleRoles.map((role) => (
                    <Link key={role.id} href={role.actionHref} className="list-row">
                      <div className="list-row-main">
                        <h3 className="list-row-title">{role.title}</h3>
                        <span className="list-row-meta">
                          {roleMeta(role).map((part, i) => (
                            <span key={part} className={i > 0 ? "dot" : undefined}>{part}</span>
                          ))}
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
                  ))}
                </div>
              )}

              {filteredRoles.length > LIST_LIMIT && (
                <div style={{ marginTop: 12, textAlign: "right" }}>
                  <Link href="/hiring" className="text-link">
                    View all {filteredRoles.length} roles <ArrowRight size={13} aria-hidden="true" />
                  </Link>
                </div>
              )}
            </section>
          </div>
        )}
      </div>
    </AppShell>
  );
}

function ShowAll({ open, total, onToggle }: { open: boolean; total: number; onToggle: () => void }) {
  return (
    <div style={{ marginTop: 12, textAlign: "right" }}>
      <button type="button" className="text-link" style={{ background: "none", border: "none", cursor: "pointer", padding: 0 }} aria-expanded={open} onClick={onToggle}>
        {open ? "Show fewer" : `Show all ${total}`}
      </button>
    </div>
  );
}
