"use client";

import Link from "next/link";
import { platform } from "@/lib/platform-api";
import { Button } from "@/components/ui/button";
import { KeyCounts, Loadable, Meter, Panel, Tile } from "./bits";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

const TASK_LABELS: Record<string, string> = {
  understand: "Understand a new role",
  extract: "Read a resume",
  judge: "Judge against requirements",
  synthesize: "Write the Twin's read",
  plan_screening: "Plan screening questions",
  plan_investigation: "Plan an investigation",
  extract_screening_evidence: "Read screening answers",
  generate_followup: "Write a follow-up",
  generate_public_job: "Write the job page",
  generate_evaluation_method: "Draft what to look for",
  synthesize_candidate_intent: "Draft the hiring bar",
  synthesize_ideal_candidate: "Draft the ideal candidate",
  propose_search_terms: "Suggest search terms",
  search_room_chat: "Answer in chat",
  plan_multi_step_query: "Plan a chat answer",
  dynamic_rag_extract: "Find evidence for chat",
};

export default function OperationsSection() {
  const o = useLoad(() => platform.operations());
  const d = o.data;
  const failRate = d?.ai.failure_rate_24h;

  return (
    <div className={styles.section}>
      <div className={styles.toolbar}>
        <span className={styles.panelHint}>{d ? `As of ${new Date(d.as_of).toLocaleTimeString("en-GB")}` : ""}</span>
        <Button size="small" variant="ghost" onClick={o.reload} disabled={o.loading}>Refresh</Button>
      </div>
      <Loadable loading={o.loading} error={o.error} retry={o.reload}>
        {d && (
          <>
            <div className={styles.tiles}>
              <Tile label="AI calls (24 h)" value={d.ai.calls_24h.toLocaleString("en-GB")} />
              <Tile
                label="AI failures (24 h)"
                value={failRate === null || failRate === undefined ? "—" : `${(failRate * 100).toFixed(1)}%`}
                warn={(failRate ?? 0) > 0.05}
                note={<KeyCounts counts={d.ai.by_status_24h} />}
              />
              <Tile label="Latency p50 / p95" value={d.ai.latency_ms_p50 === null ? "—" : `${(d.ai.latency_ms_p50 / 1000).toFixed(1)} s`} note={d.ai.latency_ms_p95 === null ? undefined : `p95 ${(d.ai.latency_ms_p95 / 1000).toFixed(1)} s`} />
              <Tile
                label="Daily AI ceiling"
                value={`${d.ai.calls_today.toLocaleString("en-GB")} / ${d.ai.daily_ceiling.toLocaleString("en-GB")}`}
                note={<>Reading waits for the reset when reached<Meter value={d.ai.calls_today} max={d.ai.daily_ceiling} label="Calls today against the daily ceiling" /></>}
                warn={d.ai.calls_today >= d.ai.daily_ceiling * 0.8}
              />
              <Tile label="Needs-you items open" value={d.attention_open.toLocaleString("en-GB")} note="Across all workspaces" />
              <Tile
                label="Oldest resume waiting"
                value={d.processing.oldest_queued_at ? new Date(d.processing.oldest_queued_at).toLocaleString("en-GB", { dateStyle: "short", timeStyle: "short" }) : "None"}
                warn={!!d.processing.oldest_queued_at && Date.now() - new Date(d.processing.oldest_queued_at).getTime() > 3_600_000}
                note="Queued for reading"
              />
            </div>
            <div className={styles.grid2}>
              <Panel title="Resume reading" hint="Processing jobs by state, and why any failed in the last 24 hours">
                <p style={{ fontSize: "var(--text-sm)", marginBottom: 12 }}><KeyCounts counts={d.processing.jobs_by_status} /></p>
                {d.processing.failures_24h.length === 0 ? (
                  <p className={styles.muted}>No failures in the last 24 hours.</p>
                ) : (
                  <table className={styles.table}>
                    <thead><tr><th>Error</th><th className={styles.num}>Resumes</th></tr></thead>
                    <tbody>{d.processing.failures_24h.map((f) => <tr key={f.error}><td>{f.error}</td><td className={styles.num}>{f.count}</td></tr>)}</tbody>
                  </table>
                )}
              </Panel>
              <Panel title="Email to candidates (24 h)" hint="Every one approved by a recruiter first">
                <dl className={styles.dl}>
                  <dt>Journey emails</dt><dd><KeyCounts counts={d.email.candidate_messages_24h} /></dd>
                  <dt>Screening emails</dt><dd><KeyCounts counts={d.email.screening_emails_24h} /></dd>
                </dl>
              </Panel>
              <Panel title="Busiest workspaces today" hint={`Each workspace may make ${d.ai.per_workspace_limit.toLocaleString("en-GB")} AI calls a day`}>
                {d.ai.busiest_workspaces_today.length === 0 ? (
                  <p className={styles.muted}>No AI calls yet today.</p>
                ) : (
                  <table className={styles.table}>
                    <thead><tr><th>Workspace</th><th className={styles.num}>Calls today</th><th style={{ width: "35%" }}>Of its limit</th></tr></thead>
                    <tbody>
                      {d.ai.busiest_workspaces_today.map((w) => (
                        <tr key={w.organization_id}>
                          <td><Link className={styles.rowLink} href={`/admin/workspaces/${w.organization_id}`}>{w.name}</Link></td>
                          <td className={styles.num}>{w.calls_today.toLocaleString("en-GB")}</td>
                          <td><Meter value={w.calls_today} max={d.ai.per_workspace_limit} label={`${w.name} calls today`} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Panel>
              <Panel title="AI by model (24 h)">
                {d.ai.by_model_24h.length === 0 ? <p className={styles.muted}>No calls.</p> : (
                  <table className={styles.table}>
                    <thead><tr><th>Provider</th><th>Model</th><th className={styles.num}>Calls</th><th className={styles.num}>Failed</th></tr></thead>
                    <tbody>{d.ai.by_model_24h.map((m) => <tr key={`${m.provider}:${m.model}`}><td>{m.provider}</td><td>{m.model}</td><td className={styles.num}>{m.calls}</td><td className={styles.num}>{m.failed}</td></tr>)}</tbody>
                  </table>
                )}
              </Panel>
            </div>
            <Panel title="AI by task (24 h)" hint="Where the Twin spends its calls">
              {d.ai.by_task_24h.length === 0 ? <p className={styles.muted}>No calls.</p> : (
                <table className={styles.table}>
                  <thead><tr><th>Task</th><th className={styles.num}>Calls</th><th className={styles.num}>Failed</th><th className={styles.num}>Median latency</th></tr></thead>
                  <tbody>{d.ai.by_task_24h.map((t) => <tr key={t.task}><td>{TASK_LABELS[t.task] ?? t.task} <span style={{ color: "var(--color-text-tertiary)", fontSize: "12px" }}>{t.task}</span></td><td className={styles.num}>{t.calls}</td><td className={styles.num}>{t.failed}</td><td className={styles.num}>{(t.p50_ms / 1000).toFixed(1)} s</td></tr>)}</tbody>
                </table>
              )}
            </Panel>
          </>
        )}
      </Loadable>
    </div>
  );
}
