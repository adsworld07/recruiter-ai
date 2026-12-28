/**
 * D65: the Hire Benchmark Lab's staff view (/v1/platform/benchmark). Recruiter AI staff
 * only, like the rest of /v1/platform. Synthetic candidates by ID, draft labels;
 * never customer data and never a candidate's name.
 */

import { request } from "@/lib/api";

export interface Rate {
  count: number;
  of: number;
  rate: number | null;
  wilson95: [number, number] | null;
  measured_against?: Record<string, number>;
  n_failed_excluded?: number;
  proposed_internal_target?: number;
}

export interface RunRow {
  run_id: string;
  mode: string | null;
  model: string | null;
  status: "running" | "complete" | "complete_with_failures" | "incomplete" | "stopped" | string;
  done: number;
  total: number | null;
  failed: number;
  roles: string[] | null;
  started_at?: string | null;
  created_at?: string | null;
  last?: string | null;
  outcome_agreement?: Rate;
  mechanics_only?: boolean;
  source?: "uploaded" | "file" | "live_run";
  launch_id?: string | null;
}

/** What a live run would cost, from the last live report's token usage or, before one exists, the guide. */
export interface Estimate {
  mode: StartRun["mode"];
  candidates: number;
  candidate_runs: number;
  per_candidate: Record<string, { input_tokens: number; output_tokens: number; basis: "last_live_report" | "guide"; run_id?: string; measured_candidates?: number }>;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
  cost_usd_with_retries: number | null;
  priced_at: string | null;
  unpriced_models: string[];
  basis: "last_live_report" | "guide" | "mixed";
  roles: string[];
  pairs: boolean;
  runs_today: number;
  per_day: number;
  refusal: string | null;
}

/** The newest run started from this page (D65): progress while it runs, its result once it ends. */
export interface Launch {
  launch_id: string;
  live: boolean;
  mode: StartRun["mode"];
  roles: string[];
  pairs: boolean;
  fake: StartRun["fake"] | null;
  candidates: number;
  estimate: Estimate | null;
  started_at: string;
  status: "running" | "stopping" | "complete" | "complete_with_failures" | "stopped" | "failed";
  stop_requested_at?: string | null;
  finished_at?: string | null;
  run_ids?: string[] | null;
  stored_run_ids?: string[] | null;
  store_refused?: Record<string, string> | null;
  failed?: number | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  cost_usd?: number | null;
  parts: { run_id: string; mode: string | null; status: string | null; done: number; total: number | null; failed: number; last: string | null }[];
  done: number;
  total: number;
  failed_so_far: number;
}

export interface RoleRow {
  role_code: string;
  role_key: string;
  family: string;
  candidates: number;
  variants: number;
}

export interface BenchmarkOverview {
  available: boolean;
  dataset: null | {
    version: string;
    seed: number | null;
    from_report?: string;
    generator_sha256: string;
    synthetic: true;
    candidates: number;
    variants: number;
    scenarios: { name: string; per_role: number }[];
    roles: RoleRow[];
    labels: string;
  };
  can_start?: boolean;
  can_upload?: boolean;
  start_refusal?: string | null;
  live?: { can_start: boolean; refusal: string | null; runs_today: number; per_day: number };
  launch?: Launch | null;
  runs: RunRow[];
}

export interface GroupRow {
  n: number;
  failed: number;
  outcome_agreement: Rate;
  no_false_rejection: Rate;
  false_acceptance: Rate;
  must_have_state_agreement: Rate;
  lanes: Record<string, number>;
}

export interface Miss {
  id: string;
  role_code: string;
  scenario: string;
  expected: string;
  lane: string | null;
  kind: string;
  state_mismatches: Record<string, { pipeline: string | null; label: string }>;
  evidence: { requirement_key: string | null; state: string | null; verified: boolean; text: string }[];
}

export interface FairnessPair {
  base: string;
  variant: string;
  both_judged: boolean;
  lane: (string | null)[];
  same_lane: boolean;
  same_requirement_states: boolean;
  consistent: boolean;
}

export interface RunRecord {
  id: string;
  role_code: string;
  status: string;
  error: string | null;
  attempts?: number;
  lane?: string | null;
}

export interface RunDetail {
  run_id: string;
  mode: string;
  model: string;
  caveat: string;
  mechanics_only: boolean;
  created_at: string | null;
  dataset: { version: string; candidates: number; roles: string[]; includes_pairs: boolean };
  provenance: Record<string, string | boolean | null>;
  label_leak_check: { leaked: boolean; checked_strings: number; model_input_chars: number; found: string[] } | null;
  identity_check: Record<string, unknown> | null;
  summary: {
    candidates: number;
    failed_candidates: { count: number; ids: string[]; errors: Record<string, string> };
    label_status: Record<string, number>;
    metrics: Record<string, Rate>;
    also_reported: Record<string, Rate>;
    fairness_pairs: FairnessPair[];
    by_role: Record<string, GroupRow>;
    by_family: Record<string, GroupRow>;
    by_scenario: Record<string, GroupRow>;
    misses?: Miss[];
    interview_counterfactual?: { note: string; outcome_changed_by_interview: number; lane_followed: number };
  };
  failed_records: RunRecord[];
  records: RunRecord[];
}

export interface Comparison {
  baseline: { run_id: string; mode: string; model: string };
  candidate: { run_id: string; mode: string; model: string };
  warnings: string[];
  shared_candidates: number;
  counts: Record<string, number>;
  new_false_positives: { id: string; scenario: string; expected: string; lane: (string | null)[] }[];
  new_false_rejections: { id: string; scenario: string; expected: string; lane: (string | null)[] }[];
  newly_wrong: { id: string; scenario: string; expected: string; lane: (string | null)[] }[];
  fairness_by_family: Record<string, { pairs: number; consistent_before: number; consistent_after: number; became_inconsistent: string[] }>;
  fairness_families_worse: string[];
  outcome_agreement_by_family: Record<string, { outcome_agreement_before: (number | null)[]; outcome_agreement_after: (number | null)[]; worse: boolean }>;
  families_worse: string[];
  note: string;
}

export interface StartRun {
  mode: "resume" | "resume_interview" | "both";
  roles: string[];
  fake: "lexical" | "empty";
  pairs: boolean;
  /** Live: the server's own Gemini key, never the browser's. Needs `confirm` after the owner saw the estimate. */
  live?: boolean;
  confirm?: boolean;
}

const B = "/v1/platform/benchmark";

export const benchmark = {
  overview: () => request<BenchmarkOverview>(B),
  run: (id: string) => request<RunDetail>(`${B}/runs/${encodeURIComponent(id)}`),
  compare: (base: string, candidate: string) =>
    request<Comparison>(`${B}/compare?base=${encodeURIComponent(base)}&candidate=${encodeURIComponent(candidate)}`),
  /** D73: store a run's JSON report on this server (owners only). The file is sent as-is. */
  upload: (file: File) =>
    file.text().then((body) => request<{ run_id: string; stored: boolean; candidates: number }>(`${B}/reports`, { method: "POST", body })),
  start: (body: StartRun) =>
    request<{ started: boolean; launch_id: string; live: boolean; estimate: Estimate | null }>(`${B}/runs`, { method: "POST", body: JSON.stringify(body) }),
  estimate: (mode: StartRun["mode"], roles: string[], pairs: boolean) =>
    request<Estimate>(`${B}/estimate?mode=${mode}&roles=${encodeURIComponent(roles.join(","))}&pairs=${pairs}`),
  stop: () => request<{ stopping: boolean; launch_id: string }>(`${B}/runs/stop`, { method: "POST" }),
  exportHref: (id: string, format: "json" | "csv") => `/api${B}/runs/${encodeURIComponent(id)}/export?format=${format}`,
};

/** "12/20 (60%) · 95% CI 39–78%". A rate is never shown without its count. */
export function formatRate(r: Rate | undefined | null): string {
  if (!r || !r.of) return "no cases";
  const pct = (x: number) => `${Math.round(x * 100)}%`;
  // Interval ends round outward, so an interval is never shown narrower than it is.
  const ci = r.wilson95 ? ` · 95% CI ${Math.floor(r.wilson95[0] * 100)}%–${Math.ceil(r.wilson95[1] * 100)}%` : "";
  return `${r.count}/${r.of} (${pct(r.count / r.of)})${ci}`;
}

/** "$2.40", "$0.011". A run of a few cents keeps its third decimal; an unpriced model is said, never shown as free. */
export function formatUsd(x: number | null | undefined): string {
  if (x === null || x === undefined) return "not priced";
  return `$${x.toFixed(x < 0.1 ? 3 : 2)}`;
}

/** D79: one live run's numbers for one role family. */
export interface TrendPoint {
  run_id: string;
  commit: string | null;
  created_at: string | null;
  n: number | null;
  labels: "draft" | "adjudicated";
  outcome_agreement: Rate;
  false_acceptance: Rate;
  no_false_rejection: Rate;
}

export interface Trend {
  modes: Record<string, Record<string, TrendPoint[]>>; // mode -> family -> points, oldest first
  live_runs: number;
  fake_runs_left_out: number;
  labels_note: string;
}

export const benchmarkTrend = () => request<Trend>(`${B}/trend`);

/** "1 role", "3 roles" (guide issue 5). */
export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}
