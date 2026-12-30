import type { CanonicalCandidate } from "./canonical-state";

/**
 * The lists a recruiter can switch between on a role. One definition, used for
 * the counts, the filters and the links that open them.
 *
 * Three kinds: what needs the recruiter (decided by the server), where people
 * are in hiring, and what the assistant thinks of them.
 */
export const VIEWS = [
  "all", "needs_review",
  "shortlisted", "interviewing", "offer", "hired", "hold", "out", "withdrew",
  "recommended", "investigating", "still_open", "not_match", "not_applied", "processing",
] as const;
export type ViewKey = (typeof VIEWS)[number];

export const VIEW_LABELS: Record<ViewKey, string> = {
  all: "All", needs_review: "Needs you",
  shortlisted: "Shortlisted", interviewing: "Interviewing", offer: "Offer", hired: "Hired", hold: "On hold", out: "Not progressing", withdrew: "Withdrew or declined",
  recommended: "Strong match", investigating: "Possible match", still_open: "Still open", not_match: "Not a match", not_applied: "Not yet applied", processing: "Reading",
};

export function asView(value: string | null | undefined): ViewKey {
  return VIEWS.find((v) => v === value) ?? "all";
}

const INVESTIGATING_STAGES = ["Investigating", "Awaiting Candidate", "Processing Evidence", "Ready for Shortlisting", "Awaiting Investigation"];

export function inView(c: CanonicalCandidate, view: ViewKey): boolean {
  const phase = c.nextStep?.phase;
  switch (view) {
    case "all": return true;
    case "needs_review": return c.needsAttention;
    case "shortlisted": return phase === "shortlisted";
    case "interviewing": return phase === "interviewing" || phase === "deciding";
    case "offer": return phase === "offer";
    case "hired": return phase === "hired";
    case "out": return phase === "not_progressing";
    // Their choice, not yours: never counted with the people you turned down.
    case "withdrew": return phase === "withdrew" || phase === "offer_declined";
    // D95: only who the recruiter put on hold. Who the assistant couldn't settle is "Still open".
    case "hold": return phase === "on_hold";
    case "recommended": return c.judgment === "Strongly Recommended";
    case "investigating":
      // The assistant's read, whatever was decided since, like strong match and not a match beside it.
      // Someone still being read, or whose file couldn't be, has no read yet: never counted as a possible match.
      return !inView(c, "processing") && c.judgment !== "Couldn't read" && c.judgment !== "Not read"
        && (c.judgment === "Needs Investigation" || (!c.decision && INVESTIGATING_STAGES.includes(c.stageLabel)));
    case "still_open": return c.judgment === "Hold / Stalled";
    case "not_match": return c.judgment === "Not a match";
    case "not_applied": return c.judgment === "Not yet applied";
    case "processing":
      return c.judgment === "Processing" || c.stageLabel === "Evaluating Candidate"
        || ["queued", "running", "failed"].includes(c.processingStatus ?? "");
  }
}

export function countIn(candidates: CanonicalCandidate[], view: ViewKey): number {
  return candidates.filter((c) => inView(c, view)).length;
}
