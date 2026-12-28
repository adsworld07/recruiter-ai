/**
 * D30: the staff admin API (/v1/platform). Recruiter AI staff only; the server
 * answers 404 to everyone else. Counts and account metadata, never candidate data.
 */

import { request } from "@/lib/api";

export type PlatformRole = "owner" | "operator";
export type AccountStatus = "active" | "internal" | "archived";
export type IssueStatus = "open" | "in_progress" | "resolved";

export interface Overview {
  as_of: string;
  workspaces: { total: number; active_7d: number; active_30d: number; new_30d: number; suspended: number };
  people: { total: number; new_30d: number };
  hiring: { candidates_7d: number; roles_live: number };
  issues: { open: number; processing_failures_24h: number };
  ai: { calls_today: number; daily_ceiling: number; cost_month_usd?: number; unpriced_calls_month: number };
}

export interface GrowthWeek {
  week_start: string;
  new_workspaces: number;
  new_people: number;
  roles_created: number;
  candidates_added: number;
  interviews_scheduled: number;
  active_workspaces: number;
  total_workspaces: number;
  total_people: number;
}

export interface WorkspaceRow {
  id: string;
  name: string;
  created_at: string;
  suspended_at: string | null;
  suspended_reason: string | null;
  account_status: AccountStatus;
  account_note: string | null;
  members: number;
  roles: number;
  roles_live: number;
  candidates: number;
  candidates_30d: number;
  ai_calls_30d: number;
  open_issues: number;
  last_active_at: string | null;
}

export interface WorkspacePerson {
  user_id: string;
  email: string;
  name: string | null;
  role: string;
  joined_at: string;
  email_verified: boolean;
  suspended_at: string | null;
  platform_role: PlatformRole | null;
  last_sign_in_at: string | null;
}

export interface AiUsage {
  cost_usd?: number;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  unpriced_calls: number;
}

export interface Issue {
  id: string;
  message: string;
  page_path: string | null;
  created_at: string;
  status: IssueStatus;
  internal_note: string | null;
  resolved_at: string | null;
  reporter: { user_id: string; email: string; name: string | null };
  organization: { id: string; name: string };
}

export interface AuditEvent {
  id: string;
  created_at: string;
  action: string;
  actor_email: string;
  target_email: string | null;
  organization_id: string | null;
  organization_name: string | null;
  reason: string | null;
  details: Record<string, unknown> | null;
}

export interface WorkspaceDetail extends WorkspaceRow {
  people: WorkspacePerson[];
  roles_by_status: Record<string, number>;
  emails_to_candidates: Record<string, number>;
  ai_30d: AiUsage;
  issues: Issue[];
  audit: AuditEvent[];
}

export interface Operations {
  as_of: string;
  ai: {
    calls_24h: number;
    by_status_24h: Record<string, number>;
    failure_rate_24h: number | null;
    latency_ms_p50: number | null;
    latency_ms_p95: number | null;
    by_model_24h: { provider: string; model: string; calls: number; failed: number }[];
    by_task_24h: { task: string; calls: number; failed: number; p50_ms: number }[];
    calls_today: number;
    daily_ceiling: number;
    per_workspace_limit: number;
    busiest_workspaces_today: { organization_id: string; name: string; calls_today: number }[];
  };
  processing: {
    jobs_by_status: Record<string, number>;
    failures_24h: { error: string; count: number }[];
    oldest_queued_at: string | null;
  };
  email: { candidate_messages_24h: Record<string, number>; screening_emails_24h: Record<string, number> };
  attention_open: number;
}

export interface SignupInvite {
  id: string;
  email: string | null;
  note: string | null;
  created_at: string;
  expires_at: string;
  used_at: string | null;
  used_by_organization_id: string | null;
  used_by_organization_name: string | null;
  state: "active" | "used" | "revoked" | "expired";
  code?: string;
  signup_url?: string;
}

export interface Staff {
  user_id: string;
  email: string;
  name: string | null;
  platform_role: PlatformRole;
}

export interface PersonResult {
  user_id: string;
  email: string;
  name: string | null;
  joined_at: string;
  email_verified: boolean;
  suspended_at: string | null;
  platform_role: PlatformRole | null;
  organization_id: string | null;
  organization_name: string | null;
  role: string | null;
}

const P = "/v1/platform";
const json = (method: string, body?: unknown) => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });

export const platform = {
  overview: () => request<Overview>(`${P}/overview`),
  growth: (weeks = 12) => request<{ weeks: GrowthWeek[] }>(`${P}/growth?weeks=${weeks}`),
  workspaces: (q?: string) => request<WorkspaceRow[]>(`${P}/workspaces${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  workspace: (id: string) => request<WorkspaceDetail>(`${P}/workspaces/${id}`),
  suspendWorkspace: (id: string, reason: string) => request(`${P}/workspaces/${id}/suspend`, json("POST", { reason })),
  reactivateWorkspace: (id: string, reason: string) => request(`${P}/workspaces/${id}/reactivate`, json("POST", { reason })),
  updateAccount: (
    id: string,
    body: { account_status: AccountStatus; account_note: string | null }
  ) => request(`${P}/workspaces/${id}/account`, json("PUT", body)),
  makeAdmin: (orgId: string, userId: string, reason: string) =>
    request(`${P}/workspaces/${orgId}/members/${userId}/make-admin`, json("POST", { reason })),
  people: (q: string) => request<PersonResult[]>(`${P}/people?q=${encodeURIComponent(q)}`),
  suspendPerson: (id: string, reason: string) => request(`${P}/people/${id}/suspend`, json("POST", { reason })),
  reactivatePerson: (id: string, reason: string) => request(`${P}/people/${id}/reactivate`, json("POST", { reason })),
  resetLink: (id: string, reason: string) =>
    request<{ email: string; url: string; expires_at: string }>(`${P}/people/${id}/password-reset`, json("POST", { reason })),
  issues: (status?: IssueStatus | "unresolved") =>
    request<{ counts: Record<IssueStatus, number>; issues: Issue[] }>(`${P}/issues${status ? `?status=${status}` : ""}`),
  updateIssue: (id: string, body: { status: IssueStatus; internal_note?: string | null }) =>
    request(`${P}/issues/${id}`, json("PATCH", body)),
  operations: () => request<Operations>(`${P}/operations`),
  invites: () => request<SignupInvite[]>(`${P}/signup-invites`),
  createInvite: (body: { email?: string | null; note?: string | null }) =>
    request<SignupInvite>(`${P}/signup-invites`, json("POST", body)),
  revokeInvite: (id: string) => request<SignupInvite>(`${P}/signup-invites/${id}/revoke`, json("POST")),
  staff: () => request<Staff[]>(`${P}/staff`),
  grantStaff: (email: string, platform_role: PlatformRole) => request<Staff>(`${P}/staff`, json("POST", { email, platform_role })),
  revokeStaff: (id: string) => request(`${P}/staff/${id}`, json("DELETE")),
  audit: () => request<AuditEvent[]>(`${P}/audit`),
};

/* ── Formatting ───────────────────────────────────────── */

export function formatUsd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: value < 1 ? 4 : 2,
  }).format(value);
}

export function relativeDays(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "never";
  const days = Math.floor((now.getTime() - new Date(iso).getTime()) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 30) return `${days} days ago`;
  const months = Math.floor(days / 30);
  return months === 1 ? "a month ago" : `${months} months ago`;
}

export function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export const ACTION_LABELS: Record<string, string> = {
  "workspace.suspended": "Paused workspace",
  "workspace.reactivated": "Reactivated workspace",
  "workspace.account_updated": "Updated account",
  "member.made_admin": "Made admin",
  "person.suspended": "Paused account",
  "person.reactivated": "Reactivated account",
  "person.reset_link_issued": "Issued reset link",
  "issue.updated": "Updated report",
  "signup_invite.created": "Created sign-up code",
  "signup_invite.revoked": "Revoked sign-up code",
  "staff.granted": "Granted staff access",
  "staff.revoked": "Removed staff access",
};
