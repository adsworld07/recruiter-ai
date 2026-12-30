import * as api from "./api";

export type CanonicalLane = "1" | "2" | "3" | "4" | "5";

export type PrimaryJudgment =
  | "Strongly Recommended" // Lane 1: Mandatory satisfied with verified evidence
  | "Needs Investigation"  // Lane 2: Evidence gaps actively being investigated
  | "Not a match"          // Lane 3: Mandatory mismatch or deterministic disqualifier
  | "Recruiter Review"     // Lane 4: Mandatory met, fit or preferred criteria need human judgment
  | "Hold / Stalled"       // Lane 5: Screening stalled/concluded with residual ambiguity
  | "Not yet applied"      // D32: added without a resume; held, not read or judged until they apply
  | "Not read"             // The recruiter decided without an assistant read, or there is nothing to read yet
  | "Couldn't read"        // The file gave no text: nobody put them on hold, and nothing was judged
  | "Processing";          // Ingesting / not yet laned

export interface CanonicalCandidate {
  id: string; // The application_id
  displayName: string;
  displayFunction: string;
  email?: string | null;
  phone?: string | null;
  linkedinUrl?: string | null;
  customAnswers?: Record<string, any> | null;
  source?: string | null;
  criteria?: api.CriterionAssessmentOut[];
  /** The assistant's view. Never changed by what the recruiter decides (F-02). */
  judgment: PrimaryJudgment;
  lane: CanonicalLane | null;
  /** The recruiter's standing decision, or null while undecided. */
  decision: api.StandingDecision | null;
  /** Where they are and what is next, as the server decided it (B-01). */
  nextStep: api.NextStep | null;
  stage: string;
  stageLabel: string;
  shortlistingStatus: string;
  shortlistingLabel: string;
  investigationStatus?: string | null;
  needsAttention: boolean;
  lastActivityText: string;
  createdAt: string;
  updatedAt: string;
  sourcingRunId?: string | null;
  sourcePlatform?: string | null;
  externalProfileUrl?: string | null;
  processingStatus?: string | null;
  processingError?: string | null;
  // Store original for detail view
  raw: api.ApplicationListOut;
}

/**
 * Resolves the canonical 5-lane shortlisting state deterministically.
 */
export function resolveCanonicalLaneAndJudgment(params: {
  lane?: string | null;
  decisionType?: string | null;
  eligibility?: string | null;
  stage?: string | null;
  completedScreening?: boolean;
}): { judgment: PrimaryJudgment; lane: CanonicalLane | null } {
  const { lane, decisionType, eligibility, stage, completedScreening } = params;

  // D32/D35: someone found on LinkedIn/Naukri, or added from "People you know",
  // who hasn't applied is held: no lane, no judgment, until they apply.
  if (stage === "sourced") {
    return { judgment: "Not yet applied", lane: null };
  }

  // 1. Authoritative canonical lane provided
  if (lane === "1") {
    return { judgment: "Strongly Recommended", lane: "1" };
  }
  if (lane === "2") {
    return { judgment: "Needs Investigation", lane: "2" };
  }
  if (lane === "5") {
    return { judgment: "Hold / Stalled", lane: "5" };
  }
  if (lane === "3") {
    if (eligibility === "ineligible" || decisionType === "not_a_match" || decisionType === "not_relevant") {
      return { judgment: "Not a match", lane: "3" };
    }
    // Eligible but standard review required
    return { judgment: "Recruiter Review", lane: "4" };
  }
  if (lane === "4") {
    if (eligibility === "ineligible" || decisionType === "not_relevant" || decisionType === "not_a_match") {
      return { judgment: "Not a match", lane: "3" };
    }
    return { judgment: "Recruiter Review", lane: "4" };
  }

  // 2. Decision type / eligibility status fallback
  if (decisionType === "hold" || (completedScreening && eligibility === "pending")) {
    return { judgment: "Hold / Stalled", lane: "5" };
  }
  if (eligibility === "ineligible" || decisionType === "not_a_match" || decisionType === "not_relevant") {
    return { judgment: "Not a match", lane: "3" };
  }
  if (decisionType === "promising" || decisionType === "progress") {
    return { judgment: "Strongly Recommended", lane: "1" };
  }
  if (decisionType === "recruiter_review" || decisionType === "review") {
    return { judgment: "Recruiter Review", lane: "4" };
  }
  if (decisionType === "needs_investigation") {
    return { judgment: "Needs Investigation", lane: "2" };
  }

  // 3. In-flight processing without decision record
  if (stage && stage !== "applied" && stage !== "received" && stage !== "queued" && stage !== "Awaiting Investigation") {
    return { judgment: "Needs Investigation", lane: "2" };
  }

  return { judgment: "Processing", lane: null };
}

/**
 * The assistant's view of an application. The server sends it separately from the
 * recruiter's decision; `lane` alone is whichever of the two came last, so it
 * is only a fallback while no one has decided.
 */
function assistantView(
  app: api.StandingFields,
  fallback: { lane?: string | null; decisionType?: string | null; eligibility?: string | null; stage?: string | null; completedScreening?: boolean },
): { judgment: PrimaryJudgment; lane: CanonicalLane | null } {
  if (app.recruiter_decision && !app.twin_lane) return { judgment: "Not read", lane: null };
  if (app.twin_lane) {
    return resolveCanonicalLaneAndJudgment({ ...fallback, lane: app.twin_lane, decisionType: app.twin_judgment });
  }
  return resolveCanonicalLaneAndJudgment(fallback);
}

/**
 * What the recruiter is asked to do, in their words, for an open attention
 * item. Unknown kinds fall back to the server's own title, never to a
 * generic "needs you".
 */
export function attentionReason(kind?: string | null, title?: string | null): string {
  switch (kind) {
    case "screening_approval":
      return "I drafted a screening question. Approve or decline it.";
    case "function_review":
    case "unknown_function":
      return "Background differs from the role or is unclear. Decide whether it fits.";
    case "unreadable_resume":
      return "Resume couldn't be read. Open the file to check it.";
    case "screening_unanswered":
      return "The candidate hasn't replied to the screening question.";
    case "possible_duplicate":
      return "Possibly the same person as another candidate. Check before deciding.";
    case "nothing_to_read":
      return "Nothing to read yet. Upload their resume and I'll read it.";
    case "must_haves_open":
      return "Some must-haves aren't established from the resume. Review it and decide.";
    case "screening_inconclusive":
      return "A must-have is still open after their answer. Review it and decide.";
    case "processing_failed":
      return "I couldn't finish reading this resume. Retry, or review it yourself.";
    default:
      return title ? `${title.replace(/\.$/, "")}.` : "Needs your decision.";
  }
}

/** A person's name, or the file they came from when the name couldn't be read. */
export function candidateDisplayName(name?: string | null, resumeFilename?: string | null): string {
  if (name && name.trim()) return name;
  if (resumeFilename === "[erased]") return "Erased person"; // domain/erasure.py ERASED
  if (resumeFilename) return `${resumeFilename} (name not read)`;
  return "Unnamed candidate";
}

/**
 * Maps the backend API list response to a single canonical UI representation.
 */
/** D32: where the invitation to apply stands, in the recruiter's words. */
export function invitationActivity(state?: string | null): string {
  switch (state) {
    case "sent":
      return "Invited to apply. I'll read their resume when they do.";
    case "queued":
    case "sending":
    case "approved_not_sent":
    case "unconfirmed":
      return "Invitation to apply is on its way.";
    case "draft":
      return "Invitation drafted, not sent. Open them to send it.";
    case "not_sent":
      return "The invitation wasn't sent. Open them to try again.";
    case "bounced":
      return "The invitation bounced. Open them to check their email address.";
    default:
      return "Not invited yet. Invite them to apply, or add their resume.";
  }
}

export function toCanonical(app: api.ApplicationListOut): CanonicalCandidate {
  // 1. Resolve Identity
  const displayName = candidateDisplayName(app.candidate?.name, app.resume_filename);
  const unreadable = app.resume_status === "unreadable";
  // Nothing for the assistant to read (only a name/email was imported): on hold for
  // the recruiter, never "processing" forever.
  const nothingToRead = !app.resume_status && !app.processing_status && app.attention_kind === "nothing_to_read";
  const rawFunction = (app.candidate?.function || "").trim();
  const displayFunction =
    rawFunction && rawFunction.toUpperCase() !== "UNKNOWN" ? rawFunction : "";

  // 2. Resolve Canonical Lane & Judgment. An unreadable resume waits for the
  // recruiter (it never goes to screening): not "still processing", and not
  // "On hold", which is a decision nobody made.
  const { judgment, lane } = (unreadable || nothingToRead) && !app.lane && !app.recruiter_decision
    ? { judgment: (unreadable ? "Couldn't read" : "Not read") as PrimaryJudgment, lane: null }
    : assistantView(app, {
        lane: app.lane,
        decisionType: app.judgment,
        eligibility: app.eligibility,
        stage: app.stage,
      });

  // 3. Resolve Stage & Shortlisting Status
  const stage = app.stage || "Awaiting Investigation";
  let stageLabel = app.stage_label || app.stage;
  let shortlistingStatus = app.shortlisting_status;

  // Enforce decision consistency: Ineligible / Lane 3 candidates must never show 'Needs Review' or 'Shortlisted'
  // (the assistant's view only: once the recruiter has decided, their decision is the stage).
  if (!app.recruiter_decision && (lane === "3" || judgment === "Not a match" || app.eligibility === "ineligible")) {
    stageLabel = "Not Shortlisted";
    shortlistingStatus = "not_shortlisted";
  } else if (!stageLabel) {
    stageLabel = (
      lane === "1" ? "Ready for you" :
      lane === "4" ? "Needs Review" :
      lane === "5" ? "Not Shortlisted" :
      lane === "2" ? "Awaiting Candidate" : "Awaiting Investigation"
    );
  }

  if (!shortlistingStatus) {
    shortlistingStatus = (
      lane === "1" ? "shortlisted" :
      lane === "4" ? "needs_review" :
      lane === "5" ? "not_shortlisted" :
      "not_evaluated"
    );
  }

  const shortlistingLabel = shortlistingStatus === "not_shortlisted" ? (app.recruiter_decision?.label ?? "Not Shortlisted") : (
    app.shortlisting_label || (
      shortlistingStatus === "shortlisted" ? "Recommended by the assistant" :
      shortlistingStatus === "needs_review" ? "Needs Review" :
      shortlistingStatus === "evaluating" ? "Evaluating" :
      "Not Yet Evaluated"
    )
  );



  // A lane says nothing about whether anyone was asked: without a server
  // status, nothing has been sent (F-13).
  const investigationStatus = app.investigation_status || "not_started";

  // 4. Resolve Activity Guidance
  let activityText = "Processing candidate data...";
  if (judgment === "Not yet applied") {
    activityText = invitationActivity(app.invitation_state);
  } else if (judgment === "Strongly Recommended") {
    activityText = "Mandatory requirements satisfied with verified evidence.";
  } else if (judgment === "Needs Investigation") {
    activityText = "A question to the candidate would settle what's unclear.";
  } else if (judgment === "Hold / Stalled") {
    activityText = "Still open: something important isn't settled yet.";
  } else if (judgment === "Couldn't read") {
    activityText = "Resume couldn't be read. Open the file to check it.";
  } else if (judgment === "Recruiter Review") {
    activityText = "Mandatory met; recruiter judgment required.";
  } else if (judgment === "Not a match") {
    activityText = "Not a match on the evidence.";
  }

  const needsYou = app.next_step ? app.next_step.who === "you" : app.attention;
  if (app.next_step) {
    activityText = app.next_step.label;
  } else if (app.attention) {
    activityText = unreadable && !app.attention_kind
      ? "Resume couldn't be read. Open the file to check it."
      : attentionReason(app.attention_kind, app.attention_title);
  }

  return {
    id: app.application_id,
    displayName,
    displayFunction,
    email: app.candidate?.email || null,
    phone: app.candidate?.phone || (app.candidate?.profile as any)?.phone || null,
    linkedinUrl: app.candidate?.linkedin_url || (app.candidate?.profile as any)?.linkedin_url || null,
    customAnswers: app.candidate?.custom_answers || (app.candidate?.profile as any)?.custom_answers || null,
    source: app.candidate?.source || null,
    criteria: app.criteria || [],
    judgment,
    lane,
    decision: app.recruiter_decision ?? null,
    nextStep: app.next_step ?? null,
    stage,
    stageLabel,
    shortlistingStatus,
    shortlistingLabel,
    investigationStatus,
    needsAttention: needsYou,
    lastActivityText: activityText,
    createdAt: app.created_at || app.updated_at,
    updatedAt: later(app.updated_at, app.next_step?.since, app.recruiter_decision?.at),
    sourcingRunId: app.sourcing_run_id || null,
    sourcePlatform: app.source_platform || (app.candidate?.source?.startsWith("sourcing:") ? app.candidate.source.replace("sourcing:", "") : null),
    externalProfileUrl: app.external_profile_url || (app.candidate?.profile as any)?.external_profile_url || null,
    processingStatus: app.processing_status || null,
    processingError: app.processing_error || null,
    raw: app,
  };
}

/**
 * Maps the detailed ApplicationOut + judgment to CanonicalCandidate
 */
export function toCanonicalFromDetails(app: api.ApplicationOut, judgment: any): CanonicalCandidate {
  const displayName = candidateDisplayName(app.name, app.resume_filename);
  const displayFunction = judgment?.function_state?.candidate_function || "";

  const view = assistantView(app, {
    lane: judgment?.lane || app.current_lane,
    decisionType: judgment?.decision_type,
    eligibility: app.eligibility_status || judgment?.eligibility_status,
    stage: app.stage,
    completedScreening: app.waiting_for === "none" && (judgment?.decision_type === "hold" || judgment?.lane === "5"),
  });
  // No resume, and none being read: said the same here as in the list, never "Reading".
  const nothingToRead = view.judgment === "Processing" && app.resume_status === null && !app.processing_status;
  const { judgment: primaryJudgment, lane } = nothingToRead ? { judgment: "Not read" as PrimaryJudgment, lane: null } : view;

  const attention = judgment?.attention === true;

  // Resolve Stage & Shortlisting Status
  const stage = app.stage || "Awaiting Investigation";
  let stageLabel = app.stage_label || app.stage;
  let shortlistingStatus = app.shortlisting_status;

  // Enforce decision consistency: Ineligible / Lane 3 candidates must never show 'Needs Review' or 'Shortlisted'
  if (!app.recruiter_decision && (lane === "3" || primaryJudgment === "Not a match" || app.eligibility_status === "ineligible" || judgment?.eligibility_status === "ineligible")) {
    stageLabel = "Not Shortlisted";
    shortlistingStatus = "not_shortlisted";
  } else if (!stageLabel) {
    stageLabel = (
      lane === "1" ? "Ready for you" :
      lane === "4" ? "Needs Review" :
      lane === "5" ? "Not Shortlisted" :
      lane === "2" ? "Awaiting Candidate" : "Awaiting Investigation"
    );
  }

  if (!shortlistingStatus) {
    shortlistingStatus = (
      lane === "1" ? "shortlisted" :
      lane === "4" ? "needs_review" :
      lane === "5" ? "not_shortlisted" :
      "not_evaluated"
    );
  }

  const shortlistingLabel = shortlistingStatus === "not_shortlisted" ? (app.recruiter_decision?.label ?? "Not Shortlisted") : (
    app.shortlisting_label || (
      shortlistingStatus === "shortlisted" ? "Recommended by the assistant" :
      shortlistingStatus === "needs_review" ? "Needs Review" :
      shortlistingStatus === "evaluating" ? "Evaluating" :
      "Not Yet Evaluated"
    )
  );



  // A lane says nothing about whether anyone was asked: without a server
  // status, nothing has been sent (F-13).
  const investigationStatus = app.investigation_status || "not_started";

  let activityText = "A question to the candidate would settle what's unclear.";
  if (primaryJudgment === "Strongly Recommended") {
    activityText = "Mandatory requirements satisfied with verified evidence.";
  } else if (primaryJudgment === "Hold / Stalled") {
    activityText = "Still open: something important isn't settled yet.";
  } else if (primaryJudgment === "Recruiter Review") {
    activityText = "Mandatory met; recruiter judgment required.";
  } else if (primaryJudgment === "Not a match") {
    activityText = "Not a match on the evidence.";
  }

  if (app.next_step) {
    activityText = app.next_step.label;
  } else if (attention) {
    activityText = attentionReason(judgment?.attention_kind, judgment?.attention_title);
  }

  // Extract criteria from judgment if available
  const core = (judgment?.core || []).map((c: any) => ({
    characteristic_id: c.characteristic_id,
    name: c.name,
    assessment: c.assessment,
    is_core: true,
  }));
  const goodToHave = (judgment?.good_to_have || []).map((c: any) => ({
    characteristic_id: c.characteristic_id,
    name: c.name,
    assessment: c.assessment,
    is_core: false,
  }));

  return {
    id: app.application_id,
    displayName,
    displayFunction,
    email: app.email,
    phone: app.phone || null,
    linkedinUrl: app.linkedin_url || null,
    customAnswers: app.custom_answers || null,
    source: app.source,
    criteria: [...core, ...goodToHave],
    judgment: primaryJudgment,
    lane,
    decision: app.recruiter_decision ?? null,
    nextStep: app.next_step ?? null,
    stage,
    stageLabel,
    shortlistingStatus,
    shortlistingLabel,
    investigationStatus,
    needsAttention: app.next_step ? app.next_step.who === "you" : attention,
    lastActivityText: activityText,
    createdAt: app.created_at || new Date().toISOString(),
    updatedAt: later(app.created_at || new Date().toISOString(), app.next_step?.since, app.recruiter_decision?.at),
    sourcingRunId: app.sourcing_run_id || null,
    sourcePlatform: app.source_platform || (app.source?.startsWith("sourcing:") ? app.source.replace("sourcing:", "") : null),
    externalProfileUrl: app.external_profile_url || null,
    processingStatus: app.processing_status || null,
    processingError: app.processing_error || null,
    raw: app as any,
  };
}

/**
 * Recruiter-facing words for the internal judgment and stage labels. The
 * internal strings stay as they are (logic keys off them); only what is shown
 * changes, so every surface says the same calm, sentence-case thing.
 */
const DISPLAY_LABELS: Record<string, string> = {
  "Strongly Recommended": "Strong match",
  // Must-haves not yet established: unknown is not "no". A question to them would settle it.
  "Needs Investigation": "Possible match",
  // The assistant is asking the candidate a screening question.
  Investigating: "Screening",
  "Not a match": "Not a match",
  "Not a Match": "Not a match",
  // Must-haves met; fit is a judgment for the recruiter. Not "Needs you": that is said once, by the box.
  "Recruiter Review": "Your call",
  // D95: the assistant couldn't settle it. "On hold" is only ever the recruiter's decision.
  "Hold / Stalled": "Still open",
  "Not yet applied": "Not yet applied",
  "Not read": "Not read",
  Processing: "Reading",
  "Needs Review": "Your call",
  // The assistant doesn't recommend them; nobody has decided. "Not progressing" is a recruiter's decision.
  "Not Shortlisted": "Not decided yet",
  "Awaiting Candidate": "Waiting on candidate",
  "Awaiting Investigation": "Queued",
  "Processing Evidence": "Reading",
  "Ready for Shortlisting": "Ready for you",
  "Evaluating Candidate": "Reading",
  "Processing Issue": "Couldn't read",
  "Not Yet Evaluated": "Not yet read",
  Shortlisted: "Shortlisted",
};

/**
 * The one status to show beside a name. Once the recruiter has acted, it is
 * where the candidate is in hiring; until then, it is the assistant's view.
 */
const later = (first: string, ...rest: (string | null | undefined)[]) =>
  rest.reduce<string>((a, b) => (b && Date.parse(b) > Date.parse(a) ? b : a), first);

export function statusLabel(c: Pick<CanonicalCandidate, "decision" | "nextStep" | "judgment">): string {
  const phase = c.nextStep?.phase;
  if (phase && phase !== "new" && phase !== "not_applied") return c.decision?.action === "offer_accepted" ? "Offer accepted" : c.nextStep!.phase_label;
  if (c.decision) return c.decision.label;
  return displayLabel(c.judgment);
}

export type StatusTone = "success" | "info" | "default";

export function statusTone(c: Pick<CanonicalCandidate, "decision" | "nextStep" | "judgment">): StatusTone {
  const phase = c.nextStep?.phase;
  if (phase && phase !== "new" && phase !== "not_applied") {
    return phase === "shortlisted" || phase === "offer" || phase === "hired" ? "success"
      : phase === "interviewing" || phase === "deciding" ? "info" : "default";
  }
  if (c.judgment === "Strongly Recommended") return "success";
  return c.judgment === "Recruiter Review" ? "info" : "default";
}

export function displayLabel(label: string | null | undefined): string {
  if (!label) return "";
  const mapped = DISPLAY_LABELS[label];
  if (mapped) return mapped;
  // Fallback: Title Case → Sentence case, keeping acronyms.
  const words = label.replace(/_/g, " ").split(" ");
  return words
    .map((w, i) => (i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : /^[A-Z]{2,}$/.test(w) ? w : w.toLowerCase()))
    .join(" ");
}

const SOURCE_LABELS: Record<string, string> = {
  upload: "Resume upload",
  manual: "Added by hand",
  csv_import: "Spreadsheet import",
  greenhouse_import: "Greenhouse",
  rediscovery: "Earlier candidates",
  public_application: "Applied on the job page",
  email: "Forwarded by email",
};
const SITE_LABELS: Record<string, string> = {
  linkedin: "LinkedIn",
  linkedin_recruiter: "LinkedIn Recruiter",
  naukri: "Naukri",
  github: "GitHub",
};

/** A sourcing site's name as people write it ("linkedin" → "LinkedIn"). */
export function displaySite(site: string): string {
  const key = site.startsWith("sourcing:") ? site.slice("sourcing:".length) : site;
  return SITE_LABELS[key.toLowerCase()] ?? key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

/** Where a candidate came from, in the words the backend's distribution view uses. */
export function displaySource(source: string | null | undefined): string {
  if (!source) return "Added by hand";
  if (SOURCE_LABELS[source]) return SOURCE_LABELS[source];
  if (source.startsWith("sourcing:")) {
    const site = source.slice("sourcing:".length);
    return `Found on ${SITE_LABELS[site] ?? site.replace(/_/g, " ")}`;
  }
  return source.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

/** Two letters for an avatar. A note in brackets ("arjun.docx (name not read)") is not part of the name. */
export function initialsOf(name: string): string {
  return name.replace(/\([^)]*\)/g, " ").split(/\s+/).filter((w) => /^\p{L}/u.test(w))
    .map((w) => w[0]).join("").substring(0, 2).toUpperCase() || "?";
}
