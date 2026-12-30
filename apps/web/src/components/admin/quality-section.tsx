"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  formatCount,
  formatDuration,
  formatShare,
  pilotQuality,
  type Period,
  type Quality,
  type QualityRow,
  type SideBySideRow,
} from "@/lib/quality-api";
import { Loadable, Panel, Tile } from "./bits";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

const PERIODS: { id: Period; label: string }[] = [
  { id: "7d", label: "7 days" },
  { id: "30d", label: "30 days" },
  { id: "90d", label: "90 days" },
  { id: "all", label: "All time" },
];
const LANES = ["1", "2", "3", "4", "5"];
const OPEN_LANES = ["2", "4", "5"];

function RowTable({ rows, label }: { rows: (QualityRow & { key: string; title: string })[]; label: string }) {
  if (rows.length === 0) return <p className={styles.muted}>No candidates in this period.</p>;
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th>{label}</th>
            <th className={styles.num}>Read</th>
            <th className={styles.num}>Acted on</th>
            <th title="People the assistant called strong match or not a match, where the recruiter went the same way">Agreement</th>
            <th title="The assistant's first call was strong match; the recruiter rejected">Strong match → rejected</th>
            <th title="The assistant's first call was anything but strong match; the recruiter advanced">Not strong match → advanced</th>
            <th title="The assistant's first call was not a match; the recruiter advanced. The real-world false rejection">Not a match → advanced</th>
            <th>Undo rate</th>
            <th>Failed reads</th>
            <th className={styles.num}>Median first read</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <td>{r.title}</td>
              <td className={styles.num}>{formatCount(r.candidates_read)}</td>
              <td className={styles.num}>{formatCount(r.recruiter_acted)}</td>
              <td>{formatShare(r.agreement)}</td>
              <td>{formatShare(r.twin_advanced_recruiter_rejected)}</td>
              <td>{formatShare(r.twin_not_advanced_recruiter_advanced)}</td>
              <td>{formatShare(r.not_a_match_recruiter_advanced)}</td>
              <td>{formatShare(r.recruiter_undo_rate)}</td>
              <td>{formatShare(r.failed_reads)}</td>
              <td className={styles.num}>{formatDuration(r.median_time_to_first_read)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SideBySide({ rows }: { rows: SideBySideRow[] }) {
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th>Role family</th>
            <th>Live roles counted</th>
            <th>Benchmark: latest live run, resume only</th>
            <th>Live roles: agreement with recruiters</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const b = r.benchmark;
            const oa = b?.outcome_agreement;
            return (
              <tr key={r.family}>
                <td>{r.family_name}<div className={styles.muted}>{r.roles.join(" ")}</div></td>
                <td>{r.functions.join(", ")}</td>
                <td>
                  {!b || !oa?.of ? <span className={styles.muted}>No live run uploaded</span> : (
                    <>
                      {oa.count} of {oa.of} ({Math.round((oa.rate ?? 0) * 100)}%)
                      {oa.wilson95 && ` · 95% CI ${Math.floor(oa.wilson95[0] * 100)}–${Math.ceil(oa.wilson95[1] * 100)}%`}
                      <div className={styles.muted}>{b.commit || b.run_id} · {b.labels} labels</div>
                    </>
                  )}
                </td>
                <td>{formatShare(r.pilot_agreement)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function LanesAndOutcomes({ q }: { q: Quality }) {
  const o = q.overall;
  const name = (l: string) => `${l} · ${q.lane_names[l]}`;
  return (
    <div className={styles.grid2}>
      <div>
        <h3 className={styles.subhead}>The assistant&apos;s first call (lane mix)</h3>
        <table className={styles.table}>
          <thead><tr><th>Lane</th><th className={styles.num}>People</th><th className={styles.num}>Hired later</th></tr></thead>
          <tbody>
            {LANES.map((l) => (
              <tr key={l}><td>{name(l)}</td><td className={styles.num}>{formatCount(o.lane_mix[l])}</td><td className={styles.num}>{formatCount(o.hires_by_first_lane[l])}</td></tr>
            ))}
            <tr><td className={styles.muted}>Never read</td><td /><td className={styles.num}>{formatCount(o.hires_by_first_lane.not_read)}</td></tr>
          </tbody>
        </table>
      </div>
      <div>
        <h3 className={styles.subhead}>&ldquo;Needs you&rdquo; resolutions: people the assistant left to the recruiter</h3>
        <table className={styles.table}>
          <thead><tr><th>Assistant&apos;s lane</th><th className={styles.num}>Advanced</th><th className={styles.num}>Held</th><th className={styles.num}>Rejected</th><th className={styles.num}>Not decided</th></tr></thead>
          <tbody>
            {OPEN_LANES.map((l) => {
              const r = o.needs_you_resolutions[l];
              return (
                <tr key={l}>
                  <td>{name(l)}</td>
                  <td className={styles.num}>{formatCount(r?.advanced)}</td>
                  <td className={styles.num}>{formatCount(r?.held)}</td>
                  <td className={styles.num}>{formatCount(r?.rejected)}</td>
                  <td className={styles.num}>{formatCount(r?.undecided)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <h3 className={styles.subhead}>Interviews</h3>
        <dl className={styles.dl}>
          <dt>Interview feedback submitted</dt><dd>{formatCount(o.interview_feedback_submitted)}</dd>
          <dt>Re-judgments after an interview</dt><dd>{formatCount(o.interview_rejudgments)}</dd>
          <dt>Of those, the lane changed</dt><dd>{formatShare(o.interview_rejudgments_changed_lane)}</dd>
        </dl>
      </div>
    </div>
  );
}

/** D78: how the assistant's calls match what recruiters did. Counts only. */
export default function QualitySection() {
  const [period, setPeriod] = useState<Period>("30d");
  const { data: q, loading, error, reload } = useLoad(() => pilotQuality(period), [period]);
  const o = q?.overall;
  return (
    <div className={styles.section}>
      <div className={styles.toolbar}>
        <div className={styles.periods} role="group" aria-label="Period">
          {PERIODS.map((p) => (
            <Button key={p.id} size="small" variant={p.id === period ? "primary" : "ghost"} aria-pressed={p.id === period} onClick={() => setPeriod(p.id)}>
              {p.label}
            </Button>
          ))}
        </div>
        <span className={styles.muted} style={{ fontSize: "var(--size-xs)" }}>Candidates added in the period; what happened to them since is counted whenever it happened.</span>
      </div>

      <div className={styles.notice} role="note">
        <strong>Agreement with recruiters, not accuracy.</strong> A recruiter&apos;s choice is a signal about the assistant, not ground truth
        about the candidate. Counts only, never a person: every count under 5 reads &ldquo;Fewer than 5&rdquo;, and so does a rate that
        would reveal one (D78).{" "}
        {q && <>Left out: {q.excluded.workspaces === 0 ? "no" : q.excluded.workspaces} {q.excluded.workspaces === 1 ? "workspace" : "workspaces"} marked Internal (Recruiter AI&apos;s own, practice and demo).</>}
      </div>

      <Loadable loading={loading} error={error} retry={reload}>
        {q && o && (
          <>
            <div className={styles.tiles}>
              <Tile label="Candidates read" value={formatCount(o.candidates_read)} note={`of ${formatCount(o.candidates_added)} added`} />
              <Tile label="Recruiter acted on" value={formatCount(o.recruiter_acted)} note="Latest call that was not undone" />
              <Tile label="Agreement with recruiters" value={o.agreement.shown ? `${Math.round(o.agreement.rate * 100)}%` : "—"} note={formatShare(o.agreement)} />
              <Tile label="Not a match, recruiter advanced" value={o.not_a_match_recruiter_advanced.shown ? `${Math.round(o.not_a_match_recruiter_advanced.rate * 100)}%` : "—"}
                note={<>Real-world false rejection · {formatShare(o.not_a_match_recruiter_advanced)}</>} />
              <Tile label="Assistant advanced, recruiter rejected" value={o.twin_advanced_recruiter_rejected.shown ? `${Math.round(o.twin_advanced_recruiter_rejected.rate * 100)}%` : "—"}
                note={formatShare(o.twin_advanced_recruiter_rejected)} />
              <Tile label="Median time to first read" value={formatDuration(o.median_time_to_first_read)} note={`Failed reads: ${formatShare(o.failed_reads)}`} />
            </div>

            <Panel title="Side by side with the benchmark" hint="The benchmark's latest live run (resume only, synthetic candidates, draft labels until reviewed) next to pilot agreement on roles of the same functions. They measure different things: the benchmark checks a label, the pilot checks a recruiter's later call. Read them together, never as one number.">
              <SideBySide rows={q.side_by_side} />
              {q.functions_not_benchmarked.length > 0 && (
                <p className={styles.panelHint} style={{ marginTop: 8 }}>Not in the benchmark: {q.functions_not_benchmarked.join(", ")}. Operations is counted under both Sales and business (OM) and Startup generalist (SG).</p>
              )}
            </Panel>

            <Panel title="By role function" hint={`The role's function in the ${q.taxonomy_version} taxonomy. Agreement counts only people the assistant made a call on (strong match or not a match) and a recruiter then decided.`}>
              <RowTable label="Function" rows={q.by_function.map((r) => ({ ...r, key: r.function, title: r.function }))} />
            </Panel>

            <Panel title="Lanes and what happened" hint="All workspaces together.">
              <LanesAndOutcomes q={q} />
            </Panel>

            <Panel title="By workspace" hint="Largest first. A small workspace shows mostly “Fewer than 5”: that is the rule, not missing data.">
              <RowTable label="Workspace" rows={q.by_workspace.map((r) => ({ ...r, key: r.organization_id, title: r.name }))} />
            </Panel>
          </>
        )}
      </Loadable>
    </div>
  );
}
