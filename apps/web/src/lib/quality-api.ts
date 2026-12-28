/**
 * D78: pilot quality for Recruiter AI staff (/v1/platform/quality). Counts only: the
 * server hides every count under 5 before it is sent, so nothing here can show one.
 * "Agreement with recruiters", never accuracy: a recruiter's call is a signal.
 */

import { request } from "@/lib/api";

export type Period = "7d" | "30d" | "90d" | "all";

/** A count: the number (5 or more), or "fewer than 5". */
export type CountCell = { n: number } | { fewer_than: number };

/** A share with its Wilson bracket, or why it is not shown. */
export type ShareCell =
  | { shown: true; count: number; of: number; rate: number; wilson95: [number, number] | null }
  | { shown: false; reason: "no_cases" | "fewer_than_5_cases" }
  | { shown: false; reason: "fewer_than_5_count" | "fewer_than_5_rest"; of: number };

export type MedianCell = { shown: true; seconds: number; of: number } | { shown: false; reason: "no_cases" | "fewer_than_5_cases" };

export interface QualityRow {
  candidates_added: CountCell;
  candidates_read: CountCell;
  lane_mix: Record<string, CountCell>;
  recruiter_acted: CountCell;
  agreement: ShareCell;
  twin_advanced_recruiter_rejected: ShareCell;
  twin_not_advanced_recruiter_advanced: ShareCell;
  not_a_match_recruiter_advanced: ShareCell;
  needs_you_resolutions: Record<string, Record<"advanced" | "held" | "rejected" | "undecided", CountCell>>;
  hires_by_first_lane: Record<string, CountCell>;
  recruiter_undo_rate: ShareCell;
  interview_rejudgments: CountCell;
  interview_rejudgments_changed_lane: ShareCell;
  interview_feedback_submitted: CountCell;
  failed_reads: ShareCell;
  median_time_to_first_read: MedianCell;
}

export interface SideBySideRow {
  family: string;
  family_name: string;
  functions: string[];
  roles: string[];
  benchmark: null | {
    run_id: string;
    commit: string | null;
    created_at: string | null;
    mode: string;
    labels: "draft" | "adjudicated";
    outcome_agreement: { count: number; of: number; rate: number | null; wilson95: [number, number] | null };
  };
  pilot_agreement: ShareCell;
}

export interface Quality {
  as_of: string;
  period: Period;
  min_cell: number;
  excluded: { account_statuses: string[]; workspaces: number };
  lane_names: Record<string, string>;
  taxonomy_version: string;
  functions_not_benchmarked: string[];
  overall: QualityRow;
  by_function: (QualityRow & { function: string })[];
  by_workspace: (QualityRow & { organization_id: string; name: string })[];
  side_by_side: SideBySideRow[];
}

export const pilotQuality = (period: Period) => request<Quality>(`/v1/platform/quality?period=${period}`);

export function formatCount(c: CountCell | undefined): string {
  if (!c) return "No data";
  return "n" in c ? c.n.toLocaleString("en-GB") : "Fewer than 5";
}

const pct = (x: number) => `${Math.round(x * 100)}%`;

/** "12 of 20 (60%) · 95% CI 39–78%", or why it is hidden. Never a 0 that means unknown. */
export function formatShare(s: ShareCell | undefined): string {
  if (!s) return "No data";
  if (s.shown) {
    // Interval ends round outward, so it is never shown narrower than it is.
    const ci = s.wilson95 ? ` · 95% CI ${Math.floor(s.wilson95[0] * 100)}–${Math.ceil(s.wilson95[1] * 100)}%` : "";
    return `${s.count} of ${s.of} (${pct(s.rate)})${ci}`;
  }
  switch (s.reason) {
    case "no_cases":
      return "No cases yet";
    case "fewer_than_5_cases":
      return "Fewer than 5 cases";
    case "fewer_than_5_count":
      return `Fewer than 5 of ${s.of}`;
    case "fewer_than_5_rest":
      return `All but fewer than 5 of ${s.of}`;
  }
}

export function formatDuration(m: MedianCell | undefined): string {
  if (!m) return "No data";
  if (!m.shown) return m.reason === "no_cases" ? "No reads yet" : "Fewer than 5 reads";
  const s = m.seconds;
  if (s < 90) return `${s} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  if (s < 172800) return `${(s / 3600).toFixed(1)} h`;
  return `${(s / 86400).toFixed(1)} days`;
}
