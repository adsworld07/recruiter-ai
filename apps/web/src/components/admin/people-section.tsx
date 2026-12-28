"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { platform, shortDate, type PersonResult } from "@/lib/platform-api";
import { Loadable, Panel } from "./bits";
import { PersonActions } from "./person-actions";
import styles from "./admin.module.css";

export default function PeopleSection({ isOwner, selfId }: { isOwner: boolean; selfId: string }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<PersonResult[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) {
      setRows(null);
      return;
    }
    const t = setTimeout(async () => {
      try {
        setRows(await platform.people(term));
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Search failed");
      }
    }, 250);
    return () => clearTimeout(t);
  }, [q, tick]);

  return (
    <div className={styles.section}>
      <Panel
        title="Find a person"
        hint="Any account, by name or email: who they are, where they work, and (owners) the controls to help them."
        actions={<Input className={styles.search} type="search" placeholder="Name or email" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search people" autoFocus />}
      >
        <Loadable loading={false} error={error} retry={() => setTick((n) => n + 1)}>
          {rows === null ? (
            <p className={styles.muted}>Type at least two letters.</p>
          ) : rows.length === 0 ? (
            <p className={styles.muted}>No account matches.</p>
          ) : (
            <div className={styles.tableWrap}>
              <table className={styles.table}>
                <thead><tr><th>Person</th><th>Workspace</th><th>Role</th><th>Status</th><th>Joined</th>{isOwner && <th>Controls</th>}</tr></thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={`${p.user_id}:${p.organization_id}`}>
                      <td>{p.name || "—"}<div className={styles.muted}>{p.email}</div></td>
                      <td>{p.organization_id ? <Link className={styles.rowLink} href={`/admin/workspaces/${p.organization_id}`}>{p.organization_name}</Link> : "—"}</td>
                      <td>{roleName(p.role)}{p.platform_role && <span className={styles.muted}> · Recruiter AI {p.platform_role}</span>}</td>
                      <td>
                        {p.suspended_at ? <Badge variant="danger">Paused</Badge> : p.email_verified ? <span className={styles.muted}>Active</span> : <Badge variant="warning">Email not confirmed</Badge>}
                      </td>
                      <td className={styles.muted}>{shortDate(p.joined_at)}</td>
                      {isOwner && (
                        <td>
                          <PersonActions person={p} organizationId={p.organization_id || undefined} selfId={selfId} onChanged={() => setTick((n) => n + 1)} />
                        </td>
                      )}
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

function roleName(role: string | null | undefined): string {
  return role ? role.charAt(0).toUpperCase() + role.slice(1) : "—";
}
