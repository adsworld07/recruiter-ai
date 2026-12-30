/**
 * Recruiter AI API client.
 *
 * Every call goes through the Next.js rewrite proxy (/api → localhost:8000)
 * so session cookies are same-origin.
 */

import { OFFLINE_MESSAGE, announceSessionEnded, isSessionEnd, plainMessage } from "./plain-errors";

const BASE = "/api";

export interface RequestOptions extends RequestInit {
  timeoutMs?: number;
}

export class ApiError extends Error {
  status: number;
  code?: string;
  isTimeout?: boolean;

  constructor(message: string, status: number = 500, code?: string, isTimeout: boolean = false) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.isTimeout = isTimeout;
  }
}

/**
 * Every API call goes through here. A dropped network becomes a plain
 * ApiError (never "Failed to fetch"); a 401 outside sign-in is announced once
 * so the shell can offer to sign in again in place, keeping the page as it is.
 */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, init);
  } catch (err: any) {
    if (err?.name === "AbortError" || err?.name === "TimeoutError") throw err;
    throw new ApiError(OFFLINE_MESSAGE, 0, "NETWORK_ERROR", false);
  }
  if (isSessionEnd(path, res.status)) announceSessionEnded();
  return res;
}

/** The server's own message for a failed response, or a plain sentence. */
export function failureMessage(path: string, status: number, body: any): string {
  const text = [body?.error?.message, body?.detail, body?.message].find((v) => typeof v === "string");
  return plainMessage(path, status, text);
}

export async function request<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const { timeoutMs, signal: callerSignal, ...fetchOptions } = options;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let controller: AbortController | undefined;
  let signal = callerSignal;

  if (timeoutMs && timeoutMs > 0) {
    controller = new AbortController();
    if (callerSignal) {
      if (callerSignal.aborted) {
        controller.abort(callerSignal.reason);
      } else {
        callerSignal.addEventListener("abort", () => {
          controller?.abort(callerSignal.reason);
        });
      }
    }
    timer = setTimeout(() => {
      controller?.abort(new DOMException("The request timed out.", "TimeoutError"));
    }, timeoutMs);
    signal = controller.signal;
  }

  try {
    const res = await apiFetch(path, {
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(fetchOptions.headers || {}),
      },
      ...fetchOptions,
      signal,
    });

    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new ApiError(failureMessage(path, res.status, body), res.status, body?.error?.code, false);
    }

    return res.json();
  } catch (err: any) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (err?.name === "TimeoutError" || (signal?.aborted && !callerSignal?.aborted)) {
      throw new ApiError(
        "That took too long, so I stopped waiting. Nothing you entered has been lost; try again.",
        408,
        "CLIENT_TIMEOUT",
        true
      );
    }
    throw new ApiError(OFFLINE_MESSAGE, 0, err?.name || "NETWORK_ERROR", false);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/* ── Auth ────────────────────────────────────────────── */

export interface AuthResponse {
  user_id: string;
  organization_id: string;
  email: string;
  organization_name: string;
}

export interface MeResponse {
  user_id: string;
  organization_id: string;
  email: string;
  name: string | null;
  role: string;
  /** Confirmed their account email. Until then Recruiter AI sends nothing to
   * candidates and publishes nothing for them. */
  email_verified: boolean;
  /** D30: Recruiter AI staff ("owner" | "operator"); null for every customer. */
  platform_role?: "owner" | "operator" | null;
}

export function register(data: {
  email: string;
  password: string;
  name?: string;
  organization_name: string;
  access_code?: string;
}): Promise<AuthResponse> {
  return request("/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export function login(data: {
  email: string;
  password: string;
}): Promise<AuthResponse> {
  return request("/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export function logout(): Promise<{ status: string }> {
  return request("/v1/auth/logout", { method: "POST" });
}

/** The signed-in user, or null. Uses /v1/auth/session, which answers 200 either
 * way, so a signed-out visitor never sees a failed request in the console. */
export async function me(): Promise<MeResponse | null> {
  try {
    const res = await request<{ authenticated: boolean; user: MeResponse | null }>("/v1/auth/session");
    return res.authenticated ? res.user : null;
  } catch (err: any) {
    if (err.status === 401) {
      return null;
    }
    throw err;
  }
}

/* ── Hiring Goals ────────────────────────────────────── */

export interface RequirementOut {
  id: string;
  stable_id: string;
  version: number;
  name: string;
  description: string;
  importance: string;
  type: string;
  evidence_needed: string | null;
  unknown_policy: string | null;
  adjacent_policy: string | null;
  function_hint: string | null;
  source: string;
  confirmation_state: string;
  /** Protected-characteristic warnings from the criteria linter (AI §6). */
  fairness_flags?: { characteristic: string; matched: string; suggestion: string }[];
}

export interface ClarificationOption {
  id: string;
  label: string;
}

export interface Clarification {
  id: string;
  question: string;
  reason: string;
  input_type: "single_select" | "multi_select";
  options: ClarificationOption[];
  allow_custom: boolean;
}

export interface RoleOut {
  id: string;
  function_label: string | null;
  function_confidence?: string;
  /** True once the function is read by the assistant or decided by the recruiter. Publishing needs it. */
  function_decided?: boolean;
  function_set_by?: "twin" | "recruiter" | null;
  /** The closed list of functions the assistant compares backgrounds against. */
  function_options?: string[];
  seniority: string | null;
  location: string | null;
  summary: string | null;
  structured: {
    active_clarifications?: Clarification[];
    /** What the recruiter said about the job itself (F-08, F-15). */
    job_facts?: { work_mode?: string; employment_type?: string; pay?: string };
    /** Which of those (and `location`) their newest message spoke to. */
    job_facts_said_now?: string[];
    [key: string]: any;
  };
}

export interface PublicJobOut {
  id: string;
  slug: string;
  public_title: string;
  public_description: string;
  location: string | null;
  work_mode: string | null;
  employment_type: string | null;
  /** As the recruiter wrote it, e.g. "£85,000–105,000 a year". */
  pay?: string | null;
  status: string;
  application_form: any[] | null;
  published_at: string | null;
  closed_at: string | null;
  updated_at?: string | null;
}

export interface HiringGoalMessageOut {
  id: string;
  role: string;
  content: string;
  created_at: string;
}

export interface HiringGoalOut {
  id: string;
  title: string;
  description_raw: string;
  status: string;
  target_hires: number;
  intent_version: number;
  requirements_version: number;
  policy_version: number;
  role: RoleOut | null;
  requirements: RequirementOut[];
  public_job: PublicJobOut | null;
  created_at?: string | null;
  updated_at?: string | null;
  /** How the role ended (B-02). Null while open, and for roles closed before this was asked. */
  close_outcome?: "filled" | "stopped" | null;
  close_reason?: string | null;
  closed_at?: string | null;
  hired?: NamedPerson[];
  /** B-14: who runs this role, and gets its emails. Null: everyone does. */
  owner?: { user_id: string; name: string } | null;
  /** No client here, though other roles in the workspace have one. */
  client_missing?: boolean;
  /** Who the role is for. `client_named`: candidates read the name, not "our client". */
  client_name?: string | null;
  client_named?: boolean;
}

export interface NamedPerson { application_id: string; name: string; pay?: Pay | null }

export function createHiringGoal(data: {
  title: string;
  description_raw: string;
  target_hires?: number;
}): Promise<HiringGoalOut> {
  return request("/v1/hiring-goals", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export function listHiringGoals(): Promise<HiringGoalOut[]> {
  return request("/v1/hiring-goals");
}

export function getHiringGoal(id: string): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${id}`);
}

export function getMessages(hiringGoalId: string): Promise<HiringGoalMessageOut[]> {
  return request(`/v1/hiring-goals/${hiringGoalId}/messages`);
}

export interface ClarificationAnswerInput {
  clarification_id: string;
  selected_options: string[];
  custom_value?: string;
}

export function chatWithAssistant(
  hiringGoalId: string, 
  data: { content?: string; clarification_answers?: ClarificationAnswerInput[] }
): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/chat`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export function confirmPublicJob(
  hiringGoalId: string,
  data?: {
    public_title?: string;
    public_description?: string;
    location?: string | null;
    work_mode?: string | null;
    employment_type?: string | null;
    pay?: string | null;
    application_form?: any[] | null;
  }
): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/public-job/confirm`, {
    method: "POST",
    body: data ? JSON.stringify(data) : undefined,
  });
}

export function generateEvaluationDraft(hiringGoalId: string): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/evaluation/generate`, {
    method: "POST",
  });
}

export function confirmEvaluation(hiringGoalId: string): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/evaluation/confirm`, {
    method: "POST",
  });
}

export interface PublicJobDraftResult {
  title: string;
  about_role: string;
  responsibilities: string[];
  qualifications: string[];
  skills: string[];
  nice_to_have: string[];
  application_form?: any[];
  company_context: string | null;
  why_this_role: string | null;
}

/** Write the description, or (with `current`) revise the recruiter's own draft. */
export function generatePublicJobDraft(id: string, current?: object): Promise<PublicJobDraftResult> {
  return request(`/v1/hiring-goals/${id}/public-job/generate`, {
    method: "POST",
    body: current ? JSON.stringify({ current }) : undefined,
  });
}

/** Keep the draft as the recruiter edits it. `leaving`: the page is closing, so let the request outlive it. */
export function savePublicJobDraft(id: string, job: object, leaving = false): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${id}/public-job/draft`, { method: "PUT", body: JSON.stringify(job), keepalive: leaving });
}

export function publishPublicJob(
  id: string,
  data?: {
    public_title?: string;
    public_description?: string;
    location?: string | null;
    work_mode?: string | null;
    employment_type?: string | null;
    pay?: string | null;
    application_form?: any[] | null;
  }
): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${id}/publish`, { 
    method: "POST",
    body: data ? JSON.stringify(data) : undefined,
  });
}

export function getPublicJobPreview(id: string): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${id}/public-job`);
}

export function editPublicJob(
  id: string,
  data: {
    public_title?: string;
    public_description?: string;
    location?: string | null;
    work_mode?: string | null;
    employment_type?: string | null;
    pay?: string | null;
    application_form?: any[] | null;
  }
): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${id}/public-job`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

/** What closing a role now would leave hanging (B-02). */
export interface CloseCheck {
  hired: NamedPerson[];
  loose_ends: { kind: string; label: string; people: NamedPerson[] }[];
}
export const getCloseCheck = (id: string) => request<CloseCheck>(`/v1/hiring-goals/${id}/close-check`);

export function closeHiringGoal(
  id: string, data: { outcome: "filled" | "stopped"; reason: string; acknowledge_loose_ends: boolean; draft_role_closed_emails?: boolean },
): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${id}/close`, { method: "POST", body: JSON.stringify(data) });
}

/** B-03: what a live role looks for. `stable_id` null means a new requirement. */
export interface CriterionIn { stable_id: string | null; name: string; description: string; importance: string }
export const editCriteria = (id: string, criteria: CriterionIn[], acknowledgeFairness = false) =>
  request<HiringGoalOut>(`/v1/hiring-goals/${id}/criteria`, {
    method: "PUT", body: JSON.stringify({ criteria, acknowledge_fairness_flags: acknowledgeFairness }),
  });

/** The same role again as a draft, ready to review and publish. No people are copied. */
export const copyRole = (id: string) => request<HiringGoalOut>(`/v1/hiring-goals/${id}/copy`, { method: "POST" });

/* ── Public Candidate Facing ───────────────────────────── */

export interface PublicJobView {
  slug: string;
  public_title: string;
  public_description: string;
  location: string | null;
  work_mode: string | null;
  employment_type: string | null;
  pay?: string | null;
  is_closed: boolean;
  application_form?: any[] | null;
  /** The employer, named to candidates (DPDP notice) and in link previews. */
  organization_name?: string | null;
  /** Where the job is: the client, "our client", or the workspace itself. */
  company_name?: string | null;
  /** Who hires for that client; null when the workspace hires for itself. */
  hiring_through?: string | null;
  /** D31: schema.org/JobPosting for Google for Jobs and Indeed; null once closed. */
  structured_data?: Record<string, unknown> | null;
}

export function getPublicJob(slug: string): Promise<PublicJobView> {
  return request(`/v1/public/jobs/${slug}`);
}

/** D35: whether an invitation link lets this person apply with the resume they sent before. */
export interface PublicInvitationView {
  resume_on_file: boolean;
  resume_file_name: string | null;
  resume_added_at: string | null;
}
export function getPublicInvitation(slug: string, token: string): Promise<PublicInvitationView> {
  return request(`/v1/public/jobs/${slug}/invitation/${encodeURIComponent(token)}`);
}

export function applyToPublicJob(
  slug: string,
  data: {
    name: string;
    email: string;
    phone?: string;
    linkedin_url?: string;
    answers?: Record<string, any>;
    /** Honeypot (G-13): hidden from people; only bots fill it. */
    website?: string;
    /** D31: the site that sent the applicant (the job link's `?src=`). */
    src?: string;
    /** D32: the invitation token from the job link's `?invite=`. */
    invite?: string;
  },
  /** Null only when applying through an invitation with the resume already on file (D35). */
  file: File | null
): Promise<{ message: string }> {
  const formData = new FormData();
  formData.append("name", data.name);
  formData.append("email", data.email);
  if (data.phone) formData.append("phone", data.phone);
  if (data.linkedin_url) formData.append("linkedin_url", data.linkedin_url);
  if (data.answers && Object.keys(data.answers).length > 0) {
    formData.append("answers", JSON.stringify(data.answers));
  }
  if (data.website) formData.append("website", data.website);
  if (data.src) formData.append("src", data.src);
  if (data.invite) formData.append("invite", data.invite);
  if (file) formData.append("resume", file);

  return apiFetch(`/v1/public/jobs/${slug}/apply`, {
    method: "POST",
    body: formData,
  }).then(async (res) => {
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      let message = body?.error?.message;
      if (!message) {
        if (typeof body?.detail === "string") {
          message = body.detail;
        } else if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
          message = body.detail[0].msg;
        } else {
          message = plainMessage(`/v1/public/jobs/${slug}/apply`, res.status);
        }
      }
      throw new Error(message);
    }
    return res.json();
  });
}

/* ── Candidates ──────────────────────────────────────── */

export function updateRequirements(
  id: string,
  requirements: any[]
): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${id}/requirements`, {
    method: "PUT",
    body: JSON.stringify({ requirements }),
  });
}

export interface CandidateCreatedResponse {
  candidate_id: string;
  application_id: string;
  eligibility_status: string;
}

export function addCandidate(
  hiringGoalId: string,
  data: { name?: string; email?: string }
): Promise<CandidateCreatedResponse> {
  return request(`/v1/hiring-goals/${hiringGoalId}/candidates`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** B-01: where a candidate is, who it waits on, and what is next. Decided by the server. */
export interface NextStep {
  phase:
    | "not_applied" | "new" | "shortlisted" | "interviewing" | "deciding" | "offer" | "hired"
    | "on_hold" | "not_progressing" | "offer_declined" | "withdrew";
  phase_label: string;
  who: "you" | "candidate" | "interviewer" | "twin" | "nobody";
  kind: string;
  label: string;
  /** What the recruiter would press; null unless it waits on them. */
  action: string | null;
  since: string | null;
  /** A client has just answered about them: first in "Needs you". */
  client_replied?: boolean;
}

/** The recruiter's standing decision, kept apart from the assistant's view (F-02). */
export interface StandingDecision {
  action: RecruiterAction;
  label: string;
  reason: string;
  at: string;
  by: string | null;
}

export interface StandingFields {
  twin_lane?: string | null;
  twin_judgment?: string | null;
  recruiter_decision?: StandingDecision | null;
  next_step?: NextStep | null;
}

export interface NextStepsOut {
  as_of: string;
  people: {
    application_id: string;
    hiring_goal_id: string;
    role_title: string;
    candidate_name: string | null;
    resume_filename: string | null;
    next_step: NextStep;
  }[];
  roles: {
    hiring_goal_id: string;
    title: string;
    status: string;
    candidates: number;
    needs_you: number;
    /** Marked not progressing, and no email has told them. */
    not_told: number;
    /** Résumés whose reading job is open right now ("Now:" on Home). */
    reading?: number;
    phases: Partial<Record<NextStep["phase"], number>>;
  }[];
}

export function getNextSteps(hiringGoalId?: string): Promise<NextStepsOut> {
  const qs = hiringGoalId ? `?hiring_goal_id=${encodeURIComponent(hiringGoalId)}` : "";
  return request(`/v1/next-steps${qs}`);
}

/** Pay and notice period, in the words used. null: nobody has stated it. */
export type PayField = "current_ctc" | "expected_ctc" | "notice_period";
export interface PayValue { text: string; source: "resume" | "spreadsheet" | "recruiter"; source_label: string; quote?: string | null }
/** mentioned: pay the resume states without saying whether it is current or expected. */
export type Pay = Record<PayField, PayValue | null> & { mentioned?: PayValue | null };
/** Say who someone is when their file didn't. Nothing is read or judged again. */
export const setCandidateName = (applicationId: string, name: string) =>
  request<{ name: string; changed: boolean }>(`/v1/applications/${applicationId}/name`, { method: "PUT", body: JSON.stringify({ name }) });

/** Correct a candidate's email, or add one. Sends nothing; unsent emails go back to draft. */
export const correctCandidateEmail = (applicationId: string, email: string) =>
  request<{ email: string; changed: boolean; redrafted: number }>(`/v1/applications/${applicationId}/email`, {
    method: "PUT", body: JSON.stringify({ email }),
  });

export const setPay = (applicationId: string, changed: Partial<Record<PayField, string>>) =>
  request<Pay>(`/v1/applications/${applicationId}/pay`, { method: "PUT", body: JSON.stringify(changed) });

export interface ApplicationOut extends StandingFields {
  candidate_id: string;
  application_id: string;
  hiring_goal_id: string;
  eligibility_status: string;
  stage: string;
  stage_label?: string | null;
  shortlisting_status?: string | null;
  shortlisting_label?: string | null;
  investigation_status?: string | null;
  waiting_for: string;
  current_lane?: string | null;
  name: string | null;
  email: string | null;
  phone?: string | null;
  linkedin_url?: string | null;
  custom_answers?: Record<string, any> | null;
  pay?: Pay | null;
  source: string;
  pii_cleared: boolean;
  created_at: string;
  sourcing_run_id?: string | null;
  source_platform?: string | null;
  external_profile_url?: string | null;
  processing_status?: string | null;
  processing_error?: string | null;
  /** How the newest resume was read ("success", "unreadable", ...). */
  resume_status?: string | null;
  resume_filename?: string | null;
  /** Other entries that look like this person. Never merged. */
  same_person?: SamePersonEntry[];
}
export interface SamePersonEntry {
  application_id: string; hiring_goal_id: string; name: string | null; role_title: string; same_role: boolean;
  matched_on: "email" | "phone"; standing: string;
  /** That entry is still in play (or was hired), so this address must not be told no. */
  going_on: boolean;
}

export function getApplication(id: string): Promise<ApplicationOut> {
  return request(`/v1/applications/${id}`);
}

export interface ResumeMetadataOut {
  has_resume: boolean;
  filename?: string | null;
  mime_type?: string | null;
  file_size?: number | null;
  content_sha256?: string | null;
  created_at?: string | null;
  preview_type?: "pdf" | "docx" | "text" | "unsupported" | "missing_file" | null;
  docx_html?: string | null;
  text_content?: string | null;
}

export function getApplicationResume(applicationId: string): Promise<ResumeMetadataOut> {
  return request(`/v1/applications/${applicationId}/resume`);
}

export function getResumeFileUrl(applicationId: string): string {
  return `${BASE}/v1/applications/${applicationId}/resume/file`;
}

export function getResumeDownloadUrl(applicationId: string): string {
  return `${BASE}/v1/applications/${applicationId}/resume/file?download=true`;
}

export async function fetchResumeBlob(applicationId: string): Promise<Blob> {
  const res = await apiFetch(`/v1/applications/${applicationId}/resume/file`, {
    credentials: "include",
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const message = failureMessage(`/v1/applications/${applicationId}/resume/file`, res.status, body);
    throw new Error(message);
  }
  return res.blob();
}

export interface CriterionAssessmentOut {
  characteristic_id?: string | null;
  name: string;
  assessment: string;
  is_core: boolean;
}

export interface CandidateBrief {
  name: string | null;
  function: string | null;
  email?: string | null;
  source?: string | null;
  phone?: string | null;
  linkedin_url?: string | null;
  custom_answers?: Record<string, any> | null;
  profile?: Record<string, any> | null;
  pay?: Pay | null;
}

export interface ApplicationListOut extends StandingFields {
  application_id: string;
  hiring_goal_id?: string;
  candidate: CandidateBrief;
  stage: string;
  stage_label?: string | null;
  shortlisting_status?: string | null;
  shortlisting_label?: string | null;
  investigation_status?: string | null;
  judgment: string | null;
  lane?: string | null;
  eligibility: string;
  attention: boolean;
  explanation: string | null;
  created_at: string;
  updated_at: string;
  criteria?: CriterionAssessmentOut[];
  sourcing_run_id?: string | null;
  source_platform?: string | null;
  external_profile_url?: string | null;
  processing_status?: string | null;
  processing_error?: string | null;
  /** Why the recruiter is needed (newest open attention item). */
  attention_kind?: string | null;
  attention_title?: string | null;
  /** How the resume was read ("success", "unreadable", ...) and the uploaded file name. */
  resume_status?: string | null;
  resume_filename?: string | null;
  /** D32: for people held as "Not yet applied": "not_invited" or the invitation's delivery state. */
  invitation_state?: string | null;
}

export function listApplications(
  hiringGoalId: string,
  params?: {
    sourcing_run_id?: string;
    source_platform?: string;
    processing_status?: string;
    /** Also the phone number written on each resume, for the download. */
    phones?: boolean;
  },
  options?: RequestInit
): Promise<ApplicationListOut[]> {
  const query = new URLSearchParams();
  if (params?.sourcing_run_id) query.set("sourcing_run_id", params.sourcing_run_id);
  if (params?.source_platform) query.set("source_platform", params.source_platform);
  if (params?.processing_status) query.set("processing_status", params.processing_status);
  if (params?.phones) query.set("phones", "true");
  const qs = query.toString();
  return request(`/v1/hiring-goals/${hiringGoalId}/applications${qs ? `?${qs}` : ""}`, options);
}

export function getCandidate(
  id: string
): Promise<{
  id: string;
  name: string | null;
  email: string | null;
  source: string;
  pii_cleared: boolean;
}> {
  return request(`/v1/candidates/${id}`);
}

/* ── Health ───────────────────────────────────────────── */

export function health(): Promise<{ status: string }> {
  return request("/livez");
}

export function uploadResume(applicationId: string, file: File): Promise<{ application_id: string, processing_job_id: string, status: string, already_here?: boolean }> {
  const formData = new FormData();
  formData.append("file", file);
  
  return apiFetch(`/v1/applications/${applicationId}/resume`, {
    method: "POST",
    credentials: "include",
    body: formData,
  }).then(async (res) => {
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new ApiError(failureMessage(`/v1/applications/${applicationId}/resume`, res.status, body), res.status, body?.error?.code);
    }
    return res.json();
  });
}

export interface BulkUploadRejection {
  filename: string;
  code: string;
  message: string;
}

/** The API's own per-resume limit (apps/api infra/uploads.py MAX_RESUME_BYTES). */
export const MAX_RESUME_BYTES = 10 * 1024 * 1024;
/** Requests to /api are proxied and the proxy buffers a bounded body, so a
 * bulk upload is sent in batches that each stay well under it. */
export const BULK_BATCH_BYTES = 8 * 1024 * 1024;

/** The API's own per-request limit (apps/api infra/uploads.py MAX_BULK_FILES). */
export const BULK_BATCH_FILES = 200;

/** Group files into batches no larger than `limit` bytes (a single file larger
 * than `limit` but within MAX_RESUME_BYTES travels alone) and no more than
 * BULK_BATCH_FILES files. Order is preserved. */
export function batchFiles(files: File[], limit: number = BULK_BATCH_BYTES): File[][] {
  const batches: File[][] = [];
  let current: File[] = [];
  let size = 0;
  for (const f of files) {
    if (current.length && (size + f.size > limit || current.length === BULK_BATCH_FILES)) {
      batches.push(current);
      current = [];
      size = 0;
    }
    current.push(f);
    size += f.size;
  }
  if (current.length) batches.push(current);
  return batches;
}

/** The exact file is already on this role. The name is null until it has been read. */
export interface BulkUploadDuplicate {
  filename: string;
  candidate_name: string | null;
}

export async function uploadResumesBulk(
  hiringGoalId: string,
  files: FileList | File[],
  onProgress?: (sent: number, total: number) => void,
): Promise<{ job_ids: string[]; rejected?: BulkUploadRejection[]; duplicates?: BulkUploadDuplicate[] }> {
  const all = Array.from(files);
  const rejected: BulkUploadRejection[] = [];
  const duplicates: BulkUploadDuplicate[] = [];
  const accepted: File[] = [];
  for (const f of all) {
    if (f.size > MAX_RESUME_BYTES) {
      rejected.push({ filename: f.name, code: "file_too_large", message: "Resume must be 10 MB or smaller." });
    } else {
      accepted.push(f);
    }
  }
  const jobIds: string[] = [];
  let sent = 0;
  for (const batch of batchFiles(accepted)) {
    const formData = new FormData();
    for (const f of batch) formData.append("files", f);
    const res = await apiFetch(`/v1/hiring-goals/${hiringGoalId}/bulk-resume`, {
      method: "POST",
      credentials: "include",
      body: formData,
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      const message = failureMessage(`/v1/hiring-goals/${hiringGoalId}/bulk-resume`, res.status, body);
      if (jobIds.length === 0 && sent === 0) throw new Error(message);
      // Earlier batches are already being read; report the rest as not uploaded.
      for (const f of batch) rejected.push({ filename: f.name, code: "upload_failed", message });
      sent += batch.length;
      onProgress?.(sent, accepted.length);
      continue;
    }
    const body = (await res.json()) as { job_ids: string[]; rejected?: BulkUploadRejection[]; duplicates?: BulkUploadDuplicate[] };
    jobIds.push(...body.job_ids);
    rejected.push(...(body.rejected ?? []));
    duplicates.push(...(body.duplicates ?? []));
    sent += batch.length;
    onProgress?.(sent, accepted.length);
  }
  return { job_ids: jobIds, rejected, duplicates };
}

/* ── CSV import (S4) ─────────────────────────────────── */

export interface CsvPreviewOut {
  headers: string[];
  suggested_mapping: Record<string, string>;
  fields: { key: string; label: string }[];
  sample: Record<string, string>[];
  row_count: number;
  truncated: boolean;
  max_rows: number;
  /** D31: which export this looks like, e.g. "a Naukri Resdex export". */
  detected_source?: string | null;
  detected_source_label?: string | null;
}

export interface CsvImportOut {
  imported: number;
  already_on_role: number;
  reading: number;
  errors: { row: number; reason: string }[];
  /** Added, or already here, with something worth saying. */
  notes?: { row: number; reason: string }[];
  truncated: boolean;
}

async function postCsv<T>(url: string, file: File, extra: Record<string, string> = {}): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  for (const [k, v] of Object.entries(extra)) form.append(k, v);
  const res = await apiFetch(url, { method: "POST", credentials: "include", body: form });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(failureMessage(url, res.status, body), res.status, body?.error?.code);
  return body as T;
}

/** Read a spreadsheet's columns and a few rows. Nothing is saved. */
export function previewCandidateCsv(hiringGoalId: string, file: File): Promise<CsvPreviewOut> {
  return postCsv(`/v1/hiring-goals/${hiringGoalId}/candidates/csv/preview`, file);
}

/** Add every valid row to the role; bad rows come back with their row number and reason. */
export function importCandidateCsv(hiringGoalId: string, file: File, mapping: Record<string, string>): Promise<CsvImportOut> {
  return postCsv(`/v1/hiring-goals/${hiringGoalId}/candidates/csv/import`, file, { mapping: JSON.stringify(mapping) });
}

export function getJudgment(applicationId: string): Promise<any> {
  return request(`/v1/applications/${applicationId}/judgment`);
}

export function getTimeline(applicationId: string): Promise<any[]> {
  return request(`/v1/applications/${applicationId}/timeline`);
}

export function getEvidence(applicationId: string): Promise<any[]> {
  return request(`/v1/applications/${applicationId}/evidence`);
}

export interface InvestigationFinding {
  requirement_id: string | null;
  requirement_name: string | null;
  source_type: string;
  verbatim_text: string;
  proposed_state: string;
  verified: boolean;
  is_candidate_claim: boolean;
}

export interface InvestigationReportOut {
  application_id: string;
  investigation_id: string | null;
  status: string;
  purpose: string | null;
  turns: Array<{ question: string; response: string; answered_at?: string }>;
  findings: InvestigationFinding[];
  unresolved_uncertainties: string[];
  recruiter_attention_needed: boolean;
  summary: string;
}

export function getInvestigationReport(applicationId: string): Promise<InvestigationReportOut> {
  return request(`/v1/applications/${applicationId}/investigation-report`);
}

/* ── Recruiter control (G-05) ─────────────────────────── */

export type RecruiterAction =
  | "advance" | "hold" | "reject"
  // B-02: what happened after the interviews.
  | "offer_made" | "offer_accepted" | "offer_declined" | "withdrew" | "hired";

export interface DecisionOut {
  id: string;
  by: "twin" | "recruiter";
  by_user_id: string | null;
  action: RecruiterAction | null;
  decision_type: string;
  lane: string;
  reason: string;
  created_at: string;
  is_current: boolean;
  undoable: boolean;
  is_undo_restore: boolean;
}

export function listDecisions(applicationId: string): Promise<DecisionOut[]> {
  return request(`/v1/applications/${applicationId}/decisions`);
}

export function recordDecision(
  applicationId: string,
  body: { action: RecruiterAction; reason: string; missed?: { requirement_id?: string | null; note: string }[] },
): Promise<DecisionOut & { notice?: string | null }> {
  return request(`/v1/applications/${applicationId}/decisions`, { method: "POST", body: JSON.stringify(body) });
}

export function undoDecision(applicationId: string, decisionId: string): Promise<{ message: string; notice?: string | null }> {
  return request(`/v1/applications/${applicationId}/decisions/${decisionId}/undo`, { method: "POST" });
}

export interface AttentionOut {
  id: string;
  kind: string;
  title: string;
  description: string | null;
  application_id: string;
  hiring_goal_id: string;
  role_title: string;
  candidate_name: string | null;
  /** Identifies a person whose name could not be read from the resume. */
  resume_filename?: string | null;
  created_at: string | null;
  resolvable_here: boolean;
}

export function listAttention(hiringGoalId?: string): Promise<AttentionOut[]> {
  const qs = hiringGoalId ? `?hiring_goal_id=${encodeURIComponent(hiringGoalId)}` : "";
  return request(`/v1/attention${qs}`);
}

export function resolveAttention(itemId: string, note: string): Promise<{ id: string; status: string }> {
  return request(`/v1/attention/${itemId}/resolve`, { method: "POST", body: JSON.stringify({ note }) });
}

/* ── Search Room confirmed actions (G-17) ─────────────── */

export function executeAssistantAction(
  hiringGoalId: string,
  body: {
    candidate_id: string; application_id: string; action_type: string; action_payload: Record<string, unknown>;
    message_id?: string; block_index?: number;
  },
): Promise<{ status: string; decision?: DecisionOut; already?: boolean }> {
  return request(`/v1/hiring-goals/${hiringGoalId}/search-room/twin/actions/execute`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function dismissAssistantAction(hiringGoalId: string, messageId: string, blockIndex: number): Promise<{ status: string }> {
  return request(`/v1/hiring-goals/${hiringGoalId}/search-room/twin/actions/dismiss`, {
    method: "POST",
    body: JSON.stringify({ message_id: messageId, block_index: blockIndex }),
  });
}

/* ── Stale assessments (G-28) ─────────────────────────── */

/** Decide the role's function (one of `function_options`, or null for "no single function"). */
export function setRoleFunction(hiringGoalId: string, functionLabel: string | null): Promise<HiringGoalOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/function`, {
    method: "PUT",
    body: JSON.stringify({ function_label: functionLabel }),
  });
}

export function getReEvaluationSummary(
  hiringGoalId: string,
): Promise<{ current_requirements_version: number; stale_count: number; application_ids: string[] }> {
  return request(`/v1/hiring-goals/${hiringGoalId}/re-evaluation`);
}

export function startReEvaluation(
  hiringGoalId: string,
): Promise<{ queued: number; skipped: { application_id: string; reason: string }[] }> {
  return request(`/v1/hiring-goals/${hiringGoalId}/re-evaluation`, { method: "POST" });
}

/* ── Rediscovery (S1, D19) ───────────────────────────── */

export interface RediscoveryMatch {
  requirement_id: string;
  requirement_name: string;
  importance: string;
  term: string;
  quote: string;
}

export interface RediscoveryPerson {
  candidate_id: string;
  name: string | null;
  resume_date: string;
  matches: RediscoveryMatch[];
  other_searches: { hiring_goal_id: string; title: string; lane: string | null }[];
}

export interface RediscoveryPreview {
  run_id: string;
  terms: { requirement_id: string; requirement_name: string; importance: string; terms: string[] }[];
  people: RediscoveryPerson[];
  unreadable_count: number;
  max_add: number;
}

export interface RediscoveryAddResult {
  run_id: string;
  added: { candidate_id: string; application_id: string }[];
  skipped: { candidate_id: string; reason: string }[];
  replay: boolean;
}

export function previewRediscovery(hiringGoalId: string): Promise<RediscoveryPreview> {
  return request(`/v1/hiring-goals/${hiringGoalId}/sourcing/rediscovery/preview`, {
    method: "POST",
    timeoutMs: 60000,
  });
}

export function addRediscovered(
  hiringGoalId: string,
  runId: string,
  candidateIds: string[],
): Promise<RediscoveryAddResult> {
  return request(`/v1/hiring-goals/${hiringGoalId}/sourcing/rediscovery/${runId}/add`, {
    method: "POST",
    body: JSON.stringify({ candidate_ids: candidateIds }),
  });
}

/* ── Screening approval (T4, G-04) ───────────────────── */

export type ScreeningDeliveryState =
  | "awaiting_approval"
  | "queued"
  | "approved_not_sent"
  | "sending"
  | "unconfirmed"
  | "sent"
  | "not_sent"
  | "bounced"
  | "declined"
  | "legacy";

export interface ScreeningCommunicationOut {
  communication_id: string;
  investigation_id: string;
  status: string;
  delivery_state: ScreeningDeliveryState;
  candidate_name: string | null;
  recipient_email: string | null;
  role_title: string | null;
  question_id: string | null;
  question: string | null;
  email_subject?: string | null;
  email_body?: string | null;
  /** The same email as it will look, header and footer included. */
  email_html?: string | null;
  requirement_name: string | null;
  reason: string | null;
  error_detail: string | null;
  approved_by_user_id: string | null;
  approved_at: string | null;
  approved_recipient_email: string | null;
  declined_by_user_id: string | null;
  declined_at: string | null;
  sent_at: string | null;
}

export interface ScreeningActionOut {
  communication_id: string;
  status: string;
  queued: boolean | null;
  message: string;
}

function screeningPath(applicationId: string, communicationId?: string): string {
  const base = `/v1/applications/${applicationId}/screening-communications`;
  return communicationId ? `${base}/${communicationId}` : base;
}

export function listScreeningCommunications(applicationId: string): Promise<ScreeningCommunicationOut[]> {
  return request(screeningPath(applicationId));
}

/** Approves exactly the recipient and question the recruiter was shown. */
export function approveScreeningCommunication(
  applicationId: string,
  communicationId: string,
  shown: { recipient_email: string; question_id: string },
): Promise<ScreeningActionOut> {
  return request(`${screeningPath(applicationId, communicationId)}/approve`, {
    method: "POST",
    body: JSON.stringify(shown),
  });
}

export function retryScreeningCommunication(applicationId: string, communicationId: string): Promise<ScreeningActionOut> {
  return request(`${screeningPath(applicationId, communicationId)}/send`, { method: "POST" });
}

export function declineScreeningCommunication(applicationId: string, communicationId: string): Promise<ScreeningActionOut> {
  return request(`${screeningPath(applicationId, communicationId)}/decline`, { method: "POST" });
}

export function confirmScreeningDelivery(
  applicationId: string,
  communicationId: string,
  outcome: "sent" | "not_sent",
): Promise<ScreeningActionOut> {
  return request(`${screeningPath(applicationId, communicationId)}/delivery-confirmation`, {
    method: "POST",
    body: JSON.stringify({ outcome }),
  });
}

export function getProcessingJob(jobId: string): Promise<{
  id: string;
  status: string;
  current_stage: string;
  attempts: number;
  application_id: string;
}> {
  return request(`/v1/processing-jobs/${jobId}`);
}

/* ── Ideal Candidate ─────────────────────────────────── */

export interface CharacteristicOut {
  id: string;
  stable_id: string;
  name: string;
  description: string;
  importance: string;
  why_it_matters: string | null;
  source: string;
}

export interface IdealCandidateOut {
  id: string;
  version: number;
  status: string;
  narrative: string | null;
  characteristics: CharacteristicOut[];
}

export function getIdealCandidate(hiringGoalId: string): Promise<IdealCandidateOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/ideal-candidate`);
}

export function generateIdealCandidateDraft(hiringGoalId: string): Promise<IdealCandidateOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/ideal-candidate/draft`, {
    method: "POST",
    timeoutMs: 60000,
  });
}

export function addCharacteristic(
  hiringGoalId: string,
  data: {
    name: string;
    description?: string;
    importance?: string;
    why_it_matters?: string | null;
  }
): Promise<CharacteristicOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/ideal-candidate/characteristics`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export function deleteCharacteristic(
  hiringGoalId: string,
  stableId: string
): Promise<{ status: string }> {
  return request(`/v1/hiring-goals/${hiringGoalId}/ideal-candidate/characteristics/${stableId}`, {
    method: "DELETE",
  });
}

export function editCharacteristic(
  hiringGoalId: string,
  stableId: string,
  data: {
    name?: string;
    description?: string;
    importance?: string;
  }
): Promise<CharacteristicOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/ideal-candidate/characteristics/${stableId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

/** Error code returned when a criterion mentions a protected characteristic (AI §6). */
export const FAIRNESS_REVIEW_REQUIRED = "fairness_review_required";

export function confirmIdealCandidate(
  hiringGoalId: string,
  acknowledgeFairnessFlags = false
): Promise<{ status: string }> {
  return request(`/v1/hiring-goals/${hiringGoalId}/ideal-candidate/confirm`, {
    method: "POST",
    body: JSON.stringify({ acknowledge_fairness_flags: acknowledgeFairnessFlags }),
  });
}

/* ── Settings ────────────────────────────────────────── */

export interface ProfileOut {
  id: string;
  email: string;
  name: string | null;
  role: string;
  organization_id: string;
  created_at: string;
}

export interface OrganizationMemberOut {
  user_id: string;
  name: string | null;
  email: string;
  role: string;
  joined_at: string;
}

export interface OrganizationOut {
  id: string;
  name: string;
  created_at: string;
  current_user_role: string;
  members: OrganizationMemberOut[];
}

export interface NotificationPreferences {
  email_candidate_applied: boolean;
  email_promising_candidate: boolean;
  email_attention_required: boolean;
  email_weekly_summary: boolean;
}

export interface UiPreferences {
  theme: "system" | "light" | "dark";
  default_landing_page: "/" | "/hiring" | "/candidates";
  candidate_display_mode: "comfortable" | "compact";
  evidence_auto_expand: boolean;
}

export interface SessionInfoOut {
  session_id: string;
  created_at: string;
  expires_at: string;
  auth_type: string;
  is_current: boolean;
}

export interface IntegrationProviderOut {
  id: string;
  name: string;
  status: string;
  status_label: string;
  category: string;
  description: string;
  capabilities: string[];
  connected: boolean;
  last_sync: string | null;
}

export interface IntegrationsCatalogOut {
  active_intake_channels: Array<{
    channel: string;
    status: string;
    description: string;
  }>;
  ats_providers: IntegrationProviderOut[];
}

export function getProfile(): Promise<ProfileOut> {
  return request("/v1/settings/profile");
}

export function updateProfile(data: { name: string }): Promise<ProfileOut> {
  return request("/v1/settings/profile", {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

export function getOrganization(): Promise<OrganizationOut> {
  return request("/v1/settings/organization");
}

export function updateOrganization(data: { name: string }): Promise<OrganizationOut> {
  return request("/v1/settings/organization", {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

// ── Team (G-16) ─────────────────────────────────────────────────────

export type TeamRole = "admin" | "recruiter";

export interface TeamInvitation {
  id: string;
  email: string;
  role: TeamRole;
  created_at: string;
  expires_at: string;
  expired: boolean;
  /** Only present in the response that created the invitation. */
  invite_url?: string;
}

export function listInvitations(): Promise<TeamInvitation[]> {
  return request("/v1/team/invitations");
}

export function createInvitation(data: { email: string; role: TeamRole }): Promise<TeamInvitation> {
  return request("/v1/team/invitations", { method: "POST", body: JSON.stringify(data) });
}

export function revokeInvitation(id: string): Promise<{ id: string; status: string }> {
  return request(`/v1/team/invitations/${id}`, { method: "DELETE" });
}

export function changeMemberRole(userId: string, role: TeamRole): Promise<{ user_id: string; role: TeamRole }> {
  return request(`/v1/team/members/${userId}`, { method: "PATCH", body: JSON.stringify({ role }) });
}

export function removeMember(userId: string): Promise<{ user_id: string; status: string }> {
  return request(`/v1/team/members/${userId}`, { method: "DELETE" });
}

/** Ask for a reset link by email. Always the same answer, whether or not the account exists. */
/** Whether a new workspace can be created here (pilot access). */
export interface RegistrationStatus {
  mode: "open" | "invite_only" | "closed";
  accepts_code: boolean;
}

export function registrationStatus(): Promise<RegistrationStatus> {
  return request(`/v1/auth/registration`);
}

export function resendEmailVerification(): Promise<{ email_verified: boolean; message: string }> {
  return request(`/v1/auth/verify-email/resend`, { method: "POST" });
}

export function verifyEmail(token: string): Promise<{ email_verified: boolean; email: string }> {
  return request(`/v1/auth/verify-email/${encodeURIComponent(token)}`, { method: "POST" });
}

/** "Report a problem": stored, and emailed to the Recruiter AI team. */
export function reportProblem(message: string, pagePath?: string): Promise<{ id: string; message: string }> {
  return request(`/v1/feedback`, {
    method: "POST",
    body: JSON.stringify({ message, page_path: pagePath }),
  });
}

export function requestPasswordReset(email: string): Promise<{ message: string }> {
  return request(`/v1/auth/password-reset`, { method: "POST", body: JSON.stringify({ email }) });
}

export function viewPasswordReset(token: string): Promise<{ email: string }> {
  return request(`/v1/auth/password-reset/${encodeURIComponent(token)}`);
}

export function completePasswordReset(token: string, password: string): Promise<{ message: string; email: string }> {
  return request(`/v1/auth/password-reset/${encodeURIComponent(token)}`, {
    method: "POST",
    body: JSON.stringify({ password }),
  });
}

/** Admin only: a single-use, 24-hour link to give a locked-out teammate. */
export function issuePasswordReset(userId: string): Promise<{ user_id: string; reset_url: string; expires_at: string }> {
  return request(`/v1/team/members/${encodeURIComponent(userId)}/password-reset`, { method: "POST" });
}

export function viewInvitation(token: string): Promise<{ organization_name: string; email: string; role: TeamRole }> {
  return request(`/v1/invitations/${encodeURIComponent(token)}`);
}

export function acceptInvitation(
  token: string,
  data: { name: string; password: string }
): Promise<{ user_id: string; organization_id: string; organization_name: string; role: TeamRole }> {
  return request(`/v1/invitations/${encodeURIComponent(token)}/accept`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export function getNotificationPreferences(): Promise<NotificationPreferences> {
  return request("/v1/settings/notifications");
}

export function updateNotificationPreferences(
  data: NotificationPreferences
): Promise<NotificationPreferences> {
  return request("/v1/settings/notifications", {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export function getUiPreferences(): Promise<UiPreferences> {
  return request("/v1/settings/preferences");
}

export function updateUiPreferences(data: UiPreferences): Promise<UiPreferences> {
  return request("/v1/settings/preferences", {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export function getSessionInfo(): Promise<SessionInfoOut> {
  return request("/v1/settings/security/session");
}

export function changePassword(data: {
  current_password: string;
  new_password: string;
}): Promise<{ status: string; message: string }> {
  return request("/v1/settings/security/change-password", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export interface JobFeedOut {
  enabled: boolean;
  feed_url: string | null;
  linkedin_company_id: string | null;
  published_jobs: number;
}

export function getJobFeed(): Promise<JobFeedOut> {
  return request("/v1/settings/job-feed");
}

/** Admin only. `rotate` issues a new URL and stops the old one. */
export function updateJobFeed(data: { enabled: boolean; linkedin_company_id?: string | null; rotate?: boolean }): Promise<JobFeedOut> {
  return request("/v1/settings/job-feed", { method: "PUT", body: JSON.stringify(data) });
}

export function getIntegrationsCatalog(): Promise<IntegrationsCatalogOut> {
  return request("/v1/settings/integrations");
}

/* ── Sourcing API ─────────────────────────────────────── */

export interface SourcingQueryItemOut {
  platform: string;
  platform_name: string;
  query_string: string;
  boolean_expression: string;
  target_url: string;
  search_tips: string[];
  capabilities: string[];
}

export interface SourcingPlanOut {
  id: string;
  hiring_goal_id: string;
  role_title: string;
  target_count: number;
  sources: string[];
  queries: SourcingQueryItemOut[];
  instructions: string[];
}

export interface SourcingRunOut {
  id: string;
  hiring_goal_id: string;
  organization_id: string;
  status: string;
  sources: string[];
  target_count: number;
  imported_count: number;
  completed_evaluations: number;
  created_at: string;
  updated_at: string;
}

export interface SourcingCandidateDetailOut {
  candidate_id: string;
  application_id: string;
  candidate_name?: string | null;
  source_platform: string;
  external_profile_url?: string | null;
  processing_status: string;
  stage: string;
  stage_label?: string | null;
  decision_type?: string | null;
  lane?: string | null;
  error_message?: string | null;
  imported_at: string;
}

export interface SourcingRunDetailOut extends SourcingRunOut {
  processing_count: number;
  failed_count: number;
  candidate_details: SourcingCandidateDetailOut[];
}

export function getSourcingPlan(
  hiringGoalId: string,
  data: { sources?: string[]; target_count?: number } = {},
): Promise<SourcingPlanOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/sourcing/plan`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export function listSourcingRuns(hiringGoalId: string): Promise<SourcingRunOut[]> {
  return request(`/v1/hiring-goals/${hiringGoalId}/sourcing/runs`);
}

export function createSourcingRun(
  hiringGoalId: string,
  data: { sources: string[]; target_count?: number }
): Promise<SourcingRunOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/sourcing/runs`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export function getSourcingRun(
  hiringGoalId: string,
  runId: string,
  options?: RequestInit
): Promise<SourcingRunDetailOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/sourcing/runs/${runId}`, options);
}

export function updateSourcingRunStatus(
  hiringGoalId: string,
  runId: string,
  status: string
): Promise<SourcingRunOut> {
  return request(`/v1/hiring-goals/${hiringGoalId}/sourcing/runs/${runId}/status`, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}

export function retryApplicationProcessing(
  hiringGoalId: string,
  applicationId: string
): Promise<{ status: string; job_id: string; retry_count: number; application_id: string }> {
  return request(`/v1/hiring-goals/${hiringGoalId}/applications/${applicationId}/retry-processing`, {
    method: "POST",
  });
}



// ── D26: the candidate journey after shortlisting ───────────────────────────
// Rejection emails, interview scheduling, interview feedback and notes. A
// message reaches a candidate only after approveMessages() names its exact
// recipient and content hash.

export type MessageKind =
  | "rejection" | "interview_invitation" | "interview_cancellation" | "general" | "apply_invitation"
  | "interview_confirmation" | "interview_reminder" | "acknowledgement" | "role_closed";
export type MessageDeliveryState =
  | "draft" | "scheduled" | "queued" | "approved_not_sent" | "sending" | "unconfirmed" | "sent" | "not_sent" | "bounced" | "cancelled";

export interface CandidateMessageOut {
  id: string;
  application_id: string;
  hiring_goal_id: string;
  interview_id: string | null;
  kind: MessageKind;
  status: string;
  delivery_state: MessageDeliveryState;
  candidate_name: string | null;
  recipient_email: string | null;
  reply_to: string | null;
  from_label?: string | null;
  subject: string;
  body: string;
  fixed_block: string;
  content_hash: string;
  approved_by: string | null;
  approved_at: string | null;
  sent_at: string | null;
  error_detail: string | null;
  created_at: string | null;
  /** B-06: when an approved reminder goes out. */
  send_at?: string | null;
  can_edit: boolean;
  can_approve: boolean;
  can_cancel: boolean;
  can_retry: boolean;
  can_confirm_delivery: boolean;
}

export interface ApprovalItem {
  message_id: string;
  recipient_email: string;
  content_hash: string;
}

export const listMessages = (applicationId: string) =>
  request<CandidateMessageOut[]>(`/v1/applications/${applicationId}/messages`);
export const draftRejection = (applicationId: string) =>
  request<CandidateMessageOut>(`/v1/applications/${applicationId}/messages/rejection`, { method: "POST" });
export const editMessage = (messageId: string, data: { subject: string; body: string }) =>
  request<CandidateMessageOut>(`/v1/messages/${messageId}`, { method: "PATCH", body: JSON.stringify(data) });
export const approveMessages = (items: ApprovalItem[]) =>
  request<{ approved: number; queued: number; batch_id: string | null; messages: CandidateMessageOut[] }>(
    `/v1/messages/approve`, { method: "POST", body: JSON.stringify({ items }) });
/** D32: the invitation to apply, for someone held as "Not yet applied". */
export interface InvitationView {
  held: boolean;
  /** Where they were found: a LinkedIn/Naukri page, or an earlier application here ("People you know"). */
  found_via?: "profile_page" | "earlier_application";
  can_invite: boolean;
  reason: string | null;
  recipient_email: string | null;
  from_label: string;
  reply_to: string;
  message: CandidateMessageOut | null;
  preview: { subject: string; body: string; fixed_block: string } | null;
}
export const getInvitation = (applicationId: string) =>
  request<InvitationView>(`/v1/applications/${applicationId}/invitation`);
/** Drafts (or updates the draft of) the invitation. Sends nothing. */
export const draftInvitation = (applicationId: string, data: { email?: string; subject?: string; body?: string }) =>
  request<CandidateMessageOut>(`/v1/applications/${applicationId}/invitation`, {
    method: "POST", body: JSON.stringify(data) });
/** D35: drafts invitations for several held people at once. Sends nothing; approve the drafts to send. */
export interface InvitationDraftSkip {
  application_id: string;
  reason: string;
  /** True when the only thing missing is their email address. */
  needs_email: boolean;
}
export const draftInvitations = (hiringGoalId: string, applicationIds: string[]) =>
  request<{ drafts: CandidateMessageOut[]; skipped: InvitationDraftSkip[] }>(
    `/v1/hiring-goals/${hiringGoalId}/invitations/drafts`, { method: "POST", body: JSON.stringify({ application_ids: applicationIds }) });
export const retryMessage = (messageId: string) =>
  request<CandidateMessageOut>(`/v1/messages/${messageId}/send`, { method: "POST" });
export const cancelMessage = (messageId: string) =>
  request<CandidateMessageOut>(`/v1/messages/${messageId}/cancel`, { method: "POST" });
export const confirmMessageDelivery = (messageId: string, outcome: "sent" | "not_sent") =>
  request<CandidateMessageOut>(`/v1/messages/${messageId}/delivery-confirmation`, {
    method: "POST", body: JSON.stringify({ outcome }) });

export interface RejectionPerson {
  application_id: string;
  candidate_name: string | null;
  email: string | null;
  decided_at: string | null;
  reason: string;
  /** The role closed before anyone decided on them. They were not rejected. */
  role_closed?: boolean;
  message: CandidateMessageOut | null;
}
export const rejectionOverview = (hiringGoalId: string) =>
  request<{ hiring_goal_id: string; people: RejectionPerson[] }>(`/v1/hiring-goals/${hiringGoalId}/rejections`);
export const draftRejections = (hiringGoalId: string, applicationIds: string[]) =>
  request<{ drafts: CandidateMessageOut[]; skipped: { application_id: string; reason: string }[] }>(
    `/v1/hiring-goals/${hiringGoalId}/rejections/drafts`, { method: "POST", body: JSON.stringify({ application_ids: applicationIds }) });

export type InterviewStatus = "draft" | "proposed" | "confirmed" | "completed" | "cancelled" | "rescheduled";
export interface InterviewSlot { start: string; label: string }
export interface InterviewOut {
  id: string;
  application_id: string;
  previous_interview_id: string | null;
  status: InterviewStatus;
  interview_type: string;
  interviewer_name: string;
  interviewer_email: string | null;
  interviewer_user_id: string | null;
  /** B-17: others interviewing in the same conversation. */
  panel?: Panelist[];
  /** Everyone on it, as one phrase: "Harper, Dev and Mina". */
  with_whom?: string;
  plan_step?: string | null;
  confirmation_state?: MessageDeliveryState | null;
  reminder_state?: MessageDeliveryState | null;
  duration_minutes: number;
  timezone: string;
  location: string | null;
  meeting_url: string | null;
  slots: InterviewSlot[];
  confirmed_start: string | null;
  confirmed_label: string | null;
  confirmed_via: "candidate" | "recruiter" | null;
  candidate_note: string | null;
  status_reason: string | null;
  is_upcoming: boolean;
  invitation_message_id: string | null;
  invitation_state: MessageDeliveryState | null;
  cancellation_message_id: string | null;
  cancellation_state: MessageDeliveryState | null;
  can_confirm: boolean;
  can_complete: boolean;
  can_cancel: boolean;
  can_reschedule: boolean;
  /** A draft whose emails nobody has approved yet. */
  can_correct?: boolean;
  /** D28: where this interview stands on the interviewer's calendar. */
  calendar_state: CalendarSyncState;
  calendar_provider_label: string | null;
  calendar_detail: string | null;
  /** B-04: Recruiter AI emails the interviewer for feedback when the interview ends. */
  auto_feedback_request?: boolean;
  created_at: string | null;
}
export interface Panelist { user_id?: string | null; name: string | null; email?: string | null }
export interface InterviewIn {
  interview_type: string;
  interviewer_user_id?: string | null;
  interviewer_name?: string | null;
  interviewer_email?: string | null;
  duration_minutes: number;
  timezone: string;
  slots: string[];
  location?: string | null;
  meeting_url?: string | null;
  auto_feedback_request?: boolean;
  panel?: Panelist[];
  plan_step?: string | null;
}
export interface InterviewCreated {
  interview: InterviewOut;
  invitation: CandidateMessageOut | null;
  /** B-06: the confirmation and the reminder, approved with the invitation. */
  followups?: CandidateMessageOut[];
  warnings: string[];
}
export const listInterviews = (applicationId: string) =>
  request<InterviewOut[]>(`/v1/applications/${applicationId}/interviews`);
export const createInterview = (applicationId: string, data: InterviewIn) =>
  request<InterviewCreated>(`/v1/applications/${applicationId}/interviews`, { method: "POST", body: JSON.stringify(data) });
export const rescheduleInterview = (interviewId: string, data: InterviewIn) =>
  request<InterviewCreated>(`/v1/interviews/${interviewId}/reschedule`, { method: "POST", body: JSON.stringify(data) });
export const correctInterview = (interviewId: string, data: InterviewIn) =>
  request<InterviewCreated>(`/v1/interviews/${interviewId}/correct`, { method: "POST", body: JSON.stringify(data) });
export const setAutoFeedback = (interviewId: string, enabled: boolean) =>
  request<InterviewOut>(`/v1/interviews/${interviewId}/auto-feedback`, { method: "PUT", body: JSON.stringify({ enabled }) });
export const confirmInterview = (interviewId: string, slotStart: string) =>
  request<InterviewOut>(`/v1/interviews/${interviewId}/confirm`, { method: "POST", body: JSON.stringify({ slot_start: slotStart }) });
export const completeInterview = (interviewId: string) =>
  request<InterviewOut>(`/v1/interviews/${interviewId}/complete`, { method: "POST" });
export const cancelInterview = (interviewId: string, reason: string) =>
  request<{ interview: InterviewOut; cancellation_draft: CandidateMessageOut | null }>(
    `/v1/interviews/${interviewId}/cancel`, { method: "POST", body: JSON.stringify({ reason }) });
export const interviewIcsUrl = (interviewId: string) => `${BASE}/v1/interviews/${interviewId}/calendar.ics`;

export interface PublicInterviewOut {
  candidate_name: string | null;
  role_title: string;
  organization_name: string;
  /** Where the job is: the client, "our client", or the same workspace. */
  company_name?: string;
  interview_type: string;
  interviewer_name: string;
  duration_minutes: number;
  timezone: string;
  status: InterviewStatus;
  status_text: string;
  slots: InterviewSlot[];
  confirmed_start: string | null;
  confirmed_label: string | null;
  location: string | null;
  meeting_url: string | null;
  can_respond: boolean;
  said_none_work: boolean;
}
export const getPublicInterview = (token: string) => request<PublicInterviewOut>(`/v1/i/${token}`);
export const respondPublicInterview = (token: string, data: { slot_start?: string; none_work?: boolean; note?: string }) =>
  request<PublicInterviewOut>(`/v1/i/${token}`, { method: "POST", body: JSON.stringify(data) });
export const publicInterviewIcsUrl = (token: string) => `${BASE}/v1/i/${token}/calendar.ics`;

export type Recommendation = "strongly_recommend" | "recommend" | "neutral" | "do_not_recommend";
export interface FeedbackRating { requirement_id: string | null; name: string; rating: number | null; note: string }
export interface FeedbackOut {
  id: string;
  application_id: string;
  interview_id: string | null;
  status: "draft" | "submitted";
  interviewer_name: string;
  interview_type: string;
  interview_date: string | null;
  ratings: FeedbackRating[];
  strengths: string;
  concerns: string;
  observations: string;
  recommendation: Recommendation | null;
  comments: string;
  /** D31: "external_link" when an interviewer outside the workspace wrote it through a link. */
  source: "interviewer_entered" | "external_link";
  reviewer_email?: string | null;
  entered_by: string | null;
  entered_on_behalf: boolean;
  is_mine: boolean;
  submitted_at: string | null;
  updated_at: string | null;
}
export interface FeedbackIn {
  interview_id?: string | null;
  interviewer_name?: string | null;
  interview_type: string;
  interview_date?: string | null;
  ratings: FeedbackRating[];
  strengths: string;
  concerns: string;
  observations: string;
  recommendation: Recommendation | null;
  comments: string;
  submit: boolean;
}
export const listFeedback = (applicationId: string) =>
  request<FeedbackOut[]>(`/v1/applications/${applicationId}/feedback`);
export const createFeedback = (applicationId: string, data: FeedbackIn) =>
  request<FeedbackOut>(`/v1/applications/${applicationId}/feedback`, { method: "POST", body: JSON.stringify(data) });
export const updateFeedback = (feedbackId: string, data: FeedbackIn) =>
  request<FeedbackOut>(`/v1/feedback/${feedbackId}`, { method: "PUT", body: JSON.stringify(data) });
export async function discardFeedback(feedbackId: string): Promise<void> {
  const res = await apiFetch(`/v1/feedback/${feedbackId}`, { method: "DELETE", credentials: "include" });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(failureMessage(`/v1/feedback/${feedbackId}`, res.status, body), res.status, body?.error?.code);
  }
}

export interface AssessmentCriterion {
  requirement_id: string | null;
  name: string;
  importance: string | null;
  resume_state: string | null;
  ratings: { interviewer: string; rating: number; label: string; note: string }[];
  conflict: boolean;
  resume_disagrees: boolean;
}
export interface InterviewAssessment {
  source: "compiled_from_feedback";
  source_label: string;
  feedback_count: number;
  interviewers: string[];
  recommendations: Record<Recommendation, number>;
  recommendation_conflict: boolean;
  criteria: AssessmentCriterion[];
  missing_criteria: string[];
  strengths: { interviewer: string; text: string }[];
  concerns: { interviewer: string; text: string }[];
  summary_lines: string[];
  recruiter_decision: { action: string; reason: string; at: string | null; source_label: string } | null;
}
export const getInterviewAssessment = (applicationId: string) =>
  request<InterviewAssessment>(`/v1/applications/${applicationId}/interview-assessment`);

export interface InterviewNoteOut {
  id: string;
  application_id: string;
  interview_id: string | null;
  kind: "note" | "transcript";
  source: "interviewer_entered" | "uploaded";
  source_label: string;
  title: string;
  body: string;
  file_name: string | null;
  created_by: string | null;
  updated_by: string | null;
  created_at: string | null;
  updated_at: string | null;
  /** Transcripts only (B-10). */
  speakers?: { name: string; turns?: number }[];
  likely_candidate?: string | null;
  candidate_speaker?: string | null;
  consent_confirmed?: boolean;
  brief?: InterviewBrief | null;
}

/** B-10. Every `quote` was found word for word in what the candidate said. */
export interface InterviewBrief {
  id: string;
  status: "queued" | "running" | "ready" | "failed";
  error: string | null;
  updated_at: string | null;
  /** The transcript was edited after this was written. */
  outdated: boolean;
  content: {
    candidate_speaker: string;
    /** False when the transcript was too long to read to the end. */
    complete: boolean;
    requirements: {
      requirement_id: string; name: string; importance: string; difference: string | null; resume: string | null;
      said: { stance: Stance; quote: string; asked: string | null }[];
    }[];
    also_discussed: { topic: string; quote: string }[];
    not_discussed: string[];
    next_questions: { about: string; ask: string; why: string }[];
    draft: { strengths: string; concerns: string; observations: string };
  } | null;
}
export type Stance = "shows" | "denies" | "mentioned";
/** The recruiter says which speaker is the candidate, and that everyone knew it was recorded. */
export const askForBrief = (noteId: string, data: { candidate_speaker: string; consent_confirmed: boolean }) =>
  request<InterviewNoteOut>(`/v1/notes/${noteId}/brief`, { method: "POST", body: JSON.stringify(data) });

export const listNotes = (applicationId: string) =>
  request<InterviewNoteOut[]>(`/v1/applications/${applicationId}/notes`);
export const createNote = (applicationId: string, data: { title: string; body: string; kind?: "note" | "transcript"; interview_id?: string | null }) =>
  request<InterviewNoteOut>(`/v1/applications/${applicationId}/notes`, { method: "POST", body: JSON.stringify(data) });
export const editNote = (noteId: string, data: { title: string; body: string }) =>
  request<InterviewNoteOut>(`/v1/notes/${noteId}`, { method: "PATCH", body: JSON.stringify(data) });
export async function uploadTranscript(
  applicationId: string, file: File, title = "", interviewId = "", consentConfirmed = false,
): Promise<InterviewNoteOut> {
  const form = new FormData();
  form.append("file", file);
  form.append("title", title);
  form.append("interview_id", interviewId);
  form.append("consent_confirmed", String(consentConfirmed));
  const res = await apiFetch(`/v1/applications/${applicationId}/notes/upload`, { method: "POST", credentials: "include", body: form });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(failureMessage(`/v1/applications/${applicationId}/notes/upload`, res.status, body), res.status, body?.error?.code);
  return body as InterviewNoteOut;
}
export const draftMessage = (applicationId: string, data: { subject?: string; body?: string } = {}) =>
  request<CandidateMessageOut>(`/v1/applications/${applicationId}/messages`, { method: "POST", body: JSON.stringify(data) });
export interface MessagePreview { kind: "rejection" | "general"; subject: string; body: string; recipient_email: string | null; reply_to: string; from_label?: string | null; already_told_at?: string | null }
export const previewMessage = (applicationId: string, kind: "rejection" | "general") =>
  request<MessagePreview>(`/v1/applications/${applicationId}/messages/preview?kind=${kind}`);
/** Words that may become an email. `message_id` when they belong to a saved draft, which has its own fixed part. */
export interface RenderMessageIn { kind: MessageKind; subject: string; body: string; fixed_block?: string; message_id?: string }
export interface RenderedEmail { subject: string; preview_line: string; html: string; text: string }
/** The whole email as the sender would make it. Saves and sends nothing. */
export const renderMessage = (data: RenderMessageIn) =>
  request<RenderedEmail>(`/v1/messages/render`, { method: "POST", body: JSON.stringify(data) });
export const draftRejectionWith = (applicationId: string, data: { subject: string; body: string }) =>
  request<CandidateMessageOut>(`/v1/applications/${applicationId}/messages/rejection`, { method: "POST", body: JSON.stringify(data) });


// ── Calendar sync (D28) ───────────────────────────────────────────────

export type CalendarSyncState =
  | "none"
  | "pending"
  | "created"
  | "failed"
  | "needs_reconnect"
  | "not_connected"
  | "remove_pending"
  | "removed";

export interface WorkingHours {
  /** Monday = 0 … Sunday = 6 */
  days: number[];
  start: string;
  end: string;
}

export interface CalendarConnectionOut {
  provider: "google" | "microsoft";
  provider_label: string;
  account_email: string;
  status: "active" | "needs_reconnect";
  status_detail: string | null;
  timezone: string;
  working_hours: WorkingHours;
  connected_at: string | null;
}

export interface CalendarMember {
  user_id: string;
  name: string;
  email: string;
  calendar: { provider_label: string; status: "active" | "needs_reconnect" } | null;
}

export interface CalendarStatusOut {
  providers: { id: "google" | "microsoft"; label: string }[];
  setup_needed: boolean;
  connection: CalendarConnectionOut | null;
  members: CalendarMember[];
}

export interface FreeTimeSlot {
  start: string;
  /** "YYYY-MM-DDTHH:MM" in the requested time zone (the form's input format). */
  local: string;
  label: string;
}

export interface FreeTimesOut {
  slots: FreeTimeSlot[];
  checked: string[];
  not_connected: string[];
  unreadable: { name: string; reason: string }[];
  message: string;
}

export const getCalendarStatus = () => request<CalendarStatusOut>("/v1/calendar");

export const startCalendarConnect = (provider: "google" | "microsoft", timezone: string) =>
  request<{ authorize_url: string }>(`/v1/calendar/connect/${provider}`, {
    method: "POST",
    body: JSON.stringify({ timezone }),
  });

export const updateCalendarConnection = (data: { timezone?: string; working_hours?: WorkingHours }) =>
  request<CalendarConnectionOut>("/v1/calendar/connection", { method: "PATCH", body: JSON.stringify(data) });

export const disconnectCalendar = () =>
  request<{ message: string }>("/v1/calendar/connection", { method: "DELETE" });

export const findFreeTimes = (
  applicationId: string,
  data: { interviewer_user_ids: string[]; duration_minutes: number; timezone: string; days?: number; from_date?: string },
) =>
  request<FreeTimesOut>(`/v1/applications/${applicationId}/interviews/free-times`, {
    method: "POST",
    body: JSON.stringify(data),
  });


// ── Several people at once, one story, compare (B-05, B-09) ───────────

export interface BulkDecisionOut {
  decided: { application_id: string; candidate_name: string; decision_id: string }[];
  skipped: { application_id: string; candidate_name: string; reason: string }[];
}
export const decideSeveral = (
  hiringGoalId: string, data: { application_ids: string[]; action: "advance" | "hold" | "reject"; reason: string },
) => request<BulkDecisionOut>(`/v1/hiring-goals/${hiringGoalId}/decisions`, { method: "POST", body: JSON.stringify(data) });

/** What every source says together about one requirement. "mixed" when they disagree. */
export type Verdict = "shown" | "partly" | "claimed" | "against" | "mixed" | "open";
export interface CandidateStory {
  read: string;
  requirements: {
    requirement_id: string; name: string; importance: string; state: string | null; verdict: Verdict;
    /** The sum of the jobs, or a claim with nothing behind it. */
    note?: string | null;
    /** G1: the read on this requirement was settled after the interview, not by the resume alone. */
    after_interview?: boolean;
    /** D77: the interview covered this must-have without showing it. Changes nothing; never counts against them. */
    discussed_not_shown?: boolean;
    resume: string[];
    answers: string[];
    /** D75: `counts` is false when the note doesn't say what the candidate did: the rating is their view only. */
    ratings: { interviewer: string; rating: number; label: string; note: string; counts?: boolean }[];
    said: { stance: Stance; quote: string; asked: string | null; difference: string | null }[];
  }[];
  recommendations: { interviewer: string; recommendation: string }[];
  open: string[];
  /** The job titles that kept the assistant from recommending them; null when that wasn't the reason. */
  your_call_because?: { job_titles: string[]; another_field: boolean } | null;
}
export const getStory = (applicationId: string) => request<CandidateStory>(`/v1/applications/${applicationId}/story`);
export const comparePeople = (hiringGoalId: string, ids: string[]) =>
  request<{ people: (CandidateStory & NamedPerson)[] }>(
    `/v1/hiring-goals/${hiringGoalId}/compare?${ids.map((i) => `ids=${encodeURIComponent(i)}`).join("&")}`);

// ── Interview plan (B-07) ─────────────────────────────────────────────

export interface PlanStep {
  id: string | null;
  name: string;
  duration_minutes: number;
  interviewer_user_id: string | null;
  interviewer_name: string | null;
  interviewer_email: string | null;
  /** The requirements this round is about, by stable id. */
  covers: string[];
  covers_names?: string[];
}
export interface InterviewPlanOut {
  steps: PlanStep[];
  suggested: PlanStep[];
  requirements: { stable_id: string; name: string; importance: string }[];
}
export const getInterviewPlan = (hiringGoalId: string) => request<InterviewPlanOut>(`/v1/hiring-goals/${hiringGoalId}/interview-plan`);
export const saveInterviewPlan = (hiringGoalId: string, steps: PlanStep[]) =>
  request<InterviewPlanOut>(`/v1/hiring-goals/${hiringGoalId}/interview-plan`, {
    method: "PUT",
    body: JSON.stringify({ steps: steps.map(({ covers_names: _names, ...step }) => step) }),
  });

// ── "We received your application" (B-08) ─────────────────────────────

export interface Acknowledgement {
  enabled: boolean;
  subject: string;
  body: string;
  approved_by: string | null;
  approved_at: string | null;
  names_role?: boolean;
}
export const getAcknowledgement = (hiringGoalId: string) => request<Acknowledgement>(`/v1/hiring-goals/${hiringGoalId}/acknowledgement`);
export const saveAcknowledgement = (hiringGoalId: string, data: { enabled: boolean; subject: string; body: string }) =>
  request<Acknowledgement>(`/v1/hiring-goals/${hiringGoalId}/acknowledgement`, { method: "PUT", body: JSON.stringify(data) });

// ── Owner and the hiring manager's link (B-14) ────────────────────────

export const setRoleOwner = (hiringGoalId: string, userId: string | null) =>
  request<HiringGoalOut>(`/v1/hiring-goals/${hiringGoalId}/owner`, { method: "PUT", body: JSON.stringify({ user_id: userId }) });

export const setRoleClient = (hiringGoalId: string, name: string | null, named: boolean) =>
  request<HiringGoalOut>(`/v1/hiring-goals/${hiringGoalId}/client`, { method: "PUT", body: JSON.stringify({ name, named }) });

export interface RoleReview {
  id: string;
  name: string;
  email: string;
  status: "open" | "closed";
  expires_at: string | null;
  email_state: "pending" | "sent" | "failed" | "uncertain";
  last_opened_at: string | null;
  responses: { application_id: string; candidate_name: string; verdict: "yes" | "no" | "question"; note: string; reply?: string | null; at: string | null }[];
}
/** Who the client will see, and whether pay and notice period are shown (for everybody, or nobody). */
export interface ShortlistShare { name: string; email: string; application_ids: string[]; show_pay: boolean; /** For the date in the email's subject. */ timezone?: string }
export interface ShortlistPreview extends Omit<PublicShortlist, "status"> { email: { to: string; subject: string; text: string; html?: string }; /** Shortlisted people last read before the requirements changed. */ read_before_change?: string[] }
export const previewShortlist = (hiringGoalId: string, data: ShortlistShare) =>
  request<ShortlistPreview>(`/v1/hiring-goals/${hiringGoalId}/reviews/preview`, { method: "POST", body: JSON.stringify(data) });

/** What one client last said about one person, and the reply to it. */
export interface ClientReply {
  id: string; from: string; email: string; verdict: "yes" | "no" | "question"; note: string; at: string | null;
  reply: string | null; reply_state: "sent" | "failed" | "uncertain" | null; replied_at: string | null;
  /** A No the recruiter read and is going ahead after. */
  kept: boolean;
}
export const listClientReplies = (applicationId: string) => request<ClientReply[]>(`/v1/applications/${applicationId}/client-replies`);
export const replyToClient = (responseId: string, text: string) =>
  request<ClientReply>(`/v1/role-review-responses/${responseId}/reply`, { method: "POST", body: JSON.stringify({ text }) });
export const keepAnyway = (responseId: string) => request<ClientReply>(`/v1/role-review-responses/${responseId}/keep`, { method: "POST" });
export const listRoleReviews = (hiringGoalId: string) => request<RoleReview[]>(`/v1/hiring-goals/${hiringGoalId}/reviews`);
export const shareShortlist = (hiringGoalId: string, data: ShortlistShare) =>
  request<RoleReview>(`/v1/hiring-goals/${hiringGoalId}/reviews`, { method: "POST", body: JSON.stringify(data) });
export const revokeRoleReview = (linkId: string) => request<RoleReview>(`/v1/role-reviews/${linkId}/revoke`, { method: "POST" });

export interface PublicShortlist {
  status: "open" | "closed";
  role: string;
  organization: string;
  reviewer: string;
  people: {
    application_id: string; name: string; read: string; now?: string | null;
    pay?: (Record<PayField, string | null> & { mentioned?: string | null }) | null;
    requirements: { name: string; importance: string; verdict: Verdict; note?: string | null; quotes: string[]; ratings: { interviewer: string; label: string }[] }[];
    answer: { verdict: "yes" | "no" | "question"; note: string; reply?: string | null } | null;
  }[];
}
export const getPublicShortlist = (token: string) => request<PublicShortlist>(`/v1/public/reviews/${encodeURIComponent(token)}`);
export const answerPublicShortlist = (token: string, data: { application_id: string; verdict: "yes" | "no" | "question"; note: string }) =>
  request<{ verdict: string }>(`/v1/public/reviews/${encodeURIComponent(token)}/responses`, { method: "POST", body: JSON.stringify(data) });

// ── What the assistant notices and does unasked (B-13, B-15, B-18) ─────────

export interface RoleSignals {
  health: { kind: string; text: string; action: "edit_criteria" | "share" | null } | null;
  suggestion: { requirement_id: string; requirement: string; people: string[]; text: string } | null;
}
export const getRoleSignals = (hiringGoalId?: string) =>
  request<Record<string, RoleSignals>>(`/v1/role-signals${hiringGoalId ? `?hiring_goal_id=${encodeURIComponent(hiringGoalId)}` : ""}`);
export const answerSuggestion = (hiringGoalId: string, requirementStableId: string, accept: boolean) =>
  request<{ changed: boolean }>(`/v1/hiring-goals/${hiringGoalId}/suggestions/${requirementStableId}`, {
    method: "POST", body: JSON.stringify({ accept }) });

/** Who did a timeline entry (problem 4 of the assistant-voice brief). Null on older rows the record can't prove. */
export type TimelineActor = "twin" | "recruiter" | "client" | "candidate" | "system";

export interface DoneByAssistant {
  id: string; title: string; text: string; at: string; actor?: TimelineActor | null;
  application_id: string; candidate_name: string | null; hiring_goal_id: string; role_title: string;
}
export const listDoneByAssistant = (hiringGoalId?: string, days = 7) =>
  request<DoneByAssistant[]>(`/v1/done-by-twin?days=${days}${hiringGoalId ? `&hiring_goal_id=${encodeURIComponent(hiringGoalId)}` : ""}`);

/** What the assistant did since a moment, counted from the timeline (people per kind). */
export interface AssistantSince {
  since: string;
  /** The visit was more than 90 days ago: these are the last 90 days. */
  clamped: boolean;
  counts: {
    read: number; questions: number; answers: number; feedback: number; rejection_drafts: number;
    /** Of the people read since then, how many meet every must-have now. Part of `read`, never added to `total`. */
    meets_all?: number;
    client_replies?: number;
    /** Candidates who answered an interview invitation. */
    interview_replies?: number;
    /** Feedback interviewers sent through their own link. */
    interviewer_feedback?: number;
  };
  total: number;
  /** What clients said, newest first (at most three). */
  client_replies?: { verdict: "yes" | "no" | "question"; application_id: string; reviewer: string; candidate_name: string | null }[];
  /** How candidates answered an interview invitation, newest first (at most three). */
  interview_replies?: { answer: "chose_time" | "other_times"; application_id: string; candidate_name: string | null }[];
  /** What interviewers sent, newest first (at most three). */
  interviewer_feedback?: { interviewer: string; application_id: string; candidate_name: string | null }[];
}
export const getAssistantSince = (since: string, hiringGoalId?: string) =>
  request<AssistantSince>(`/v1/twin-since?since=${encodeURIComponent(since)}${hiringGoalId ? `&hiring_goal_id=${encodeURIComponent(hiringGoalId)}` : ""}`);

export interface WorkingAgreement { key: string; sentence: string; on: boolean }
export const getWorkingAgreements = () => request<WorkingAgreement[]>("/v1/settings/working-agreements");
export const setWorkingAgreement = (key: string, on: boolean) =>
  request<WorkingAgreement[]>("/v1/settings/working-agreements", { method: "PUT", body: JSON.stringify({ [key]: on }) });

// ── People, forwarding address, retention, WhatsApp (B-12, B-16, B-19) ─

export interface Person {
  candidate_id: string;
  name: string | null;
  email: string | null;
  resume_filename: string | null;
  roles: { application_id: string; hiring_goal_id: string; title: string; role_status: string; phase: string; at: string | null }[];
  /** The line of their resume that matched what was searched for. */
  quote: string | null;
  /** Lacks one of the words searched for; listed after those who have them all. */
  near?: boolean;
  /** The same email address is on another entry: probably one person. */
  also_listed?: boolean;
}
export const searchPeople = (q = "", offset = 0, limit = 50) =>
  request<{ total: number; /** Nobody matched every word; these match some. */ partial?: boolean; /** Nobody has this name; these are close to it. */ similar?: boolean; people: Person[] }>(`/v1/people?q=${encodeURIComponent(q)}&offset=${offset}&limit=${limit}`);
export const countKnownPeople = (hiringGoalId: string) => request<{ count: number }>(`/v1/hiring-goals/${hiringGoalId}/known-people`);

export interface RoleInbox {
  /** Null until this server can receive email. */
  address: string | null;
  recent: { id: string; sender: string; status: string; detail: string | null; resumes_added: number; at: string }[];
}
export const getRoleInbox = (hiringGoalId: string) => request<RoleInbox>(`/v1/hiring-goals/${hiringGoalId}/inbound`);
export const getInboundSenders = () => request<{ senders: string[] }>("/v1/settings/inbound-senders");
export const saveInboundSenders = (senders: string[]) =>
  request<{ senders: string[] }>("/v1/settings/inbound-senders", { method: "PUT", body: JSON.stringify({ senders }) });

export const getRetention = () => request<{ months: number | null }>("/v1/settings/retention");
export const previewRetention = (months: number) => request<{ people: number }>(`/v1/settings/retention/preview?months=${months}`);
export const saveRetention = (months: number | null) =>
  request<{ months: number | null }>("/v1/settings/retention", { method: "PUT", body: JSON.stringify({ months }) });

/** A link that opens WhatsApp with words already approved. Only a person can press send there. */
export const whatsappLink = (messageId: string) => request<{ url: string }>(`/v1/messages/${messageId}/whatsapp`, { method: "POST" });
