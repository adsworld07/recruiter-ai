/**
 * D31: posting channels, Greenhouse import, and feedback from interviewers
 * outside the workspace. Same transport as api.ts.
 */

import { request } from "@/lib/api";

export interface SourceCount {
  key: string;
  label: string;
  count: number;
}

export interface DistributionOut {
  status: "not_published" | "draft" | "published" | "closed";
  published: boolean;
  sources: SourceCount[];
  total: number;
  feeds: {
    enabled: boolean;
    linkedin_feed_url: string | null;
    indeed_feed_url: string | null;
    linkedin_company_id: string | null;
    can_manage: boolean;
  };
  links: {
    direct: string;
    linkedin: string;
    naukri: string;
    referral: string;
    careers: string;
    linkedin_share: string;
    whatsapp_share: string;
    email_share: string;
  } | null;
  naukri_text: string | null;
  /** Drafted, editable text per channel; each ends in that channel's tracked link. */
  drafts: ShareDrafts | null;
  google: { structured_data: boolean; valid_through: string | null; rich_results_test_url: string } | null;
}

export interface ShareDrafts {
  linkedin_post: string;
  whatsapp: string;
  email_subject: string;
  email_body: string;
  linkedin_job_title: string;
  linkedin_job_description: string;
}

export const getDistribution = (hiringGoalId: string) =>
  request<DistributionOut>(`/v1/hiring-goals/${hiringGoalId}/distribution`);

/* ── Greenhouse ─────────────────────────────────────── */

export interface GreenhouseStatus {
  connected: boolean;
  client_id_hint: string | null;
  connected_at: string | null;
  last_used_at: string | null;
  last_error: string | null;
  can_manage: boolean;
}
export interface GreenhouseJob {
  id: number;
  name: string;
  opened_at: string | null;
}
export interface GreenhouseCandidate {
  application_id: number;
  name: string | null;
  email: string | null;
  title: string | null;
  company: string | null;
  location: string | null;
  stage: string | null;
  has_resume: boolean;
  already_on_role: boolean;
}
export interface GreenhouseImportOut {
  imported: number;
  already_on_role: number;
  with_resume: number;
  from_profile: number;
  needs_resume: number;
  errors: { name: string | null; reason: string }[];
}

export const getGreenhouse = () => request<GreenhouseStatus>(`/v1/integrations/greenhouse`);
export const connectGreenhouse = (client_id: string, client_secret: string) =>
  request<GreenhouseStatus>(`/v1/integrations/greenhouse`, {
    method: "PUT",
    body: JSON.stringify({ client_id, client_secret }),
  });
export const disconnectGreenhouse = () =>
  request<GreenhouseStatus>(`/v1/integrations/greenhouse`, { method: "DELETE" });
export const listGreenhouseJobs = () => request<GreenhouseJob[]>(`/v1/integrations/greenhouse/jobs`);
export const previewGreenhouse = (hiringGoalId: string, jobId: number) =>
  request<{ candidates: GreenhouseCandidate[]; max_import: number }>(
    `/v1/hiring-goals/${hiringGoalId}/import/greenhouse/${jobId}`,
    { timeoutMs: 90_000 },
  );
export const importGreenhouse = (hiringGoalId: string, jobId: number, applicationIds: number[]) =>
  request<GreenhouseImportOut>(`/v1/hiring-goals/${hiringGoalId}/import/greenhouse`, {
    method: "POST",
    body: JSON.stringify({ greenhouse_job_id: jobId, application_ids: applicationIds }),
    timeoutMs: 180_000,
  });

/* ── Feedback from outside interviewers ─────────────── */

export interface FeedbackRequestOut {
  id: string;
  application_id: string;
  interview_id: string | null;
  reviewer_name: string;
  reviewer_email: string;
  interview_type: string;
  status: "open" | "submitted" | "cancelled" | "expired";
  email_state: "pending" | "sent" | "failed" | "uncertain";
  expires_at: string | null;
  created_at: string | null;
  submitted_at: string | null;
  feedback_id: string | null;
  /** B-04: made by Recruiter AI when the interview was booked. */
  automatic?: boolean;
  /** Null: they have the link to prepare with, and are asked when the interview ends. */
  asked_at?: string | null;
  reminded_at?: string | null;
  /** Only on create and resend: the link itself, to share by hand if the email does not arrive. */
  link?: string;
}

export const listFeedbackRequests = (applicationId: string) =>
  request<FeedbackRequestOut[]>(`/v1/applications/${applicationId}/feedback-requests`);
export const createFeedbackRequest = (
  applicationId: string,
  data: { reviewer_name: string; reviewer_email: string; interview_type?: string; interview_id?: string | null },
) =>
  request<FeedbackRequestOut>(`/v1/applications/${applicationId}/feedback-requests`, {
    method: "POST",
    body: JSON.stringify(data),
  });
export const resendFeedbackRequest = (id: string) =>
  request<FeedbackRequestOut>(`/v1/feedback-requests/${id}/resend`, { method: "POST" });
export const cancelFeedbackRequest = (id: string) =>
  request<FeedbackRequestOut>(`/v1/feedback-requests/${id}/cancel`, { method: "POST" });

export interface PublicFeedbackView {
  status: "open" | "submitted" | "cancelled" | "expired";
  message: string | null;
  /** For a closed link: "This interview has moved", or null. */
  heading?: string | null;
  organization_name: string | null;
  role_title: string | null;
  candidate_name: string | null;
  reviewer_name: string;
  interview_type: string;
  interview_date: string | null;
  /** B-11: "before" the interview the link helps them prepare; "after" it is the form. */
  stage?: "before" | "after";
  when?: string | null;
  where?: string | null;
  questions?: { about: string; ask: string; why: string }[];
  /** The requirements the interview plan gives this round, by name. */
  covers?: string[];
  requirements: { id: string; name: string; importance: string }[];
  rating_labels: Record<string, string>;
}
export const getPublicFeedback = (token: string) => request<PublicFeedbackView>(`/v1/public/feedback/${token}`);
export const submitPublicFeedback = (
  token: string,
  data: {
    ratings: { requirement_id: string; name: string; rating: number | null; note: string }[];
    strengths: string;
    concerns: string;
    observations: string;
    recommendation: string;
    comments: string;
    interview_date?: string | null;
  },
) => request<{ message: string }>(`/v1/public/feedback/${token}`, { method: "POST", body: JSON.stringify(data) });
