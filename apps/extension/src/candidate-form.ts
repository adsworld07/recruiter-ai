/** What the recruiter typed into the popup, as the API's import payload. */

import type { CandidateImportPayload } from "./types";

export interface CandidateForm {
  source: string;
  name: string;
  email: string;
  phone: string;
  title: string;
  company: string;
  profileUrl: string;
  skills: string;
  about: string;
  notes: string;
  resume?: File;
}

/** The API cuts the summary here, so the recruiter's notes are never read as the candidate's words. */
export const NOTES_MARKER = "--- Recruiter Notes ---";

const SOURCES = ["linkedin", "naukri", "github", "custom"] as const;

export function candidatePayload(form: CandidateForm): CandidateImportPayload {
  const text = (value: string) => value.trim() || undefined;
  const about = form.about.trim();
  const notes = form.notes.trim();
  return {
    source_platform: SOURCES.find((s) => s === form.source) ?? "custom",
    candidate_name: text(form.name),
    candidate_email: text(form.email),
    candidate_phone: text(form.phone),
    current_title: text(form.title),
    current_company: text(form.company),
    profile_url: text(form.profileUrl),
    skills: text(form.skills),
    summary: [about, notes && `${NOTES_MARKER}\n${notes}`].filter(Boolean).join("\n\n") || undefined,
    resume_file: form.resume,
  };
}
