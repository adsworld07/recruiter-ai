"use client";

import Link from "next/link";
import { platform, formatUsd } from "@/lib/platform-api";
import { BarChart } from "./bar-chart";
import { Loadable, Meter, Panel, Tile } from "./bits";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

export default function OverviewSection({ isOwner }: { isOwner: boolean }) {
  const o = useLoad(() => platform.overview());
  const g = useLoad(() => platform.growth(12));
  const d = o.data;
  const weeks = g.data?.weeks || [];
  const label = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" });

  return (
    <div className={styles.section}>
      <Loadable loading={o.loading} error={o.error} retry={o.reload}>
        {d && (
          <div className={styles.tiles}>
            <Tile label="Workspaces" value={d.workspaces.total} note={`${d.workspaces.new_30d} new in 30 days`} />
            <Tile label="Active this week" value={d.workspaces.active_7d} note={`${d.workspaces.active_30d} active in 30 days`} />
            <Tile label="People" value={d.people.total} note={`${d.people.new_30d} joined in 30 days`} />
            <Tile label="Candidates this week" value={d.hiring.candidates_7d} note={`${d.hiring.roles_live} ${d.hiring.roles_live === 1 ? "role" : "roles"} live`} />
            {isOwner && d.ai.cost_month_usd !== undefined && (
              <Tile
                label="AI cost this month"
                value={formatUsd(d.ai.cost_month_usd)}
                note={d.ai.unpriced_calls_month ? `Estimate; ${d.ai.unpriced_calls_month} calls unpriced` : "Estimate from tokens"}
              />
            )}
            <Link href="/admin?tab=issues" className={styles.tileLink}>
              <Tile label="Open reports" value={d.issues.open} warn={d.issues.open > 0} note="From “Report a problem”" />
            </Link>
            <Link href="/admin?tab=operations" className={styles.tileLink}>
              <Tile
                label="Resumes not read (24 h)"
                value={d.issues.processing_failures_24h}
                warn={d.issues.processing_failures_24h > 0}
                note="Processing failures"
              />
            </Link>
            <Tile
              label="AI calls today"
              value={d.ai.calls_today.toLocaleString("en-GB")}
              note={
                <>
                  of {d.ai.daily_ceiling.toLocaleString("en-GB")} daily ceiling
                  <Meter value={d.ai.calls_today} max={d.ai.daily_ceiling} label="AI calls today against the daily ceiling" />
                </>
              }
            />
            {d.workspaces.suspended > 0 && <Tile label="Paused workspaces" value={d.workspaces.suspended} warn />}
          </div>
        )}
      </Loadable>

      <Loadable loading={g.loading} error={g.error} retry={g.reload}>
        {weeks.length > 0 && (
          <div className={styles.grid2}>
            <Panel title="Active workspaces" hint="Workspaces that did hiring work each week">
              <BarChart title="Active workspaces" data={weeks.map((w) => ({ label: label(w.week_start), detail: `Week of ${label(w.week_start)}`, value: w.active_workspaces }))} />
            </Panel>
            <Panel title="Candidates added" hint="Every candidate received or added, per week">
              <BarChart title="Candidates added" data={weeks.map((w) => ({ label: label(w.week_start), detail: `Week of ${label(w.week_start)}`, value: w.candidates_added }))} />
            </Panel>
          </div>
        )}
      </Loadable>
    </div>
  );
}
