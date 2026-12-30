"use client";

import { useState } from "react";
import { platform } from "@/lib/platform-api";
import { Select } from "@/components/ui/input";
import { BarChart } from "./bar-chart";
import { Loadable, Panel } from "./bits";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

const SERIES = [
  { key: "new_workspaces", title: "New workspaces", hint: "Sign-ups that created a workspace" },
  { key: "active_workspaces", title: "Active workspaces", hint: "Created a role, received a candidate, or the assistant worked for them" },
  { key: "new_people", title: "New people", hint: "Accounts created, including invited teammates" },
  { key: "roles_created", title: "Roles created", hint: "Hiring goals started" },
  { key: "candidates_added", title: "Candidates added", hint: "Applications, uploads, imports and rediscoveries" },
  { key: "interviews_scheduled", title: "Interviews scheduled", hint: "Confirmed or completed interviews, by the week they were created" },
] as const;

export default function GrowthSection() {
  const [weeks, setWeeks] = useState(12);
  const g = useLoad(() => platform.growth(weeks), [weeks]);
  const rows = g.data?.weeks || [];
  const label = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const first = rows[0];
  const last = rows[rows.length - 1];

  return (
    <div className={styles.section}>
      <div className={styles.toolbar}>
        <label className={styles.field} style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          Period
          <Select className={styles.compactSelect} value={weeks} onChange={(e) => setWeeks(Number(e.target.value))} aria-label="Period">
            <option value={4}>Last 4 weeks</option>
            <option value={12}>Last 12 weeks</option>
            <option value={26}>Last 26 weeks</option>
            <option value={52}>Last 52 weeks</option>
          </Select>
        </label>
        {first && last && (
          <span className={styles.panelHint}>
            Workspaces {(first.total_workspaces - first.new_workspaces).toLocaleString("en-GB")} → {last.total_workspaces.toLocaleString("en-GB")} ·
            People {(first.total_people - first.new_people).toLocaleString("en-GB")} → {last.total_people.toLocaleString("en-GB")}
          </span>
        )}
      </div>
      <Loadable loading={g.loading} error={g.error} retry={g.reload}>
        {rows.length > 0 && (
          <>
            <div className={styles.grid2}>
              {SERIES.map((s) => (
                <Panel key={s.key} title={s.title} hint={s.hint}>
                  <BarChart
                    title={s.title}
                    data={rows.map((w) => ({ label: label(w.week_start), detail: `Week of ${label(w.week_start)}`, value: w[s.key] }))}
                  />
                </Panel>
              ))}
            </div>
            <Panel title="Week by week" hint="Weeks start on Monday (UTC)">
              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>Week of</th>
                      {SERIES.map((s) => <th key={s.key} className={styles.num}>{s.title}</th>)}
                      <th className={styles.num}>Total workspaces</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...rows].reverse().map((w) => (
                      <tr key={w.week_start}>
                        <td>{label(w.week_start)}</td>
                        {SERIES.map((s) => <td key={s.key} className={styles.num}>{w[s.key].toLocaleString("en-GB")}</td>)}
                        <td className={styles.num}>{w.total_workspaces.toLocaleString("en-GB")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          </>
        )}
      </Loadable>
    </div>
  );
}
