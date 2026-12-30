import type { CustomField } from "@/types/application-form";
import type { JobFacts } from "@/components/job-facts-fields";
import type { HiringGoalMessageOut, PublicJobDraftResult, PublicJobOut } from "@/lib/api";
import { deserializeJD, serializeJD } from "@/lib/jd-serializer";
import { jobLabel } from "@/lib/job-labels";

/** The job description while the recruiter is still writing it. */
export interface JobDraft extends JobFacts {
  title: string;
  intro: string;
  companyContext: string;
  about: string;
  responsibilities: string[];
  expectations: string[];
  niceToHave: string[];
  skills: string[];
  applicationForm: CustomField[];
}

export const EMPTY_DRAFT: JobDraft = {
  title: "", location: "", workMode: "", employmentType: "", pay: "", intro: "", companyContext: "", about: "",
  responsibilities: [], expectations: [], niceToHave: [], skills: [], applicationForm: [],
};

const toList = (text: string | undefined) =>
  (text ?? "").split("\n").map((s) => s.replace(/^[-*•]\s*/, "").trim()).filter(Boolean);
const toBullets = (items: string[]) => items.filter((s) => s.trim()).map((s) => `• ${s}`).join("\n");

export function draftFromJob(job: PublicJobOut): JobDraft {
  const jd = deserializeJD(job.public_description);
  return {
    title: job.public_title,
    location: job.location ?? "", workMode: job.work_mode ?? "", employmentType: job.employment_type ?? "", pay: job.pay ?? "",
    intro: jd.intro ?? "", companyContext: jd.companyContext ?? "", about: jd.about ?? "",
    responsibilities: toList(jd.responsibilities), expectations: toList(jd.expectations),
    niceToHave: toList(jd.niceToHave), skills: toList(jd.skills),
    applicationForm: job.application_form ?? [],
  };
}

export function descriptionOf(draft: JobDraft): string {
  return serializeJD({
    intro: draft.intro, companyContext: draft.companyContext, about: draft.about,
    responsibilities: toBullets(draft.responsibilities), expectations: toBullets(draft.expectations),
    niceToHave: toBullets(draft.niceToHave), skills: draft.skills.filter((s) => s.trim()).join("\n"),
  });
}

export function jobPayload(draft: JobDraft) {
  return {
    public_title: draft.title.trim(),
    public_description: descriptionOf(draft),
    location: draft.location || null,
    work_mode: draft.workMode || null,
    employment_type: draft.employmentType || null,
    pay: draft.pay.trim() || null,
    application_form: draft.applicationForm,
  };
}

/** The draft as the server's reviser reads it. */
export function forRevision(draft: JobDraft) {
  return {
    title: draft.title, about_role: draft.about, why_this_role: draft.intro, company_context: draft.companyContext,
    responsibilities: draft.responsibilities, qualifications: draft.expectations, skills: draft.skills, nice_to_have: draft.niceToHave,
  };
}

const FACT_KEYS: Record<string, keyof JobFacts> = { location: "location", work_mode: "workMode", employment_type: "employmentType", pay: "pay" };

/**
 * The assistant's words over the draft we have. A field already filled in is only
 * replaced by what the recruiter's newest message says about it (`saidNow`,
 * the server's names); anything else they typed there stands.
 */
export function withAssistantText(draft: JobDraft, said: JobFacts, written: PublicJobDraftResult, saidNow: string[] = []): JobDraft {
  const now = new Set(saidNow.map((k) => FACT_KEYS[k]));
  const fact = (key: keyof JobFacts) => (now.has(key) && said[key]) || draft[key] || said[key];
  return {
    ...draft,
    title: written.title || draft.title,
    location: fact("location"), workMode: fact("workMode"), employmentType: fact("employmentType"), pay: fact("pay"),
    intro: written.why_this_role ?? "", companyContext: written.company_context ?? "", about: written.about_role ?? "",
    responsibilities: written.responsibilities ?? [], expectations: written.qualifications ?? [],
    skills: written.skills ?? [], niceToHave: written.nice_to_have ?? [],
  };
}

const SECTIONS: [string, keyof JobDraft, string][] = [
  ["title", "title", "Job title"], ["about_role", "about", "About the role"], ["why_this_role", "intro", "Opening line"],
  ["company_context", "companyContext", "About the company"], ["responsibilities", "responsibilities", "Responsibilities"],
  ["qualifications", "expectations", "Requirements"], ["skills", "skills", "Skills"], ["nice_to_have", "niceToHave", "Nice-to-have"],
  ["location", "location", "Location"], ["work_mode", "workMode", "Work mode"], ["employment_type", "employmentType", "Employment type"],
  ["pay", "pay", "Pay"],
];

/** What a revision changed, in words. Empty when it changed nothing. */
export function describeChanges(before: JobDraft, after: JobDraft) {
  return SECTIONS.flatMap(([, key, label]) => {
    const a = before[key], b = after[key];
    if (JSON.stringify(a) === JSON.stringify(b)) return [];
    if (key === "title" || key === "location" || key === "pay") return [{ section: key, label, detail: `Changed to "${b as string}"` }];
    if (!Array.isArray(a) || !Array.isArray(b)) return [{ section: key as string, label, detail: "Updated" }];
    const had = new Set((a as string[]).map((s) => s.toLowerCase()));
    const added = (b as string[]).filter((s) => !had.has(s.toLowerCase())).length;
    return [{ section: key as string, label, detail: added > 0 ? `${added} added or reworded` : "Updated" }];
  });
}

/** Place and terms describe the job, so they are not among the must-haves. Said
 * out loud, or the recruiter believes "3 days in office" is being checked. */
export function notCheckedNote(
  job: { location?: string | null; work_mode?: string | null; pay?: string | null } | null | undefined, mustHaves: string[],
): string | null {
  const place = (job?.location ?? "").split(",")[0].trim();
  const here = [job?.location, job?.work_mode ? jobLabel(job.work_mode).toLowerCase() : null, job?.pay].filter(Boolean);
  if (!here.length) return null;
  const covered = mustHaves.some((m) => /\b(?:based|locat\w*|relocat\w*|on-?site|office|hybrid|remote)\b/i.test(m)
    || (place !== "" && m.toLowerCase().includes(place.toLowerCase())));
  if (covered) return null;
  return `I don't check place, work mode or pay on a resume (here: ${here.join(", ")}). If someone must be based there or come in, add it as a must-have.`;
}

/** The recruiter asked for something after the draft was last saved, and it never reached the draft. */
export function draftIsBehind(job: PublicJobOut, messages: HiringGoalMessageOut[]): boolean {
  const asked = messages.filter((m) => m.role === "user").map((m) => Date.parse(m.created_at));
  return Boolean(job.updated_at) && asked.some((t) => t > Date.parse(job.updated_at!));
}
