import { describe, expect, it } from "vitest";
import { asView, inView, VIEW_LABELS } from "./candidate-views";
import { displayLabel, type CanonicalCandidate } from "./canonical-state";
import * as api from "./api";

const c = (over: Partial<CanonicalCandidate>, phase: api.NextStep["phase"] = "new"): CanonicalCandidate => ({
  judgment: "Strongly Recommended", lane: "1", decision: null, needsAttention: false, stageLabel: "x",
  nextStep: { phase, phase_label: phase, who: "nobody", kind: "done", label: "", action: null, since: null }, ...over,
}) as CanonicalCandidate;
const decided = (action: api.RecruiterAction) => ({ action, label: "", reason: "", at: "", by: null });

describe("candidate views", () => {
  it("F-06: needs you means exactly what the server says, not a lane", () => {
    expect(inView(c({ lane: "4", judgment: "Recruiter Review", needsAttention: false }), "needs_review")).toBe(false);
    expect(inView(c({ needsAttention: true }), "needs_review")).toBe(true);
  });

  it("strong match stays the assistant's view; a shortlisting doesn't make one", () => {
    const override = c({ lane: "3", judgment: "Not a match", decision: decided("advance"), shortlistingStatus: "shortlisted" }, "shortlisted");
    expect(inView(override, "recommended")).toBe(false);
    expect(inView(override, "not_match")).toBe(true);
    expect(inView(override, "shortlisted")).toBe(true);
  });

  it("follows a candidate through hiring", () => {
    expect(inView(c({}, "interviewing"), "interviewing")).toBe(true);
    expect(inView(c({}, "deciding"), "interviewing")).toBe(true);
    expect(inView(c({}, "offer"), "offer")).toBe(true);
    expect(inView(c({}, "hired"), "hired")).toBe(true);
    // B11: leaving was the candidate's choice, so they aren't listed as turned down.
    expect(inView(c({}, "withdrew"), "withdrew")).toBe(true);
    expect(inView(c({}, "withdrew"), "out")).toBe(false);
    expect(inView(c({}, "not_progressing"), "out")).toBe(true);
  });

  it("37: possible match counts everyone the assistant's read says it of, decided or not, as strong match does", () => {
    expect(inView(c({ lane: "2", judgment: "Needs Investigation" }), "investigating")).toBe(true);
    expect(inView(c({ lane: "2", judgment: "Needs Investigation", decision: decided("reject") }, "not_progressing"), "investigating")).toBe(true);
    // Shortlisted meanwhile, with a strong read: only the read decides which of these lists they are in.
    expect(inView(c({ decision: decided("advance"), stageLabel: "Awaiting Candidate" }, "shortlisted"), "investigating")).toBe(false);
  });

  it("someone still being read is counted under Reading, never as a possible match", () => {
    // Seen in the first-run walk: "Possible match 4 · Reading 4" while all four resumes were being read.
    const reading = c({ lane: null, judgment: "Needs Investigation", stageLabel: "Processing Evidence", processingStatus: "running" } as never);
    expect(inView(reading, "processing")).toBe(true);
    expect(inView(reading, "investigating")).toBe(false);
  });

  it("D95: On hold is only who you put on hold; Still open is the assistant's read", () => {
    const unsettled = c({ lane: "5", judgment: "Hold / Stalled" });
    expect(inView(unsettled, "still_open")).toBe(true);
    expect(inView(unsettled, "hold")).toBe(false);
    const held = c({ decision: decided("hold") }, "on_hold");
    expect(inView(held, "hold")).toBe(true);
    expect(inView(held, "still_open")).toBe(false);
    expect(VIEW_LABELS.still_open).toBe("Still open");
    expect(VIEW_LABELS.hold).toBe("On hold");
    expect(displayLabel("Hold / Stalled")).toBe("Still open");
  });

  it("ignores a view it doesn't know", () => {
    expect(asView("needs_review")).toBe("needs_review");
    expect(asView("nonsense")).toBe("all");
    expect(asView(null)).toBe("all");
  });
});
