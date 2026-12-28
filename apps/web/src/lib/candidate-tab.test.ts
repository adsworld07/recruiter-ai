import { describe, expect, it } from "vitest";
import type { NextStep } from "@/lib/api";
import { tabForStep } from "./candidate-tab";

const step = (kind: string, who: NextStep["who"] = "you"): NextStep =>
  ({ phase: "new", phase_label: "", who, kind, label: "", action: null, since: null });

describe("the tab a candidate opens on", () => {
  it("opens on the evidence when the next step is a decision", () => {
    expect(tabForStep(step("decide"))).toBe("Requirements");
    expect(tabForStep(step("reviewer_question"))).toBe("Requirements");
    expect(tabForStep(null)).toBe("Requirements");
  });
  it("opens on Screening when a question waits for approval or an answer", () => {
    expect(tabForStep(step("screening_approval"))).toBe("Screening");
    expect(tabForStep(step("answer_question", "candidate"))).toBe("Screening");
  });
  it("opens on Interviews when an interview is due, open or waiting for feedback", () => {
    for (const k of ["schedule", "send_invitation", "choose_time", "interview_booked", "feedback_due", "cancel_interview"])
      expect(tabForStep(step(k))).toBe("Interviews");
  });
  it("opens on Messages when an email waits", () => {
    expect(tabForStep(step("message_draft"))).toBe("Messages");
    expect(tabForStep(step("message_failed"))).toBe("Messages");
    expect(tabForStep(step("message_bounced"))).toBe("Messages");
  });
  it("opens on Screening when the email that failed or bounced is the screening question", () => {
    for (const [kind, label] of [
      ["message_failed", "The screening question was not sent."],
      ["message_bounced", "The screening question bounced, so they never got it. Check their email address."],
      ["message_unconfirmed", "It isn't known whether the screening question was delivered."],
    ]) expect(tabForStep({ ...step(kind), label })).toBe("Screening");
    expect(tabForStep({ ...step("message_failed"), label: "The rejection email was not sent." })).toBe("Messages");
  });
  it("opens on the résumé when the résumé itself is the next step", () => {
    for (const k of ["unreadable_resume", "read_failed", "processing_failed", "nothing_to_read", "add_resume"])
      expect(tabForStep(step(k))).toBe("Resume");
  });
  it("opens on Screening for an unanswered or unsettled question, and Interviews for other times", () => {
    expect(tabForStep(step("screening_unanswered"))).toBe("Screening");
    expect(tabForStep(step("screening_inconclusive"))).toBe("Screening");
    expect(tabForStep(step("interview_times"))).toBe("Interviews");
  });
});
