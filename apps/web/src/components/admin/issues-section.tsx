"use client";

import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select, Textarea } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { platform, relativeDays, type Issue, type IssueStatus } from "@/lib/platform-api";
import { Loadable } from "./bits";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

const STATUS_LABEL: Record<IssueStatus, string> = { open: "Open", in_progress: "In progress", resolved: "Resolved" };
const STATUS_VARIANT = { open: "warning", in_progress: "info", resolved: "success" } as const;

export function IssueCard({ issue, onChanged, showWorkspace = true }: { issue: Issue; onChanged: () => void; showWorkspace?: boolean }) {
  const { showToast } = useToast();
  const [note, setNote] = useState(issue.internal_note || "");
  const [busy, setBusy] = useState(false);
  const save = async (status: IssueStatus) => {
    setBusy(true);
    try {
      await platform.updateIssue(issue.id, { status, internal_note: note });
      showToast(status === "resolved" ? "Marked resolved" : "Saved", "success");
      onChanged();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Could not save", "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <article className={styles.issue}>
      <div className={styles.issueMeta}>
        <Badge variant={STATUS_VARIANT[issue.status]}>{STATUS_LABEL[issue.status]}</Badge>
        {showWorkspace && (
          <Link className={styles.rowLink} href={`/admin/workspaces/${issue.organization.id}`}>{issue.organization.name}</Link>
        )}
        <span>{issue.reporter.name || issue.reporter.email}</span>
        <a href={`mailto:${issue.reporter.email}?subject=${encodeURIComponent("Your Recruiter AI report")}`}>{issue.reporter.email}</a>
        <span>{relativeDays(issue.created_at)}</span>
        {issue.page_path && <span>on {issue.page_path}</span>}
      </div>
      <p className={styles.issueBody}>{issue.message}</p>
      <label className={styles.field}>
        Internal note (never shown to the customer)
        <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={4000} />
      </label>
      <div className={styles.actions}>
        {issue.status !== "in_progress" && issue.status !== "resolved" && (
          <Button size="small" variant="ghost" disabled={busy} onClick={() => save("in_progress")}>Start working on it</Button>
        )}
        {issue.status !== "resolved" ? (
          <Button size="small" disabled={busy} onClick={() => save("resolved")}>Mark resolved</Button>
        ) : (
          <Button size="small" variant="ghost" disabled={busy} onClick={() => save("open")}>Reopen</Button>
        )}
        <Button size="small" variant="ghost" disabled={busy} onClick={() => save(issue.status)}>Save note</Button>
      </div>
    </article>
  );
}

export default function IssuesSection({ onCountChange }: { onCountChange?: () => void }) {
  const [filter, setFilter] = useState<IssueStatus | "unresolved" | "">("unresolved");
  const r = useLoad(() => platform.issues(filter || undefined), [filter]);
  const data = r.data;

  return (
    <div className={styles.section}>
      <div className={styles.toolbar}>
        <Select className={styles.compactSelect} value={filter} onChange={(e) => setFilter(e.target.value as IssueStatus | "unresolved" | "")} aria-label="Show reports">
          <option value="unresolved">Not resolved</option>
          <option value="open">Open</option>
          <option value="in_progress">In progress</option>
          <option value="resolved">Resolved</option>
          <option value="">All</option>
        </Select>
        {data && (
          <span className={styles.panelHint}>
            {data.counts.open} open · {data.counts.in_progress} in progress · {data.counts.resolved} resolved
          </span>
        )}
      </div>
      <Loadable loading={r.loading} error={r.error} retry={r.reload}>
        {data && data.issues.length === 0 && <p className={styles.muted}>Nothing here. Every report is answered.</p>}
        {data?.issues.map((issue) => (
          <IssueCard key={`${issue.id}:${issue.status}`} issue={issue} onChanged={() => { r.reload(); onCountChange?.(); }} />
        ))}
      </Loadable>
    </div>
  );
}
