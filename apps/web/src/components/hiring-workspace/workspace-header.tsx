"use client";

import { copyText } from "@/lib/clipboard";
import * as api from "@/lib/api";
import { ArrowLeft, Plus } from "lucide-react";
import { roleOutcome } from "@/lib/role-outcome";
import { useState } from "react";
import Link from "next/link";
import { useToast } from "@/components/ui/toast";
import { ActionMenu, type ActionItem } from "@/components/ui/action-menu";
import { ClientDialog, clientLabel } from "./role-client";
import { RoleOwner } from "./role-owner";

interface WorkspaceHeaderProps {
  goal: api.HiringGoalOut;
  assistantStatus: string;
  candidateCount: number;
  /** People the recruiter shortlisted: with any, "Share shortlist" is the one primary button. */
  shortlistedCount?: number;
  activeTab: "assistant" | "candidates";
  onTabChange: (tab: "assistant" | "candidates") => void;
  scorecardOpen: boolean;
  onToggleScorecard: () => void;
  onRequestCloseRole: () => void;
  onRequestShareRole: () => void;
  onRequestEditJob?: () => void;
  onRequestCopyRole?: () => void;
  /** Opens the Add candidates window (on the Candidates tab). */
  onRequestAddCandidates?: () => void;
  /** Opens one of the role's own dialogs. */
  onRequest?: (what: RoleDialog) => void;
  onOwnerChanged?: (goal: api.HiringGoalOut) => void;
}

export type RoleDialog = "plan" | "share" | "reply";

/**
 * One plain phrase: is the role open, and is the assistant working? Who needs the
 * recruiter is said once, in "Needs you" below, not again here.
 */
function statusLabel(goalStatus: string, assistant: string): string {
  if (goalStatus === "paused") return "Paused";
  if (assistant === "waiting on you") return "Live";
  if (assistant === "working") return "Live · Assistant reading";
  if (assistant === "up to date") return "Live · up to date";
  return goalStatus.replace(/_/g, " ");
}

/**
 * The role's header: its name and state, ONE primary action, Add candidates, and
 * everything else one press away under More. Closing the role is the last item
 * there, below a divider, so it never sits beside an everyday action.
 */
export function WorkspaceHeader({
  goal,
  assistantStatus,
  candidateCount,
  shortlistedCount = 0,
  activeTab,
  onTabChange,
  scorecardOpen,
  onToggleScorecard,
  onRequestCloseRole,
  onRequestShareRole,
  onRequestEditJob,
  onRequestCopyRole,
  onRequestAddCandidates,
  onRequest,
  onOwnerChanged,
}: WorkspaceHeaderProps) {
  const { showToast } = useToast();
  const [clientOpen, setClientOpen] = useState(false);

  const handleCopyLink = async () => {
    if (!goal.public_job?.slug) return;
    const url = `${window.location.origin}/jobs/${goal.public_job.slug}`;
    if (!(await copyText(url))) {
      showToast(`Could not copy. The link is ${url}`, "error");
      return;
    }
    showToast("Job link copied", "success");
  };

  const statusLower = assistantStatus.toLowerCase();
  const isEnded = goal.status === "closed" || goal.status === "paused";
  const dotClass = isEnded
    ? "hw-status-dot--idle"
    : statusLower === "working"
      ? "hw-status-dot--working"
      : goal.status === "published"
        ? "hw-status-dot--live"
        : "hw-status-dot--idle";

  const live = goal.status === "published";
  const posted = goal.public_job?.status === "published";
  const sharing = live && !!onRequest && shortlistedCount > 0;
  const startSharing = goal.status === "active" && !posted;
  // One primary action: sharing the shortlist once there is one; until then, adding people.
  // On a closed role neither: the search is over.
  const addIsPrimary = !sharing && !startSharing && goal.status !== "closed";

  const items: ActionItem[] = [
    ...(onRequestAddCandidates && !addIsPrimary ? [{ label: "Add candidates", onSelect: onRequestAddCandidates, phoneOnly: true }] : []),
    { label: scorecardOpen ? "Hide what to look for" : "What to look for", onSelect: onToggleScorecard },
    ...(live && onRequest && !sharing ? [{ label: "Share shortlist", onSelect: () => onRequest("share") }] : []),
    ...(goal.status !== "closed" && posted ? [{ label: "Copy job link", onSelect: () => void handleCopyLink() }] : []),
    ...(live && onRequest
      ? ([["Interview plan", "plan"], ["Reply to applicants", "reply"]] as const).map(([label, what]) => ({ label, onSelect: () => onRequest(what) }))
      : []),
    ...(live && onOwnerChanged ? [{ label: clientLabel(goal), onSelect: () => setClientOpen(true) }] : []),
    ...(live && goal.public_job && onRequestEditJob ? [{ label: "Edit job page", onSelect: onRequestEditJob }] : []),
    ...(goal.public_job && onRequestCopyRole ? [{ label: "Copy this role", onSelect: onRequestCopyRole }] : []),
    ...(goal.status !== "closed" && posted ? [{ label: "Close role", onSelect: onRequestCloseRole, danger: true }] : []),
  ];

  return (
    <header className="hw-header">
      <nav aria-label="Breadcrumb" className="crumbs">
        <Link href="/hiring"><ArrowLeft size={13} aria-hidden="true" /> Roles</Link>
      </nav>
      <div className="hw-header-top">
        <div className="hw-header-title-group">
          <h1 className="hw-header-title">
            {goal.public_job?.public_title || goal.title}
          </h1>
          <span className="hw-header-status">
            <span className={`hw-status-dot ${dotClass}`} aria-hidden="true" />
            <span title={goal.close_reason || undefined}>{roleOutcome(goal) ?? statusLabel(goal.status, statusLower)}</span>
          </span>
          {goal.client_name && (
            <span className="hw-header-client" title={goal.client_named ? undefined : "Candidates read “our client”"}>
              for {goal.client_name}
            </span>
          )}
          {goal.client_missing && live && onOwnerChanged && (
            <button type="button" className="hw-header-client text-link" style={{ background: "none", border: "none", padding: 0, cursor: "pointer" }} title="Until you do, emails say the job is at your own company" onClick={() => setClientOpen(true)}>Add client</button>
          )}
          {live && onOwnerChanged && <RoleOwner goal={goal} onChanged={onOwnerChanged} />}
        </div>

        <div className="hw-header-actions">
          {sharing && (
            <button type="button" className="hw-btn-primary" onClick={() => onRequest!("share")}>Share shortlist</button>
          )}
          {startSharing && (
            <button type="button" className="hw-btn-primary" onClick={onRequestShareRole}>Share this role</button>
          )}
          {onRequestAddCandidates && (
            <button
              type="button"
              className={addIsPrimary ? "hw-btn-primary" : "hw-btn-secondary hw-hide-phone"}
              onClick={onRequestAddCandidates}
            >
              <Plus size={14} aria-hidden="true" />
              <span>Add candidates</span>
            </button>
          )}
          <ActionMenu label="More" title="Role actions" items={items} triggerClassName="hw-btn-secondary" />
        </div>
      </div>

      {clientOpen && onOwnerChanged && (
        <ClientDialog goal={goal} onClose={() => setClientOpen(false)} onChanged={(g) => { setClientOpen(false); onOwnerChanged(g); }} />
      )}

      {/* Primary Workspace Tabs */}
      <nav className="hw-tabs-nav" role="tablist" aria-label="Role sections">
        <button
          type="button"
          role="tab"
          id="tab-candidates"
          aria-selected={activeTab === "candidates"}
          aria-controls="tabpanel-candidates"
          className={`hw-tab-btn ${activeTab === "candidates" ? "hw-tab-btn--active" : ""}`}
          onClick={() => onTabChange("candidates")}
        >
          <span>Candidates</span>
          <span className="sr-only">, </span>
          <span className="hw-tab-count-badge">
            {candidateCount}
          </span>
        </button>

        <button
          type="button"
          role="tab"
          id="tab-assistant"
          aria-selected={activeTab === "assistant"}
          aria-controls="tabpanel-assistant"
          className={`hw-tab-btn ${activeTab === "assistant" ? "hw-tab-btn--active" : ""}`}
          onClick={() => onTabChange("assistant")}
        >
          <span>Assistant</span>
        </button>
      </nav>
    </header>
  );
}
