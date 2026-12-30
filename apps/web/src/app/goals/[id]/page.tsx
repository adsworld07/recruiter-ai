"use client";

import AppShell from "@/components/app-shell";
import * as api from "@/lib/api";
import { useLookAgain } from "@/lib/use-look-again";
import { toCanonical, CanonicalCandidate } from "@/lib/canonical-state";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AssistantPanel } from "@/components/search-room-assistant/assistant-panel";
import { AssistantChatProvider } from "@/components/search-room-assistant/hooks/use-assistant-chat";
import { useToast } from "@/components/ui/toast";

import { WorkspaceHeader, type RoleDialog } from "@/components/hiring-workspace/workspace-header";
import { AcknowledgementDialog } from "@/components/hiring-workspace/acknowledgement-dialog";
import { InterviewPlanDialog } from "@/components/hiring-workspace/interview-plan-dialog";
import { RoleSignalsBanner } from "@/components/hiring-workspace/role-signals-banner";
import { ShareShortlistDialog } from "@/components/hiring-workspace/share-shortlist-dialog";
import { CloseRoleDialog } from "@/components/hiring-workspace/close-role-dialog";
import { JobPageEditor, keepGap, keptGap, newOnlyInHere } from "@/components/hiring-workspace/job-page-editor";
import { ScorecardDrawer } from "@/components/hiring-workspace/scorecard-drawer";
import { StaleCriteriaBanner } from "@/components/hiring-workspace/stale-criteria-banner";
import { RoleFunctionPicker } from "@/components/role-function-picker";
import { Button } from "@/components/ui/button";
import { AssistantTab } from "@/components/hiring-workspace/assistant-tab";
import { CandidatesTab } from "@/components/hiring-workspace/candidates-tab";
import { useCandidateStatusPolling } from "@/hooks/use-candidate-status-polling";
import { landingTab } from "@/lib/role-tab";
import { newestOnly } from "@/lib/newest";
import "@/components/hiring-workspace/hiring-workspace.css";
import { AssistantSinceLine } from "@/components/assistant-since-line";
import { useReadingNow } from "@/lib/use-reading-now";
import { onMessagesChanged, onPeopleChanged } from "@/lib/messages-events";

export default function HiringGoalDetailPage() {
  const params = useParams();
  const searchParams = useSearchParams();
  const router = useRouter();
  const { showToast } = useToast();
  const goalId = params.id as string;

  const tabParam = searchParams.get("tab");
  const viewParam = searchParams.get("view");
  const candidateParam = searchParams.get("candidate");

  const [selectedCandidateId, setSelectedCandidateId] = useState<string | null>(
    candidateParam
  );

  useEffect(() => {
    setSelectedCandidateId(candidateParam);
  }, [candidateParam]);

  // The role opens on its candidates, where the work is (D41). The assistant's read
  // and the chat are one click away on the assistant tab, or ?tab=assistant.
  const activeTab = landingTab(tabParam, selectedCandidateId);

  const [goal, setGoal] = useState<api.HiringGoalOut | null>(null);
  const [candidates, setCandidates] = useState<CanonicalCandidate[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showCloseDialog, setShowCloseDialog] = useState(false);
  const [editingJob, setEditingJob] = useState(false);
  const [offPage, setGap] = useState<string[]>([]);
  const setOffPage = (names: string[]) => { keepGap(goalId, names); setGap(names); };
  const [dialog, setDialog] = useState<RoleDialog | null>(null);
  const [scorecardOpen, setScorecardOpen] = useState(false);
  // "Add candidates" in the header opens the window on the Candidates tab.
  const [addRequested, setAddRequested] = useState(false);
  // Bumped when something changes what candidates were judged against, so the
  // re-evaluation offer re-checks.
  const [staleKey, setStaleKey] = useState(0);
  // The working line on the since line: the same open reading jobs as Home's "Now:".
  // Asked again when the list changes (an upload), and every 15 s while reading.
  const readingKey = `${candidates.length}:${candidates.filter((c) => c.judgment === "Processing").length}`;
  const reading = useReadingNow(goalId, readingKey);

  // Fetch initial goal and applications
  // Several things on the page ask again at once; the newest answer is the one shown.
  const newest = useMemo(() => newestOnly<[api.HiringGoalOut, api.ApplicationListOut[] | null]>(), []);
  const loadData = useCallback(async () => {
    try {
      await newest(() => Promise.all([
        api.getHiringGoal(goalId),
        api.listApplications(goalId).catch(() => null),
      ]), ([g, apps]) => {
        setGoal(g);
        setGap(keptGap(g));
        // A list that failed to load leaves the people already shown where they are.
        if (apps) setCandidates(apps.map(toCanonical));
        setError(null);
      });
    } catch (e: any) {
      setError(e.message || "Failed to load hiring goal");
    } finally {
      setLoading(false);
    }
  }, [goalId, newest]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // A decision in Ask the assistant, or an email sent from a panel here, moves people on:
  // the counts and "Needs you" follow without a reload.
  useEffect(() => {
    const again = () => void loadData();
    const stops = [onPeopleChanged(again), onMessagesChanged(again)];
    return () => stops.forEach((stop) => stop());
  }, [loadData]);

  // Candidates and clients act while I am elsewhere: coming back shows where people stand now.
  useLookAgain(() => void loadData());

  // What they were read against has changed: nobody is said to meet the new list
  // until they are read again, so the people and "Needs you" are asked for again.
  useEffect(() => {
    if (staleKey) void loadData();
  }, [staleKey, loadData]);

  // Route protection: if goal isn't published or closed, redirect to wizard
  useEffect(() => {
    if (!goal || loading) return;
    if (goal.status !== "published" && goal.status !== "closed") {
      router.push(`/goals/new?id=${goal.id}`);
    }
  }, [goal, loading, router]);

  // Tab switching with URL preservation without full reload
  const handleTabChange = useCallback(
    (newTab: "assistant" | "candidates", view?: string) => {
      if (newTab === "assistant") {
        setSelectedCandidateId(null);
      }
      const sp = new URLSearchParams(window.location.search);
      sp.set("tab", newTab);
      // F-14: a count opens the people it counted.
      if (view) sp.set("view", view);
      else sp.delete("view");
      if (newTab === "assistant" && sp.has("candidate")) {
        sp.delete("candidate");
      }
      router.replace(`/goals/${goalId}?${sp.toString()}`, { scroll: false });
    },
    [goalId, router]
  );

  // Candidate selection / modal toggle
  const selectCandidate = useCallback(
    (appId: string | null) => {
      setSelectedCandidateId(appId);
      const sp = new URLSearchParams(window.location.search);
      if (appId) {
        sp.set("tab", "candidates");
        sp.set("candidate", appId);
      } else {
        sp.delete("candidate");
      }
      window.history.replaceState(
        null,
        "",
        `/goals/${goalId}?${sp.toString()}`
      );
    },
    [goalId]
  );

  // Synchronize candidate status and worker evaluation via progressive polling
  useCandidateStatusPolling({
    goalId,
    candidates,
    onUpdateCandidates: setCandidates,
    enabled: !loading && !!goal,
  });

  const handleCopyRole = async () => {
    try {
      const copy = await api.copyRole(goalId);
      showToast("Copied as a new draft. Review it, then publish.", "success");
      router.push(`/goals/new?id=${copy.id}`);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "Couldn't copy this role.", "error");
    }
  };

  /* ── Loading / Error States ─────────────────────────────── */
  if (loading) {
    return (
      <AppShell fullWidth>
        {/* The page's own shape, so nothing jumps when it arrives. */}
        <div role="status" aria-label="Loading this role">
          <div className="hw-header" aria-hidden="true">
            <div className="skeleton" style={{ width: "min(420px, 70%)", height: 36, marginBottom: 24 }} />
            <div className="skeleton" style={{ width: 160, height: 20, marginBottom: 16 }} />
          </div>
          <div className="hw-workspace-content" aria-hidden="true">
            <div className="skeleton" style={{ height: 36, marginBottom: 12 }} />
            {[0, 1, 2, 3, 4, 5].map((n) => <div key={n} className="skeleton" style={{ height: 40, marginBottom: 8, opacity: 1 - n * 0.14 }} />)}
          </div>
        </div>
      </AppShell>
    );
  }

  if (error && !goal) {
    return (
      <AppShell>
        <div style={{ padding: "100px 48px", textAlign: "center" }}>
          <div
            style={{
              color: "var(--text-2)",
              marginBottom: "16px",
              fontSize: "15px",
            }}
          >
            This role couldn't load.
          </div>
          <button
            className="hw-btn-primary"
            style={{ margin: "0 auto" }}
            onClick={() => window.location.reload()}
          >
            Try again
          </button>
        </div>
      </AppShell>
    );
  }

  if (!goal) return null;

  /* ── Derived Assistant Status ────────────────────────────────── */
  const numProcessing = candidates.filter(
    (c) => c.judgment === "Processing"
  ).length;
  const numLane2 = candidates.filter(
    (c) => c.lane === "2" || c.judgment === "Needs Investigation"
  ).length;
  const numAttention = candidates.filter((c) => c.needsAttention).length;

  const isOpenRole = goal.status === "active" || goal.status === "published";
  let assistantStatus = isOpenRole ? "Working" : goal.status;
  if (isOpenRole && numProcessing === 0 && numLane2 === 0) {
    assistantStatus = "Up to date";
  }
  if (numAttention > 0) {
    assistantStatus = "Waiting on you";
  }

  return (
    <AssistantChatProvider hiringGoalId={goalId}>
    <AppShell fullWidth>
      <div className="hw-container">
        {/* Full-width Workspace Header with Tabs */}
        <WorkspaceHeader
          goal={goal}
          assistantStatus={assistantStatus}
          candidateCount={candidates.length}
          shortlistedCount={candidates.filter((c) => c.decision?.action === "advance").length}
          activeTab={activeTab}
          onTabChange={handleTabChange}
          scorecardOpen={scorecardOpen}
          onToggleScorecard={() => setScorecardOpen((prev) => !prev)}
          onRequestCloseRole={() => setShowCloseDialog(true)}
          onRequestShareRole={() => router.push(`/goals/new?id=${goal.id}`)}
          onRequestEditJob={() => setEditingJob(true)}
          onRequestCopyRole={() => void handleCopyRole()}
          onRequestAddCandidates={() => {
            if (activeTab !== "candidates") handleTabChange("candidates");
            setAddRequested(true);
          }}
          onRequest={setDialog}
          onOwnerChanged={setGoal}
        />

        {/* Scorecard Drawer ("What we're looking for") */}
        <ScorecardDrawer
          goal={goal}
          isOpen={scorecardOpen}
          onGoalUpdated={(updated) => {
            setOffPage([...new Set([...keptGap(updated), ...newOnlyInHere(goal, updated)])]);
            setGoal(updated);
            setStaleKey((k) => k + 1);
          }}
        />

        {offPage.length > 0 && !editingJob && (
          <div role="status" className="stale-criteria-banner">
            <span>
              <strong>The job page doesn&apos;t mention {offPage.join(", ")}.</strong> People who apply should know what they&apos;re read against.
            </span>
            <span style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              <Button type="button" variant="ghost" size="small" onClick={() => setOffPage([])}>Leave it</Button>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditingJob(true)}>Add it to the job page</button>
            </span>
          </div>
        )}

        {goal.status === "published" && !goal.requirements.some((r) => r.importance === "must_have") && (
          <div
            role="alert"
            style={{
              margin: "16px 32px 0",
              border: "1px solid var(--caution-edge)",
              background: "var(--caution-wash)",
              borderRadius: "var(--round-l)",
              padding: "14px 16px",
              display: "flex",
              gap: "12px",
              alignItems: "center",
              flexWrap: "wrap",
            }}
          >
            <div style={{ flex: "1 1 280px" }}>
              <p style={{ margin: 0, fontWeight: 500, fontSize: "14px", color: "var(--text)" }}>
                This role has no must-haves
              </p>
              <p style={{ margin: "4px 0 0", fontSize: "13px", color: "var(--text-2)" }}>
                Without one, I can&apos;t tell who meets the bar, so I recommend no one and send every
                candidate to you. Mark the requirements that are essential.
              </p>
            </div>
            <Button type="button" variant="ghost" onClick={() => setScorecardOpen(true)}>
              Open what to look for
            </Button>
          </div>
        )}

        {goal.status === "published" && goal.role && !goal.role.function_decided && (
          <div style={{ margin: "16px 0 0" }}>
            <RoleFunctionPicker
              goal={goal}
              tone="attention"
              onSaved={(updated) => {
                setGoal(updated);
                setStaleKey((k) => k + 1);
                showToast("Saved. You can now re-evaluate the candidates already read.", "success");
              }}
            />
          </div>
        )}

        {goal.status === "published" && (
          <RoleSignalsBanner
            hiringGoalId={goal.id}
            onEditCriteria={() => setScorecardOpen(true)}
            onShare={() => router.push(`/goals/${goal.id}?tab=candidates&share=1`)}
            onChanged={async () => {
              setStaleKey((k) => k + 1);
              showToast("Changed. You can now re-evaluate the candidates already read.", "success");
            }}
          />
        )}

        {goal.status === "published" && (
          <div style={{ margin: "16px 0 0" }}>
            <StaleCriteriaBanner
              key={staleKey}
              hiringGoalId={goal.id}
              onStarted={async () => {
                const apps = await api.listApplications(goalId);
                setCandidates(apps.map(toCanonical));
              }}
            />
          </div>
        )}

        {/* Workspace Tab Contents */}
        <div className="hw-workspace-content">
          <AssistantSinceLine hiringGoalId={goal.id} working={reading > 0} />
          {activeTab === "assistant" ? (
            <AssistantTab
              goal={goal}
              candidates={candidates}
              onSelectCandidate={(id) => selectCandidate(id)}
              onNavigateToCandidates={(filterId) => {
                handleTabChange("candidates", filterId);
              }}
            />
          ) : (
            <CandidatesTab
              key={viewParam ?? "all"}
              initialFilter={viewParam ?? undefined}
              goal={goal}
              candidates={candidates}
              selectedCandidateId={selectedCandidateId}
              onSelectCandidate={selectCandidate}
              addRequested={addRequested}
              onAddHandled={() => setAddRequested(false)}
              onRefreshCandidates={async () => {
                const apps = await api.listApplications(goalId);
                setCandidates(apps.map(toCanonical));
              }}
            />
          )}
        </div>
      </div>

      {/* Floating Assistant launcher for quick access anywhere */}
      <AssistantPanel
        hiringGoalId={goalId}
        selectedCandidateId={selectedCandidateId}
        hideLauncher={activeTab === "assistant"}
        hasCandidates={candidates.length > 0}
      />

      <CloseRoleDialog
        hiringGoalId={goal.id}
        isOpen={showCloseDialog}
        onCancel={() => {
          setShowCloseDialog(false);
          void loadData(); // emails may have been drafted from the dialog
        }}
        onClosed={(closed) => {
          setGoal(closed);
          setShowCloseDialog(false);
          showToast("Role closed.", "info");
          void loadData();
        }}
        onOpenCandidate={(id) => {
          setShowCloseDialog(false);
          selectCandidate(id);
        }}
      />
      {dialog === "plan" && <InterviewPlanDialog hiringGoalId={goal.id} onClose={() => setDialog(null)} />}
      {dialog === "reply" && <AcknowledgementDialog hiringGoalId={goal.id} onClose={() => setDialog(null)} />}
      {dialog === "share" && (
        <ShareShortlistDialog
          hiringGoalId={goal.id}
          people={candidates.filter((c) => c.decision?.action === "advance").map((c) => ({ id: c.id, name: c.displayName }))}
          onClose={() => setDialog(null)}
          onOpenCandidate={(id) => { setDialog(null); selectCandidate(id); }}
        />
      )}
      {editingJob && goal.public_job && (
        <JobPageEditor
          goal={goal}
          add={offPage}
          onCancel={() => setEditingJob(false)}
          onSaved={(updated) => {
            setGoal(updated);
            setEditingJob(false);
            setOffPage([]);
            showToast("Job page updated.", "success");
          }}
        />
      )}
    </AppShell>
    </AssistantChatProvider>
  );
}
