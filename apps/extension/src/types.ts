/**
 * Extension domain and API types.
 */

export interface UserSummary {
  id: string;
  organization_id: string;
  organization_name: string;
  email: string;
  name: string;
  role: string;
}

export interface AuthTokens {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: UserSummary;
}

export interface HiringGoalSummary {
  id: string;
  title: string;
  status: string;
  target_hires?: number;
}

export interface SourcingRunSummary {
  id: string;
  organization_id: string;
  hiring_goal_id: string;
  status: "active" | "completed" | "cancelled" | string;
  sources: string[];
  target_count: number;
  imported_count: number;
  evaluated_count: number;
  created_at: string;
}

export interface CandidateImportPayload {
  source_platform: "linkedin" | "naukri" | "github" | "custom";
  candidate_name?: string;
  candidate_email?: string;
  candidate_phone?: string;
  profile_url?: string;
  current_title?: string;
  current_company?: string;
  location?: string;
  skills?: string;
  summary?: string;
  idempotency_key?: string;
  resume_file?: File;
}

export interface CandidateImportResult {
  import_id: string;
  candidate_id: string;
  application_id: string;
  sourcing_run_id: string;
  source_platform: string;
  status: "imported" | "processing" | "already_exists";
  is_existing_candidate: boolean;
  is_duplicate_resume: boolean;
  job_id?: string | null;
  message: string;
  /** Added without a resume from a site they have not applied through: not read until they apply. */
  held?: boolean;
}
