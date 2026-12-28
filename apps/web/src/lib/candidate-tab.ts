import type { NextStep } from "@/lib/api";

export type CandidateSection = "Requirements" | "Interviews" | "Screening" | "Messages" | "Resume";

const INTERVIEWS = new Set([
  "schedule", "send_invitation", "record_time", "new_times", "no_reply", "choose_time", "interview_booked",
  "feedback_ask", "feedback_not_sent", "feedback_late", "feedback_due", "cancel_interview", "decide_after_interviews",
  "interview_times",
]);
const SCREENING = new Set(["screening_approval", "answer_question", "screening_unanswered", "screening_inconclusive"]);
// The résumé itself is the next step: it couldn't be read, or there is none yet to read.
const RESUME = new Set(["unreadable_resume", "read_failed", "processing_failed", "nothing_to_read", "add_resume"]);
const MESSAGES = new Set(["message_draft", "message_unconfirmed", "message_failed", "message_bounced"]);

/** The tab a candidate opens on: where their next step is done. Requirements
 * (the evidence) unless the next move is an interview, a screening question,
 * an email or the résumé itself. The recruiter can always switch. */
export function tabForStep(step: NextStep | null | undefined): CandidateSection {
  const kind = step?.kind ?? "";
  if (INTERVIEWS.has(kind)) return "Interviews";
  if (SCREENING.has(kind)) return "Screening";
  // The screening question is an email too, but it is read and handled on Screening.
  if (MESSAGES.has(kind)) return /screening question/i.test(step?.label ?? "") ? "Screening" : "Messages";
  if (RESUME.has(kind)) return "Resume";
  return "Requirements";
}
