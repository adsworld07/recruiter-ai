"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowLeft } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select, Textarea } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import {
  formatUsd,
  platform,
  relativeDays,
  shortDate,
  type AccountStatus,
  type WorkspaceDetail as Detail,
} from "@/lib/platform-api";
import { AuditTable } from "./access-section";
import { KeyCounts, Loadable, Panel, Tile } from "./bits";
import { IssueCard } from "./issues-section";
import { PersonActions } from "./person-actions";
import { ReasonDialog } from "./reason-dialog";
import { AccountBadge } from "./workspaces-section";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

function AccountForm({ d, onSaved }: { d: Detail; onSaved: () => void }) {
  const { showToast } = useToast();
  const [status, setStatus] = useState<AccountStatus>(d.account_status);
  const [note, setNote] = useState(d.account_note || "");
  const [busy, setBusy] = useState(false);
  return (
    <form
      className={styles.form}
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await platform.updateAccount(d.id, { account_status: status, account_note: note || null });
          showToast("Account saved", "success");
          onSaved();
        } catch (err) {
          showToast(err instanceof Error ? err.message : "Could not save", "error");
        } finally {
          setBusy(false);
        }
      }}
    >
      <label className={styles.field}>Status
        <Select value={status} onChange={(e) => setStatus(e.target.value as AccountStatus)}>
          <option value="active">Active</option><option value="internal">Internal</option><option value="archived">Archived</option>
        </Select>
      </label>
      <label className={`${styles.field} ${styles.fieldWide}`}>Note
        <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
      </label>
      <div><Button type="submit" disabled={busy}>Save account</Button></div>
      <p className={`${styles.panelHint} ${styles.fieldWide}`}>A label only: every workspace has every feature. Internal workspaces are left out of the quality figures.</p>
    </form>
  );
}

export default function WorkspaceDetail({ id, isOwner, selfId }: { id: string; isOwner: boolean; selfId: string }) {
  const { showToast } = useToast();
  const w = useLoad(() => platform.workspace(id), [id]);
  const [pausing, setPausing] = useState<"suspend" | "reactivate" | null>(null);
  const d = w.data;

  return (
    <div className={styles.container}>
      <Link href="/admin?tab=workspaces" className={styles.back}><ArrowLeft size={14} aria-hidden="true" /> Workspaces</Link>
      <Loadable loading={w.loading} error={w.error} retry={w.reload}>
        {d && (
          <div className={styles.section}>
            <header className={styles.header} style={{ marginBottom: 0 }}>
              <div>
                <h1 className={styles.title}>{d.name}</h1>
                <p className={styles.subtitle}>
                  <AccountBadge row={d} /> Joined {shortDate(d.created_at)} · last active {relativeDays(d.last_active_at)}
                </p>
              </div>
              {isOwner && (
                d.suspended_at ? (
                  <Button onClick={() => setPausing("reactivate")}>Reactivate workspace</Button>
                ) : (
                  <Button variant="danger" onClick={() => setPausing("suspend")}>Pause workspace</Button>
                )
              )}
            </header>
            {d.suspended_at && (
              <div className={styles.banner} role="status">
                Paused {relativeDays(d.suspended_at)}: {d.suspended_reason}. Nobody in it can sign in, and its job pages take no applications.
              </div>
            )}

            <div className={styles.tiles}>
              <Tile label="People" value={d.members} />
              <Tile label="Roles" value={d.roles} note={<KeyCounts counts={d.roles_by_status} />} />
              <Tile label="Candidates" value={d.candidates.toLocaleString("en-GB")} note={`${d.candidates_30d} in 30 days`} />
              <Tile label="AI calls (30 d)" value={d.ai_30d.calls.toLocaleString("en-GB")} note={isOwner && d.ai_30d.cost_usd !== undefined ? `≈ ${formatUsd(d.ai_30d.cost_usd)}` : undefined} />
              <Tile label="Candidate emails" value={Object.values(d.emails_to_candidates).reduce((a, b) => a + b, 0)} note={<KeyCounts counts={d.emails_to_candidates} />} />
              <Tile label="Open reports" value={d.open_issues} warn={d.open_issues > 0} />
            </div>

            {isOwner && (
              <Panel title="Account" hint="A label and a note, for staff only">
                <AccountForm key={`${d.account_status}:${d.account_note}`} d={d} onSaved={w.reload} />
              </Panel>
            )}

            <Panel title="People" hint="Customer accounts in this workspace. Candidate data is never shown here.">
              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead><tr><th>Person</th><th>Role</th><th>Status</th><th>Last sign-in</th>{isOwner && <th>Controls</th>}</tr></thead>
                  <tbody>
                    {d.people.map((p) => (
                      <tr key={p.user_id}>
                        <td>{p.name || "—"}<div className={styles.muted}>{p.email}</div></td>
                        <td>{roleName(p.role)}{p.platform_role && <span className={styles.muted}> · Recruiter AI {p.platform_role}</span>}</td>
                        <td>{p.suspended_at ? <Badge variant="danger">Paused</Badge> : p.email_verified ? <span className={styles.muted}>Active</span> : <Badge variant="warning">Email not confirmed</Badge>}</td>
                        <td className={styles.muted}>{relativeDays(p.last_sign_in_at)}</td>
                        {isOwner && <td><PersonActions person={p} organizationId={d.id} selfId={selfId} onChanged={w.reload} /></td>}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>

            <Panel title="Reports from this workspace">
              {d.issues.length === 0 ? <p className={styles.muted}>None.</p> : (
                <div className={styles.section} style={{ gap: 10 }}>
                  {d.issues.map((i) => <IssueCard key={`${i.id}:${i.status}`} issue={i} onChanged={w.reload} showWorkspace={false} />)}
                </div>
              )}
            </Panel>

            <Panel title="Changes by Recruiter AI staff">
              <AuditTable events={d.audit} />
            </Panel>

            <ReasonDialog
              open={!!pausing}
              title={pausing === "suspend" ? `Pause ${d.name}?` : `Reactivate ${d.name}?`}
              description={
                pausing === "suspend"
                  ? "Everyone in it is signed out now and cannot sign in, its job pages stop taking applications and its job feed goes away. Nothing is deleted."
                  : "Its people can sign in again and its job pages take applications again."
              }
              confirmLabel={pausing === "suspend" ? "Pause workspace" : "Reactivate"}
              danger={pausing === "suspend"}
              onCancel={() => setPausing(null)}
              onConfirm={async (reason) => {
                try {
                  if (pausing === "suspend") await platform.suspendWorkspace(d.id, reason);
                  else await platform.reactivateWorkspace(d.id, reason);
                  showToast("Done", "success");
                  setPausing(null);
                  w.reload();
                } catch (err) {
                  showToast(err instanceof Error ? err.message : "Could not do that", "error");
                }
              }}
            />
          </div>
        )}
      </Loadable>
    </div>
  );
}

function roleName(role: string | null | undefined): string {
  return role ? role.charAt(0).toUpperCase() + role.slice(1) : "—";
}
