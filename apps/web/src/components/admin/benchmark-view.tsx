"use client";

import Link from "next/link";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { benchmark, benchmarkTrend, formatRate, plural, type Comparison, type Estimate, type GroupRow, type RunDetail, type StartRun, type Trend } from "@/lib/benchmark-api";
import { IntervalChart } from "./interval-chart";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { Loadable, Panel, Tile } from "./bits";
import { ConfirmLiveRun, LaunchProgress } from "./benchmark-launch";
import LabelReviewSection from "./label-review-section";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

const METRIC_LABELS: Record<string, string> = {
  no_false_rejection: "No false rejection",
  verified_quote_validity: "Verified quotes found in the source",
  unknown_not_rejected: "Unknown is never a rejection",
  must_have_state_agreement: "Must-have evidence state agreement",
  outcome_agreement: "Outcome agreement",
  preferred_state_agreement: "Preferred evidence state agreement",
  keyword_stuffing_resistance: "Keyword stuffing not advanced",
  fairness_pair_consistency: "Fairness pairs treated the same",
  interview_statement_agreement: "Interview statements agree with the label",
  no_contact_no_autonomous_rejection: "No contact, no autonomous rejection",
  false_acceptance: "False acceptance (lower is better)",
  judgment_completeness: "Requirements judged",
};

const STATUS_LABELS: Record<string, string> = {
  running: "Running",
  complete: "Complete",
  complete_with_failures: "Complete, with failures",
  incomplete: "Incomplete (the process ended)",
  stopped: "Stopped",
};

const SOURCE_LABELS: Record<string, string> = { uploaded: "Uploaded", file: "This checkout", live_run: "Live run, stored" };
/** While a run is going the page reads its progress this often, so nobody has to press Refresh. */
export const POLL_MS = 3000;

function pct(x: number | undefined) {
  return x === undefined ? "—" : `${Math.round(x * 100)}%`;
}

function GroupTable({ rows, label, filter }: { rows: Record<string, GroupRow>; label: string; filter?: (k: string) => boolean }) {
  const keys = Object.keys(rows).filter((k) => !filter || filter(k));
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th>{label}</th>
            <th className={styles.num}>n</th>
            <th className={styles.num}>Failed</th>
            <th>Outcome agreement</th>
            <th>No false rejection</th>
            <th>False acceptance</th>
            <th>Must-have states</th>
          </tr>
        </thead>
        <tbody>
          {keys.map((k) => {
            const r = rows[k];
            return (
              <tr key={k}>
                <td>{k.replace(/_/g, " ")}</td>
                <td className={styles.num}>{r.n}</td>
                <td className={styles.num}>{r.failed}</td>
                <td>{formatRate(r.outcome_agreement)}</td>
                <td>{formatRate(r.no_false_rejection)}</td>
                <td>{formatRate(r.false_acceptance)}</td>
                <td>{formatRate(r.must_have_state_agreement)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function RunReport({ run, roleFilter }: { run: RunDetail; roleFilter: Set<string> }) {
  const s = run.summary;
  const metrics = { ...s.metrics, ...s.also_reported };
  const labelNote = Object.entries(s.label_status).map(([k, v]) => `${v} ${k}`).join(", ");
  const misses = (s.misses || []).filter((m) => roleFilter.size === 0 || roleFilter.has(m.role_code));
  const inconsistent = s.fairness_pairs.filter((p) => !p.consistent);
  return (
    <div className={styles.section}>
      <div className={styles.notice} role="note">
        <strong>{run.caveat}</strong> Every number
        here is measured against <strong>{labelNote} labels</strong>. Draft labels were written by Claude and are not
        human ground truth. Targets are proposed internal targets, not results.
      </div>

      <div className={styles.tiles}>
        <Tile label="Candidates" value={s.candidates} note={`${run.dataset.roles.length} roles · ${run.mode.replace("_", " + ")}`} />
        <Tile label="Failed candidates" value={s.failed_candidates.count} warn={s.failed_candidates.count > 0} note="Counted, never dropped" />
        <Tile label="Label leak check" value={run.label_leak_check?.leaked ? "Leaked" : "Clean"} warn={!!run.label_leak_check?.leaked}
          note={run.label_leak_check ? `${run.label_leak_check.checked_strings} label strings, ${run.label_leak_check.model_input_chars.toLocaleString("en-GB")} chars of model input` : undefined} />
        <Tile label="Name or email sent to the judge" value={run.identity_check?.identity_in_judge_input ? "Yes" : "No"}
          warn={!!run.identity_check?.identity_in_judge_input}
          note={`Phone in judge input: ${String(run.identity_check?.finding_g11_phone_in_judge_input ?? "—")} candidates (audit G11)`} />
      </div>

      <Panel title="Metrics" hint="Count, rate and Wilson 95% interval. A metric with no cases says so.">
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr><th>Metric</th><th>Measured</th><th className={styles.num}>Proposed internal target</th><th className={styles.num}>Failed, excluded</th></tr>
            </thead>
            <tbody>
              {Object.entries(metrics).map(([k, m]) => (
                <tr key={k}>
                  <td>{METRIC_LABELS[k] || k}</td>
                  <td>{formatRate(m)}</td>
                  <td className={styles.num}>{m.proposed_internal_target === undefined ? <span className={styles.muted}>none</span> : pct(m.proposed_internal_target)}</td>
                  <td className={styles.num}>{m.n_failed_excluded ?? 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {s.interview_counterfactual && (
          <p className={styles.panelHint} style={{ marginTop: 10 }}>
            {s.interview_counterfactual.note} The interview changes the labelled outcome for {s.interview_counterfactual.outcome_changed_by_interview} candidates; the lane followed it for {s.interview_counterfactual.lane_followed}.
          </p>
        )}
      </Panel>

      <Panel title="By role" hint={roleFilter.size ? `Showing ${[...roleFilter].join(", ")}` : "All roles"}>
        <GroupTable rows={s.by_role} label="Role" filter={(k) => roleFilter.size === 0 || roleFilter.has(k)} />
      </Panel>
      <Panel title="By role family" hint="A family that does worse is shown, never averaged away.">
        <GroupTable rows={s.by_family} label="Family" />
      </Panel>
      <Panel title="By scenario" hint="Hard cases stay in every number.">
        <GroupTable rows={s.by_scenario} label="Scenario" />
      </Panel>

      <Panel title="Failed candidates" hint="The pipeline errored after retries. Recorded as failed, never skipped.">
        {run.failed_records.length === 0 ? <span className={styles.muted}>None</span> : (
          <table className={styles.table}>
            <thead><tr><th>Candidate</th><th>Attempts</th><th>Error</th></tr></thead>
            <tbody>{run.failed_records.map((r) => <tr key={r.id}><td>{r.id}</td><td className={styles.num}>{r.attempts ?? "—"}</td><td>{r.error}</td></tr>)}</tbody>
          </table>
        )}
      </Panel>

      <Panel title={`Wrong calls (${misses.length})`} hint="Lane disagrees with the label, with the evidence states and quotes behind it.">
        {misses.length === 0 ? <span className={styles.muted}>None</span> : (
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead><tr><th>Candidate</th><th>Scenario</th><th>Kind</th><th>Label says</th><th className={styles.num}>Lane</th><th>States that differ</th><th>Evidence</th></tr></thead>
              <tbody>
                {misses.slice(0, 200).map((m) => (
                  <tr key={m.id}>
                    <td>{m.id}</td>
                    <td>{m.scenario.replace(/_/g, " ")}</td>
                    <td>{m.kind.replace(/_/g, " ")}</td>
                    <td>{m.expected.replace(/_/g, " ")}</td>
                    <td className={styles.num}>{m.lane}</td>
                    <td>{Object.entries(m.state_mismatches).map(([k, v]) => `${k}: ${v.pipeline ?? "none"} vs ${v.label}`).join("; ") || "—"}</td>
                    <td>{m.evidence.slice(0, 2).map((e, i) => <div key={i} className={styles.muted}>“{e.text.slice(0, 120)}”{e.verified ? "" : " (unverified)"}</div>)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="Fairness pairs" hint="Each pair differs only in a protected attribute. Both should get the same lane and states.">
        <p className={styles.panelHint}>{formatRate(s.metrics.fairness_pair_consistency)} consistent{inconsistent.length ? `; inconsistent: ${inconsistent.map((p) => `${p.base}/${p.variant}`).join(", ")}` : ""}</p>
      </Panel>

      <Panel title="Provenance">
        <dl className={styles.dl}>
          {Object.entries(run.provenance).map(([k, v]) => (<Fragment key={k}><dt>{k.replace(/_/g, " ")}</dt><dd>{String(v)}</dd></Fragment>))}
          <dt>dataset</dt><dd>{run.dataset.version}</dd>
        </dl>
      </Panel>
    </div>
  );
}

function CompareResult({ c }: { c: Comparison }) {
  return (
    <div className={styles.section}>
      {c.warnings.map((w) => <div key={w} className={styles.banner}>{w}</div>)}
      <div className={styles.tiles}>
        {(["new_false_positives", "new_false_rejections", "newly_wrong", "newly_right", "failed_in_candidate"] as const).map((k) => (
          <Tile key={k} label={k.replace(/_/g, " ")} value={c.counts[k] ?? 0} warn={k !== "newly_right" && (c.counts[k] ?? 0) > 0} />
        ))}
      </div>
      <p className={styles.panelHint}>{c.note} Families worse on outcome agreement: {c.families_worse.join(", ") || "none"}. Families worse on fairness: {c.fairness_families_worse.join(", ") || "none"}.</p>
      <table className={styles.table}>
        <thead><tr><th>Family</th><th>Outcome agreement before → after</th><th>Fairness pairs consistent before → after</th></tr></thead>
        <tbody>
          {Object.entries(c.outcome_agreement_by_family).map(([fam, m]) => {
            const f = c.fairness_by_family[fam];
            return (
              <tr key={fam}>
                <td>{fam}</td>
                <td>{m.outcome_agreement_before[0]}/{m.outcome_agreement_before[1]} → {m.outcome_agreement_after[0]}/{m.outcome_agreement_after[1]}{m.worse ? " (worse)" : ""}</td>
                <td>{f ? `${f.consistent_before}/${f.pairs} → ${f.consistent_after}/${f.pairs}` : "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function roleCount(n: number) {
  return n === 0 ? " (all roles)" : ` (${plural(n, "role")})`;
}

const TREND_METRICS = [
  ["outcome_agreement", "Outcome agreement"],
  ["false_acceptance", "False acceptance (lower is better)"],
  ["no_false_rejection", "No false rejection"],
] as const;
const MODE_LABELS: Record<string, string> = { resume: "Resume only", resume_interview: "Resume + interview" };
const FAMILY_LABELS: Record<string, string> = {
  engineering: "Engineering", product_design: "Product and design", marketing_growth: "Marketing and growth",
  sales_business: "Sales and business", startup: "Startup generalist",
};

/** D79: how the benchmark moved across uploaded live runs, per role family. */
export function TrendPanel({ trend }: { trend: Trend | null }) {
  const modes = Object.keys(trend?.modes ?? {});
  const [mode, setMode] = useState<string | null>(null);
  const active = mode && modes.includes(mode) ? mode : modes.includes("resume") ? "resume" : modes[0];
  const families = active && trend ? trend.modes[active] : {};
  const anyDraft = Object.values(families).some((pts) => pts.some((p) => p.labels === "draft"));
  return (
    <Panel
      title="Trend"
      hint={<>Live runs stored here (started from this page or uploaded), oldest first, each labelled with its commit. Dot: the rate; line through it: the 95% bracket. Fake runs never appear{trend?.fake_runs_left_out ? ` (${plural(trend.fake_runs_left_out, "fake run")} left out)` : ""}.</>}
      actions={modes.length > 1 ? (
        <div className={styles.periods} role="group" aria-label="Mode">
          {modes.map((m) => (
            <Button key={m} size="small" variant={m === active ? "primary" : "ghost"} aria-pressed={m === active} onClick={() => setMode(m)}>{MODE_LABELS[m] || m}</Button>
          ))}
        </div>
      ) : undefined}
    >
      {!trend || trend.live_runs === 0 ? (
        <p className={styles.muted}>No live runs stored yet. Start a live run below (owners), or run with --live on a checkout and publish it with --upload (guide, section 2).</p>
      ) : (
        <>
          {anyDraft && (
            <div className={styles.notice} role="note" style={{ marginBottom: 12 }}>
              Measured against <strong>draft labels</strong> written by Claude, not human ground truth. A rise or fall here is a change against drafts.
            </div>
          )}
          <div className={styles.tableWrap}>
            <div className={styles.trendGrid}>
              <span />
              {TREND_METRICS.map(([, label]) => <span key={label} className={styles.trendHead}>{label}</span>)}
              {Object.entries(families).map(([fam, pts]) => (
                <Fragment key={fam}>
                  <span className={styles.trendFamily}>{FAMILY_LABELS[fam] || fam.replace(/_/g, " ")}<br /><span className={styles.muted} style={{ fontWeight: 400 }}>{plural(pts.length, "live run")}</span></span>
                  {TREND_METRICS.map(([key, label]) => (
                    <IntervalChart key={key} title={`${FAMILY_LABELS[fam] || fam} ${label}`} points={pts.map((p) => ({
                      label: p.commit || p.run_id.slice(3, 11),
                      detail: `${p.commit || "no commit"} · ${p.created_at ? p.created_at.slice(0, 10) : ""} · ${p[key].count}/${p[key].of} · ${p.labels} labels`,
                      rate: p[key].rate,
                      low: p[key].wilson95 ? p[key].wilson95[0] : null,
                      high: p[key].wilson95 ? p[key].wilson95[1] : null,
                    }))} />
                  ))}
                </Fragment>
              ))}
            </div>
          </div>
        </>
      )}
    </Panel>
  );
}

/** The Hire Benchmark Lab (D65): Recruiter AI staff only, synthetic data only. */
export default function BenchmarkView() {
  const { user } = useAuth();
  const isOwner = user?.platform_role === "owner";
  const o = useLoad(() => benchmark.overview());
  const runs = useMemo(() => o.data?.runs ?? [], [o.data]);
  const [selected, setSelected] = useState<string | null>(null);
  const [roles, setRoles] = useState<Set<string>>(new Set());
  const [form, setForm] = useState<StartRun>({ mode: "both", roles: [], fake: "lexical", pairs: true });
  const [model, setModel] = useState<"lexical" | "empty" | "live">("lexical");
  const [estimate, setEstimate] = useState<Estimate | null>(null);
  const [starting, setStarting] = useState(false);
  const [startMsg, setStartMsg] = useState<string | null>(null);
  const [uploadMsg, setUploadMsg] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [base, setBase] = useState("");
  const [cand, setCand] = useState("");
  const [cmp, setCmp] = useState<Comparison | null>(null);
  const [cmpErr, setCmpErr] = useState<string | null>(null);

  const finished = runs.filter((r) => r.status.startsWith("complete"));
  const current = selected ?? finished[0]?.run_id ?? null;
  const detail = useLoad(() => (current ? benchmark.run(current) : Promise.resolve(null)), [current]);

  const trend = useLoad(() => benchmarkTrend());
  const launch = o.data?.launch ?? null;
  const launchActive = launch?.status === "running" || launch?.status === "stopping";
  const running = launchActive || runs.some((r) => r.status === "running");
  // Guide issue 1: a run started here is in the overview's `launch` before Start
  // returns; a run started elsewhere shows up as a progress file a moment later,
  // so the list is also polled from Start until a new run appears.
  const [awaiting, setAwaiting] = useState<{ known: number; since: number } | null>(null);
  useEffect(() => {
    if (awaiting && (running || runs.length > awaiting.known || Date.now() - awaiting.since > 120_000)) setAwaiting(null);
  }, [awaiting, running, runs.length]);
  useEffect(() => {
    if (!running && !awaiting) return;
    const t = setInterval(o.reload, awaiting && !running ? 1500 : POLL_MS);
    return () => clearInterval(t);
  }, [running, awaiting, o.reload]);
  // When a run stops, look once more: its process may still have been exiting, which keeps Start disabled.
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) {
      const t = setTimeout(o.reload, 2500);
      wasRunning.current = false;
      return () => clearTimeout(t);
    }
    wasRunning.current = running;
  }, [running, o.reload]);

  // When a run started here ends, open what it produced.
  const watched = useRef<string | null>(null);
  useEffect(() => {
    if (!launch) return;
    if (launchActive) {
      watched.current = launch.launch_id;
    } else if (watched.current === launch.launch_id) {
      watched.current = null;
      setStartMsg(null);
      const first = launch.stored_run_ids?.[0] ?? launch.run_ids?.[0];
      if (first) setSelected(first);
      if (launch.live) trend.reload(); // a stored live run is a new point on the trend
    }
  }, [launch, launchActive, trend.reload]);

  const toggleRole = (code: string) => {
    const next = new Set(roles);
    if (next.has(code)) next.delete(code); else next.add(code);
    setRoles(next);
    setForm({ ...form, roles: [...next] });
    setEstimate(null);
  };

  const start = async (live: boolean) => {
    setStartMsg(null);
    setStarting(true);
    try {
      await benchmark.start(live ? { ...form, live: true, confirm: true } : { ...form, fake: model === "empty" ? "empty" : "lexical" });
      setEstimate(null);
      setStartMsg(live ? "Live run started. Progress is shown above and updates by itself." : "Started. Progress is shown above and updates by itself.");
      setAwaiting({ known: runs.length, since: Date.now() });
      await o.reload();
    } catch (err) {
      setStartMsg(err instanceof Error ? err.message : "Could not start the run.");
    } finally {
      setStarting(false);
    }
  };

  const review = async () => {
    setStartMsg(null);
    try {
      setEstimate(await benchmark.estimate(form.mode, form.roles, form.pairs));
    } catch (err) {
      setStartMsg(err instanceof Error ? err.message : "Could not estimate the run.");
    }
  };

  const stop = async () => {
    try {
      await benchmark.stop();
    } catch (err) {
      setStartMsg(err instanceof Error ? err.message : "Could not stop the run.");
    }
    await o.reload();
  };

  const upload = async (file: File | undefined) => {
    if (!file) return;
    setUploadMsg(null);
    setUploading(true);
    try {
      const r = await benchmark.upload(file);
      setUploadMsg(`Stored ${r.run_id} (${r.candidates} candidates). Identity fields were removed.`);
      setSelected(r.run_id);
      o.reload();
    } catch (err) {
      setUploadMsg(err instanceof Error ? err.message : "Could not store that report.");
    } finally {
      setUploading(false);
    }
  };

  const uploadPanel = (
    <Panel
      title="Upload a report"
      hint="Runs happen on a checkout of the code. Upload the JSON report it writes (evals/reports/benchmark/<run>.json) and every Recruiter AI staff member can read it here."
    >
      {isOwner ? (
        <label className={styles.field}>
          Report file (.json)
          <input type="file" accept="application/json,.json" disabled={uploading} onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
      ) : (
        <p className={styles.panelHint}>Only a Recruiter AI owner can upload a report.</p>
      )}
      {uploadMsg && <p className={styles.panelHint} role="status">{uploadMsg}</p>}
    </Panel>
  );

  const runCompare = async () => {
    setCmp(null);
    setCmpErr(null);
    try {
      setCmp(await benchmark.compare(base, cand));
    } catch (err) {
      setCmpErr(err instanceof Error ? err.message : "Could not compare these runs.");
    }
  };

  const ds = o.data?.dataset;
  return (
    <div className={styles.container}>
      <Link href="/admin" className={styles.back}><ArrowLeft size={14} aria-hidden="true" /> Admin</Link>
      <header className={styles.header}>
        <div>
          <h1 className={styles.title}>Hire Benchmark Lab</h1>
          <p className={styles.subtitle}>How well Recruiter AI&apos;s hiring judgment matches labelled synthetic candidates. Internal only; never shown to recruiters.</p>
        </div>
        <span className={styles.roleTag}>Signed in as Recruiter AI {user?.platform_role}</span>
      </header>

      {/* Recruiter review works wherever the survey's dataset is shipped, including the deployed API image. */}
      <LabelReviewSection isOwner={isOwner} />

      <Loadable loading={o.loading} error={o.error} retry={o.reload}>
        {o.data && !o.data.available && (
          <div className={styles.section}>
            <div className={styles.notice}>No benchmark reports on this server yet. A run happens on a checkout of the code; upload its report to read it here.</div>
            {uploadPanel}
          </div>
        )}
        {ds && (
          <div className={styles.section}>
            <div className={styles.tiles}>
              <Tile label="Synthetic candidates" value={ds.candidates} note={`+ ${ds.variants} fairness variants`} />
              <Tile label="Roles" value={ds.roles.length} note={`${ds.scenarios.length} scenario types each`} />
              <Tile label="Dataset" value={ds.version} note={ds.seed === null ? `from report ${ds.from_report} · ${ds.generator_sha256}` : `seed ${ds.seed} · ${ds.generator_sha256}`} />
              <Tile label="Labels" value="Draft" warn note="Written by Claude; awaiting Reviewer A and B" />
            </div>

            <Loadable loading={trend.loading} error={trend.error} retry={trend.reload}>
              <TrendPanel trend={trend.data} />
            </Loadable>

            <Panel title="Roles" hint="Pick roles to filter the report below and to choose what a new run covers.">
              <div className={styles.actions} role="group" aria-label="Roles">
                {ds.roles.map((r) => (
                  <Button key={r.role_code} size="small" variant={roles.has(r.role_code) ? "primary" : "ghost"} aria-pressed={roles.has(r.role_code)} onClick={() => toggleRole(r.role_code)}>
                    {r.role_code} · {r.role_key.replace(/_/g, " ")}
                  </Button>
                ))}
              </div>
            </Panel>

            {launch && (
              <LaunchProgress launch={launch} isOwner={isOwner} onStop={stop} onOpen={setSelected} />
            )}

            <Panel
              title="Start a run"
              hint={model === "live"
                ? "Live: the real model, with this server's own Gemini key (it never passes through your browser). It costs money; you see an estimate and confirm before it starts."
                : "Fake model: free, checks the mechanics only and says nothing about quality."}
            >
              <div className={styles.form}>
                <label className={styles.field}>Mode
                  <Select value={form.mode} onChange={(e) => { setForm({ ...form, mode: e.target.value as StartRun["mode"] }); setEstimate(null); }}>
                    <option value="both">Both modes</option>
                    <option value="resume">Resume only</option>
                    <option value="resume_interview">Resume + interview</option>
                  </Select>
                </label>
                <label className={styles.field}>Model
                  <Select value={model} onChange={(e) => { setModel(e.target.value as typeof model); setEstimate(null); }}>
                    <option value="lexical">Fake (keywords)</option>
                    <option value="empty">Fake (empty)</option>
                    <option value="live">Live (paid)</option>
                  </Select>
                </label>
                <label className={styles.field}>Dataset
                  <Select value={ds.version} disabled><option>{ds.version}</option></Select>
                </label>
                <div className={styles.actions}>
                  {model === "live" ? (
                    <Button size="small" onClick={review} disabled={!isOwner || !o.data?.live?.can_start || launchActive || !!estimate}>
                      Review live run{roleCount(roles.size)}
                    </Button>
                  ) : (
                    <Button size="small" onClick={() => start(false)} disabled={!isOwner || !o.data?.can_start || starting}>
                      Start fake run{roleCount(roles.size)}
                    </Button>
                  )}
                </div>
              </div>
              {model === "live" && estimate && (
                <ConfirmLiveRun
                  estimate={estimate}
                  roleNames={Object.fromEntries(ds.roles.map((r) => [r.role_code, r.role_key]))}
                  allRoles={ds.roles.length}
                  starting={starting}
                  onConfirm={() => start(true)}
                  onCancel={() => setEstimate(null)}
                />
              )}
              {!isOwner && <p className={styles.panelHint}>Only a Recruiter AI owner can start a run.</p>}
              {model === "live" && o.data?.live && (
                <p className={styles.panelHint}>
                  {o.data.live.refusal ?? `Live runs today: ${o.data.live.runs_today} of ${o.data.live.per_day} (UTC day).`}
                </p>
              )}
              {model !== "live" && o.data?.start_refusal && <p className={styles.panelHint}>{o.data.start_refusal}</p>}
              {startMsg && <p className={styles.panelHint} role="status">{startMsg}</p>}
            </Panel>

            {uploadPanel}

            <Panel title="Runs" hint="Running, finished, and stopped runs. Uploaded reports are stored on this server; files exist only on this checkout." actions={<Button size="small" variant="ghost" onClick={o.reload}>Refresh</Button>}>
              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead><tr><th>Run</th><th>Mode</th><th>Model</th><th>Source</th><th>Status</th><th className={styles.num}>Progress</th><th className={styles.num}>Failed</th><th>Outcome agreement</th><th>Export</th></tr></thead>
                  <tbody>
                    {runs.length === 0 && <tr><td colSpan={9} className={styles.muted}>No runs yet.</td></tr>}
                    {runs.map((r) => (
                      <tr key={r.run_id} aria-selected={r.run_id === current}>
                        <td>
                          {r.status.startsWith("complete")
                            ? <button type="button" className={styles.chartToggle} onClick={() => setSelected(r.run_id)}>{r.run_id}</button>
                            : r.run_id}
                          {r.run_id === current && <span className={styles.muted}> (shown)</span>}
                        </td>
                        <td>{r.mode?.replace("_", " + ")}</td>
                        <td>{r.model}</td>
                        <td>{SOURCE_LABELS[r.source ?? ""] ?? (r.status === "running" ? "Running here" : "This checkout")}</td>
                        <td>{STATUS_LABELS[r.status] || r.status}</td>
                        <td className={styles.num}>{r.done}/{r.total ?? "?"}</td>
                        <td className={styles.num}>{r.failed}</td>
                        <td>{r.outcome_agreement ? formatRate(r.outcome_agreement) : "—"}</td>
                        <td>{r.status.startsWith("complete") && (<><a className={styles.chartToggle} href={benchmark.exportHref(r.run_id, "json")}>JSON</a> · <a className={styles.chartToggle} href={benchmark.exportHref(r.run_id, "csv")}>CSV</a></>)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>

            <Panel title="Compare two runs" hint="For example two model versions. Losses are listed by themselves, never netted against gains.">
              <div className={styles.form}>
                <label className={styles.field}>Baseline
                  <Select value={base} onChange={(e) => setBase(e.target.value)}>
                    <option value="">Choose a run</option>
                    {finished.map((r) => <option key={r.run_id} value={r.run_id}>{r.run_id} · {r.model}</option>)}
                  </Select>
                </label>
                <label className={styles.field}>Candidate
                  <Select value={cand} onChange={(e) => setCand(e.target.value)}>
                    <option value="">Choose a run</option>
                    {finished.map((r) => <option key={r.run_id} value={r.run_id}>{r.run_id} · {r.model}</option>)}
                  </Select>
                </label>
                <div className={styles.actions}><Button size="small" onClick={runCompare} disabled={!base || !cand}>Compare</Button></div>
              </div>
              {cmpErr && <div className={styles.banner} role="alert">{cmpErr}</div>}
              {cmp && <CompareResult c={cmp} />}
            </Panel>

            <Loadable loading={detail.loading} error={detail.error} retry={detail.reload}>
              {detail.data && <RunReport run={detail.data} roleFilter={roles} />}
            </Loadable>
          </div>
        )}
      </Loadable>
    </div>
  );
}
