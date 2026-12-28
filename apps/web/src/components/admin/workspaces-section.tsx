"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { platform, relativeDays, shortDate, type WorkspaceRow } from "@/lib/platform-api";
import { Loadable, Panel } from "./bits";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

export function AccountBadge({ row }: { row: Pick<WorkspaceRow, "account_status" | "suspended_at"> }) {
  if (row.suspended_at) return <Badge variant="danger">Paused</Badge>;
  const variant = { active: "success", internal: "default", archived: "warning" } as const;
  const text = { active: "Active", internal: "Internal", archived: "Archived" } as const;
  return <Badge variant={variant[row.account_status]}>{text[row.account_status]}</Badge>;
}

export default function WorkspacesSection({ isOwner }: { isOwner: boolean }) {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQuery(q.trim()), 250);
    return () => clearTimeout(t);
  }, [q]);
  const w = useLoad(() => platform.workspaces(query || undefined), [query]);
  const rows = w.data || [];

  return (
    <div className={styles.section}>
      <Panel
        title="Workspaces"
        hint="Every customer workspace, newest first. Open one to manage its account and people."
        actions={
          <Input
            className={styles.search}
            type="search"
            placeholder="Search by workspace or member email"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            aria-label="Search workspaces"
          />
        }
      >
        <Loadable loading={w.loading} error={w.error} retry={w.reload}>
          {rows.length === 0 && !w.loading ? (
            <p className={styles.muted}>{query ? "No workspace matches." : "No workspaces yet."}</p>
          ) : (
            <div className={styles.tableWrap}>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th>Workspace</th>
                    <th>Account</th>
                    <th className={styles.num}>People</th>
                    <th className={styles.num}>Roles (live)</th>
                    <th className={styles.num}>Candidates (30 d)</th>
                    <th className={styles.num}>AI calls (30 d)</th>
                    <th className={styles.num}>Open reports</th>
                    <th>Last active</th>
                    <th>Joined</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id}>
                      <td><Link className={styles.rowLink} href={`/admin/workspaces/${r.id}`}>{r.name}</Link></td>
                      <td><AccountBadge row={r} /></td>
                      <td className={styles.num}>{r.members}</td>
                      <td className={styles.num}>{r.roles} ({r.roles_live})</td>
                      <td className={styles.num}>{r.candidates.toLocaleString("en-GB")} ({r.candidates_30d.toLocaleString("en-GB")})</td>
                      <td className={styles.num}>{r.ai_calls_30d.toLocaleString("en-GB")}</td>
                      <td className={styles.num}>{r.open_issues || <span className={styles.muted}>0</span>}</td>
                      <td className={styles.muted}>{relativeDays(r.last_active_at)}</td>
                      <td className={styles.muted}>{shortDate(r.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Loadable>
      </Panel>
    </div>
  );
}
