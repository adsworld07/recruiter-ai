"use client";

import AppShell from "@/components/app-shell";
import CandidateWorkspace from "@/components/candidate-workspace";
import * as api from "@/lib/api";
import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

/**
 * Direct candidate route — uses the shared CandidateWorkspace
 * in full-width mode. Kept for direct links, browser refresh,
 * and future integrations.
 */
export default function ApplicationPage() {
  const params = useParams();
  const applicationId = params.id as string;
  const [hiringGoalId, setHiringGoalId] = useState<string | null>(null);
  const [roleTitle, setRoleTitle] = useState<string | null>(null);

  useEffect(() => {
    api.getApplication(applicationId)
      .then((app) => {
        setHiringGoalId(app.hiring_goal_id);
        return api.getHiringGoal(app.hiring_goal_id).then((g) => setRoleTitle(g.public_job?.public_title || g.title));
      })
      .catch(() => {});
  }, [applicationId]);

  return (
    <AppShell>
      {/* The candidate's name is the panel's heading; this names the page for screen readers. */}
      <h1 className="sr-only">Candidate details</h1>
      <nav aria-label="Breadcrumb" className="crumbs record-crumbs">
        <Link href="/candidates">People</Link>
        {hiringGoalId && (
          <>
            <ChevronRight size={14} aria-hidden="true" />
            <Link href={`/goals/${hiringGoalId}?tab=candidates`}>{roleTitle || "Role"}</Link>
          </>
        )}
      </nav>
      <CandidateWorkspace applicationId={applicationId} />
    </AppShell>
  );
}
