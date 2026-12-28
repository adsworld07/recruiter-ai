/**
 * Recruiter label review (design 2026-12-21, approved 2026-12-22).
 *
 * Public: /v1/public/label-review/{token}. A recruiter checks the benchmark's
 * synthetic candidates. Every answer is given blind; Claude's draft for an
 * item arrives only in the response that stores that item's answer, so the
 * survey never asks for it early. No response here ever carries the
 * reviewer's name or email.
 *
 * Staff: /v1/platform/label-reviews (D30 gate). Counts follow D78.
 */

import { request } from "@/lib/api";
import type { CountCell, ShareCell } from "@/lib/quality-api";

export type Choice = "shown" | "partly" | "not_shown_absent" | "not_shown_unknown" | "says_otherwise";
export type JobType = "same" | "related" | "mixed" | "different" | "cant_tell";
export type Advance = "yes" | "maybe" | "no";

export interface ClaudeDraft {
  state: string;
  words: string;
  evidence: string[];
}

export interface SurveyItem {
  key: string;
  kind: "function" | "competency";
  name: string;
  description: string;
  level: "must_have" | "preferred" | null;
  answer: { choice: string | null; words: string; evidence: string[] } | null;
  /** Present only once this item's own blind answer is stored. */
  claude: ClaudeDraft | null;
  verdict: { verdict: "agree" | "disagree"; reason: string | null } | null;
}

export interface SurveyCandidate {
  id: string;
  lines: { n: number; text: string }[];
  items: SurveyItem[];
  overall: { advance: Advance | null; reason: string | null } | null;
  complete: boolean;
}

export type Survey =
  | {
      status: "open";
      role: { code: string; title: string };
      about_done: boolean;
      expires_at: string;
      candidates: SurveyCandidate[];
      progress: { done: number; of: number };
    }
  | { status: "done"; answers: number };

export interface AboutYou {
  name: string;
  email: string;
  years: number;
  role_types: string[];
  consent: boolean;
}

const P = "/v1/public/label-review";
const t = (token: string) => `${P}/${encodeURIComponent(token)}`;

export const survey = {
  get: (token: string) => request<Survey>(t(token)),
  about: (token: string, body: AboutYou) => request<{ about_done: boolean }>(`${t(token)}/about`, { method: "POST", body: JSON.stringify(body) }),
  /** Stores and locks one blind answer; the response is the first time Claude's draft for it is seen. */
  answer: (token: string, body: { candidate_id: string; item: string; job_type?: JobType; choice?: Choice; lines?: number[] }) =>
    request<SurveyItem>(`${t(token)}/answers`, { method: "POST", body: JSON.stringify(body) }),
  verdict: (token: string, body: { candidate_id: string; item: string; verdict: "agree" | "disagree"; reason: string }) =>
    request<SurveyItem>(`${t(token)}/verdicts`, { method: "POST", body: JSON.stringify(body) }),
  overall: (token: string, body: { candidate_id: string; advance: Advance; reason: string }) =>
    request<{ advance: Advance; reason: string | null; review_done: boolean }>(`${t(token)}/overall`, { method: "POST", body: JSON.stringify(body) }),
};

// ── staff ──────────────────────────────────────────────────────────────────

export type InviteStatus = "not_opened" | "in_progress" | "done" | "expired" | "revoked";

export interface Invite {
  id: string;
  pseudonym: string;
  role_code: string;
  candidate_ids: string[];
  status: InviteStatus;
  created_at: string;
  expires_at: string;
  opened_at: string | null;
  last_activity_at: string | null;
  completed_at: string | null;
  candidates_done: number;
  answers: number;
  erased: boolean;
  reviewer: { name: string | null; email: string | null; years: number | null; role_types: string[]; consented_at: string | null } | null;
}

export interface LabelReviewOverview {
  available: boolean;
  dataset_version: string | null;
  invite_size: number;
  lifetime_days: number;
  roles: { role_code: string; title: string; candidates: number; candidate_reviews: { id: string; completed: number; pending: number }[] }[];
  invites: Invite[];
}

export interface Disagreement {
  candidate_id: string;
  item: string;
  item_name: string;
  reviewer: string;
  claude: string;
  claude_evidence: string[];
  recruiter: string;
  recruiter_evidence: string[];
  said: "agree" | "disagree" | null;
  reason: string | null;
}

export interface RoleResults {
  role_code: string;
  title: string;
  candidates: number;
  coverage: { none: CountCell; one: CountCell; two_or_more: CountCell };
  recruiter_vs_recruiter: ShareCell;
  recruiter_vs_claude: ShareCell;
  said_agree_after_reveal: ShareCell;
  disagreements: Disagreement[];
  would_advance: Record<string, Record<Advance, CountCell>>;
  reviewers: { reviewer: string; years: number | null; role_types: string[] }[];
  note: string;
}

const S = "/v1/platform/label-reviews";

export const labelReviews = {
  overview: () => request<LabelReviewOverview>(S),
  create: (role_code: string, candidate_ids?: string[]) =>
    request<Invite & { url: string; how: "fewest_reviews" | "chosen" }>(`${S}/invites`, {
      method: "POST",
      body: JSON.stringify(candidate_ids ? { role_code, candidate_ids } : { role_code }),
    }),
  revoke: (id: string) => request<Invite>(`${S}/invites/${id}/revoke`, { method: "POST" }),
  extend: (id: string, days = 7) => request<Invite>(`${S}/invites/${id}/extend`, { method: "POST", body: JSON.stringify({ days }) }),
  erase: (id: string, reason: string, with_answers: boolean) =>
    request<Invite>(`${S}/invites/${id}/erase`, { method: "POST", body: JSON.stringify({ reason, with_answers }) }),
  results: (role: string) => request<RoleResults>(`${S}/roles/${encodeURIComponent(role)}/results`),
  exportHref: (role: string) => `/api${S}/roles/${encodeURIComponent(role)}/export`,
};
