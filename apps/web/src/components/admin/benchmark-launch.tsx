"use client";

import { useEffect, useState } from "react";
import { formatUsd, type Estimate, type Launch } from "@/lib/benchmark-api";
import { Button } from "@/components/ui/button";
import { Panel } from "./bits";
import styles from "./admin.module.css";

const MODE_LABELS: Record<string, string> = {
  both: "Both modes (resume, then resume + interview)",
  resume: "Resume only",
  resume_interview: "Resume + interview",
};

const n = (x: number) => x.toLocaleString("en-US");

function rolesText(roles: string[], names: Record<string, string>, all: number) {
  if (all > 1 && roles.length >= all) return `All ${all} roles`;
  return roles.map((r) => (names[r] ? `${r} · ${names[r].replace(/_/g, " ")}` : r)).join(", ");
}

function basisText(e: Estimate) {
  const measured = Object.entries(e.per_candidate).filter(([, p]) => p.basis === "last_live_report");
  const guide = Object.entries(e.per_candidate).filter(([, p]) => p.basis === "guide");
  const parts: string[] = [];
  if (measured.length) {
    parts.push(measured.map(([m, p]) => `${MODE_LABELS[m] ?? m}: measured on the last live report, ${p.run_id} (${p.measured_candidates} candidates)`).join("; "));
  }
  if (guide.length) {
    parts.push(`${guide.map(([m]) => MODE_LABELS[m] ?? m).join(" and ")}: the guide's estimate, because no live report for ${guide.length > 1 ? "these modes" : "this mode"} exists yet`);
  }
  return parts.join(". ");
}

/** The owner sees what a live run will do and roughly what it costs, then confirms (D65, amended 2026-12-21). */
export function ConfirmLiveRun({
  estimate,
  roleNames,
  allRoles,
  starting,
  onConfirm,
  onCancel,
}: {
  estimate: Estimate;
  roleNames: Record<string, string>;
  allRoles: number;
  starting: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const e = estimate;
  const modes = Object.keys(e.per_candidate).length;
  return (
    <section className={styles.notice} aria-label="Confirm live run" style={{ marginTop: 12 }}>
      <p style={{ margin: "0 0 8px" }}>
        <strong>Start a live run?</strong> It sends these synthetic candidates to the real model with this server&apos;s Gemini key, and it costs money.
      </p>
      <dl className={styles.dl}>
        <dt>Roles</dt>
        <dd>{rolesText(e.roles, roleNames, allRoles)}</dd>
        <dt>Mode</dt>
        <dd>{MODE_LABELS[e.mode] ?? e.mode}</dd>
        <dt>Candidates</dt>
        <dd>
          {n(e.candidates)}{e.pairs ? " (including fairness assistants)" : ""}
          {modes > 1 ? `, each read in ${modes} modes: ${n(e.candidate_runs)} candidate runs` : ""}
        </dd>
        <dt>Estimated cost</dt>
        <dd>
          <strong>about {formatUsd(e.cost_usd)}</strong>
          {e.cost_usd_with_retries !== null && <> (up to {formatUsd(e.cost_usd_with_retries)} if the provider asks for retries)</>}
        </dd>
        <dt>Estimated tokens</dt>
        <dd>{n(e.input_tokens)} input, {n(e.output_tokens)} output{e.priced_at ? `, priced as ${e.priced_at}` : ""}</dd>
        <dt>Based on</dt>
        <dd>{basisText(e)}</dd>
        <dt>Live runs today</dt>
        <dd>{e.runs_today} of {e.per_day} (UTC day)</dd>
      </dl>
      {e.unpriced_models.length > 0 && (
        <p className={styles.panelHint}>No list price for {e.unpriced_models.join(", ")}, so the cost can&apos;t be estimated. Set LLM_PRICES_USD_PER_MTOK on the API.</p>
      )}
      {e.refusal && <p className={styles.panelHint} role="alert">{e.refusal}</p>}
      <div className={styles.actions} style={{ marginTop: 10 }}>
        <Button size="small" onClick={onConfirm} disabled={starting || !!e.refusal}>
          {starting ? "Starting…" : `Start live run, about ${formatUsd(e.cost_usd)}`}
        </Button>
        <Button size="small" variant="ghost" onClick={onCancel} disabled={starting}>Cancel</Button>
      </div>
    </section>
  );
}

function elapsed(from: string, to?: string | null) {
  const s = Math.max(0, Math.round(((to ? Date.parse(to) : Date.now()) - Date.parse(from)) / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

const RESULT: Record<Launch["status"], string> = {
  running: "Running",
  stopping: "Stopping",
  complete: "Finished",
  complete_with_failures: "Finished, with failed candidates",
  stopped: "Stopped",
  failed: "Ended before writing its report",
};

/** The newest run started from this page: live progress with a Stop button, then its result. */
export function LaunchProgress({
  launch,
  isOwner,
  onStop,
  onOpen,
}: {
  launch: Launch;
  isOwner: boolean;
  onStop: () => Promise<void>;
  onOpen: (runId: string) => void;
}) {
  const [stopping, setStopping] = useState(false);
  const [, tick] = useState(0);
  const active = launch.status === "running" || launch.status === "stopping";
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => tick((x) => x + 1), 1000);
    return () => clearInterval(t);
  }, [active]);

  const pct = launch.total > 0 ? Math.min(100, (launch.done / launch.total) * 100) : 0;
  const kind = launch.live ? "Live" : `Fake (${launch.fake === "empty" ? "empty" : "keywords"})`;
  const title = active ? (launch.live ? "Live run in progress" : "Run in progress") : "Last run started here";
  const stop = async () => {
    setStopping(true);
    try {
      await onStop();
    } finally {
      setStopping(false);
    }
  };
  return (
    <Panel
      title={title}
      hint={`${kind} · ${MODE_LABELS[launch.mode] ?? launch.mode} · ${launch.roles.join(", ")} · ${active ? `started ${elapsed(launch.started_at)} ago` : `ran for ${elapsed(launch.started_at, launch.finished_at)}`}`}
      actions={active && isOwner ? (
        <Button size="small" variant="ghost" onClick={stop} disabled={stopping || launch.status === "stopping"}>
          {launch.status === "stopping" || stopping ? "Stopping…" : "Stop run"}
        </Button>
      ) : undefined}
    >
      <p className={styles.panelHint} role="status" aria-live="polite">
        <strong>{RESULT[launch.status]}</strong>: {n(launch.done)} of {n(launch.total)} candidate runs
        {launch.failed_so_far ? `, ${launch.failed_so_far} failed (recorded, never skipped)` : ", none failed"}
        {active && launch.parts.length > 0 && launch.parts[launch.parts.length - 1].last ? ` · last read ${launch.parts[launch.parts.length - 1].last}` : ""}
      </p>
      <div className={styles.meter} role="progressbar" aria-valuenow={launch.done} aria-valuemin={0} aria-valuemax={launch.total} aria-label="Candidates read">
        <div className={styles.meterFill} style={{ width: `${pct}%` }} />
      </div>
      {launch.parts.length > 1 && (
        <ul className={styles.panelHint} style={{ margin: "8px 0 0", paddingLeft: 18 }}>
          {launch.parts.map((p) => (
            <li key={p.run_id}>{MODE_LABELS[p.mode ?? ""] ?? p.mode}: {p.done}/{p.total ?? "?"}{p.failed ? `, ${p.failed} failed` : ""} · {p.status}</li>
          ))}
        </ul>
      )}
      {launch.live && (
        <p className={styles.panelHint} style={{ marginTop: 8 }}>
          Estimated {formatUsd(launch.estimate?.cost_usd)}
          {launch.input_tokens != null && !active && (
            <>; used {n(launch.input_tokens)} input and {n(launch.output_tokens ?? 0)} output tokens, about {formatUsd(launch.cost_usd)}</>
          )}
          .
        </p>
      )}
      {!active && (launch.stored_run_ids?.length ?? 0) > 0 && (
        <p className={styles.panelHint}>
          Stored on this server, so it is in Runs and Compare:{" "}
          {launch.stored_run_ids!.map((id, i) => (
            <span key={id}>{i > 0 && ", "}<button type="button" className={styles.chartToggle} onClick={() => onOpen(id)}>{id}</button></span>
          ))}
        </p>
      )}
      {!active && !launch.live && (launch.run_ids?.length ?? 0) > 0 && (
        <p className={styles.panelHint}>
          Report{launch.run_ids!.length > 1 ? "s" : ""} in Runs:{" "}
          {launch.run_ids!.map((id, i) => (
            <span key={id}>{i > 0 && ", "}<button type="button" className={styles.chartToggle} onClick={() => onOpen(id)}>{id}</button></span>
          ))}
        </p>
      )}
      {launch.store_refused && Object.keys(launch.store_refused).length > 0 && (
        <div className={styles.banner} role="alert">
          Not stored: {Object.entries(launch.store_refused).map(([id, why]) => `${id}: ${why}`).join("; ")}
        </div>
      )}
      {launch.status === "stopped" && <p className={styles.panelHint}>Stopped by an owner. What it finished is kept; nothing else was stored.</p>}
      {launch.status === "failed" && <p className={styles.panelHint}>The run&apos;s process ended before it wrote every report. Its log is in the report folder on the server.</p>}
    </Panel>
  );
}
