import { describe, it, expect } from "vitest";
import { attentionReason, displayLabel, invitationActivity, statusLabel, toCanonical, toCanonicalFromDetails } from "./canonical-state";
import * as api from "./api";
import { inView } from "./candidate-views";

describe("Canonical State Transformation", () => {
  it("maps Lane 1 (Strongly Recommended) correctly", () => {
    const rawApp: api.ApplicationListOut = {
      application_id: "app-lane-1",
      hiring_goal_id: "goal-1",
      candidate: { name: "Bob Jones", function: "Frontend Engineer" },
      stage: "applied",
      judgment: "promising",
      lane: "1",
      eligibility: "eligible",
      attention: false,
      explanation: "Core requirements satisfied",
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    const canonical = toCanonical(rawApp);
    expect(canonical.lane).toBe("1");
    expect(canonical.judgment).toBe("Strongly Recommended");
    expect(canonical.displayName).toBe("Bob Jones");
    expect(canonical.displayFunction).toBe("Frontend Engineer");
  });

  it("maps Lane 2 (Needs Investigation) correctly", () => {
    const rawApp: api.ApplicationListOut = {
      application_id: "app-lane-2",
      candidate: { name: "Charlie Day", function: "Backend Engineer" },
      stage: "applied",
      judgment: "needs_investigation",
      lane: "2",
      eligibility: "pending",
      attention: false,
      explanation: "Awaiting candidate response",
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    const canonical = toCanonical(rawApp);
    expect(canonical.lane).toBe("2");
    expect(canonical.judgment).toBe("Needs Investigation");
  });

  it("maps Lane 3 (Not a match) correctly when supported by decision", () => {
    const rawApp: api.ApplicationListOut = {
      application_id: "app-lane-3",
      hiring_goal_id: "goal-1",
      candidate: { name: "Alice Smith", function: "Backend Engineer" },
      stage: "applied",
      judgment: "not_relevant",
      lane: "3",
      eligibility: "ineligible",
      attention: false,
      explanation: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    const canonical = toCanonical(rawApp);
    expect(canonical.lane).toBe("3");
    expect(canonical.judgment).toBe("Not a match");
    expect(canonical.needsAttention).toBe(false);
  });

  it("maps Lane 4 (Recruiter Review) distinctly from Lane 1", () => {
    const rawApp: api.ApplicationListOut = {
      application_id: "app-lane-4",
      hiring_goal_id: "goal-1",
      candidate: { name: "Elena Rostova", function: "Staff Engineer" },
      stage: "applied",
      judgment: "review",
      lane: "4",
      eligibility: "eligible",
      attention: true,
      explanation: "Mandatory criteria satisfied, preferred qualifications need judgment",
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    const canonical = toCanonical(rawApp);
    expect(canonical.lane).toBe("4");
    expect(canonical.judgment).toBe("Recruiter Review");
    expect(canonical.needsAttention).toBe(true);
  });

  it("maps Lane 5 (Hold / Stalled) distinctly from Lane 2 (Needs Investigation)", () => {
    const rawApp: api.ApplicationListOut = {
      application_id: "app-lane-5",
      hiring_goal_id: "goal-1",
      candidate: { name: "Alex Chen", function: "Senior Infrastructure Engineer" },
      stage: "applied",
      judgment: "hold",
      lane: "5",
      eligibility: "pending",
      attention: false,
      explanation: "Screening completed with residual ambiguity",
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    const canonical = toCanonical(rawApp);
    expect(canonical.lane).toBe("5");
    expect(canonical.judgment).toBe("Hold / Stalled");
    expect(canonical.judgment).not.toBe("Needs Investigation");
    expect(statusLabel(canonical)).toBe("Still open");
    expect(canonical.lastActivityText).toBe("Still open: something important isn't settled yet.");
  });

  it("handles unclassified / processing candidates without forcing into a lane", () => {
    const rawApp: api.ApplicationListOut = {
      application_id: "app-processing",
      hiring_goal_id: "goal-1",
      candidate: { name: "New Applicant", function: null },
      stage: "applied",
      judgment: null,
      lane: null,
      eligibility: "pending",
      attention: false,
      explanation: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    const canonical = toCanonical(rawApp);
    expect(canonical.lane).toBeNull();
    expect(canonical.judgment).toBe("Processing");
    // An unknown function is left blank, never filled with a placeholder.
    expect(canonical.displayFunction).toBe("");
  });

  it("prioritizes attention flag over activity text", () => {
    const rawApp: api.ApplicationListOut = {
      application_id: "app-att",
      candidate: { name: "Charlie Day", function: null },
      stage: "applied",
      judgment: "needs_investigation",
      lane: "2",
      eligibility: "pending",
      attention: true,
      explanation: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    const canonical = toCanonical(rawApp);
    expect(canonical.needsAttention).toBe(true);
    // Without a reason from the server the text is still a request, not a status.
    expect(canonical.lastActivityText).toBe("Needs your decision.");

    const withReason = toCanonical({ ...rawApp, attention_kind: "screening_approval", attention_title: "Approve screening question" });
    expect(withReason.lastActivityText).toBe("I drafted a screening question. Approve or decline it.");

    const unknownKind = toCanonical({ ...rawApp, attention_kind: "something_new", attention_title: "Check the salary note" });
    expect(unknownKind.lastActivityText).toBe("Check the salary note.");
  });

  it("shows an unreadable resume as couldn't read, named by its file, never as processing", () => {
    const canonical = toCanonical({
      application_id: "app-scan",
      candidate: { name: null, function: null },
      stage: "applied",
      judgment: null,
      lane: null,
      eligibility: "pending",
      attention: true,
      attention_kind: "unreadable_resume",
      attention_title: "Resume could not be read",
      explanation: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      processing_status: "completed",
      resume_status: "unreadable",
      resume_filename: "scan-2024.pdf",
    } as api.ApplicationListOut);
    expect(canonical.displayName).toBe("scan-2024.pdf (name not read)");
    // Nobody put them on hold and the assistant has read nothing: the list says so.
    expect(canonical.judgment).toBe("Couldn't read");
    expect(canonical.lane).toBeNull();
    expect(displayLabel(canonical.judgment)).toBe("Couldn't read");
    expect(inView(canonical, "hold")).toBe(false);
    expect(inView({ ...canonical, stageLabel: "Awaiting Investigation" }, "investigating")).toBe(false);
    expect(canonical.lastActivityText).toBe("Resume couldn't be read. Open the file to check it.");
  });

  it("maps candidate detail view correctly for Lane 1 and Lane 5", () => {
    const appLane1: api.ApplicationOut = {
      candidate_id: "cand-1",
      application_id: "app-detail-1",
      hiring_goal_id: "goal-1",
      eligibility_status: "eligible",
      stage: "applied",
      waiting_for: "none",
      current_lane: "1",
      name: "Dina Sample",
      email: "dina@example.com",
      source: "upload",
      pii_cleared: true,
      created_at: new Date().toISOString(),
    };

    const judgment1 = {
      decision_type: "promising",
      lane: "1",
      attention: false,
      function_state: { candidate_function: "Staff Architect" },
    };

    const canonical1 = toCanonicalFromDetails(appLane1, judgment1);
    expect(canonical1.displayName).toBe("Dina Sample");
    expect(canonical1.displayFunction).toBe("Staff Architect");
    expect(canonical1.lane).toBe("1");
    expect(canonical1.judgment).toBe("Strongly Recommended");

    const appLane5: api.ApplicationOut = {
      candidate_id: "cand-2",
      application_id: "app-detail-2",
      hiring_goal_id: "goal-1",
      eligibility_status: "pending",
      stage: "applied",
      waiting_for: "none",
      current_lane: "5",
      name: "Alex Chen",
      email: "alex@example.com",
      source: "upload",
      pii_cleared: true,
      created_at: new Date().toISOString(),
    };

    const judgment5 = {
      decision_type: "hold",
      lane: "5",
      attention: false,
      function_state: { candidate_function: "Lead Infrastructure Engineer" },
    };

    const canonical5 = toCanonicalFromDetails(appLane5, judgment5);
    expect(canonical5.lane).toBe("5");
    expect(canonical5.judgment).toBe("Hold / Stalled");
  });

  it.each(["nothing_to_read", "add_resume"])("someone with no resume is not read on their page either (%s)", (kind) => {
    const step = { phase: "new", phase_label: "New", who: "you", kind, label: "There is nothing to read yet.", action: "Add resume", since: null };
    const app = {
      candidate_id: "c", application_id: "a", hiring_goal_id: "g", eligibility_status: "pending", stage: "received", waiting_for: "none",
      current_lane: null, name: "Rory Whitlock", source: "spreadsheet", pii_cleared: true, resume_status: null, processing_status: null,
      created_at: new Date().toISOString(), next_step: step,
    } as unknown as api.ApplicationOut;
    expect(toCanonicalFromDetails(app, null).judgment).toBe("Not read");
    // Nor once the role has closed and nothing is asked for any more.
    expect(toCanonicalFromDetails({ ...app, next_step: { ...step, who: "nobody", kind: "role_closed", action: null } } as unknown as api.ApplicationOut, null).judgment).toBe("Not read");
    expect(toCanonicalFromDetails({ ...app, processing_status: "running" }, null).judgment).toBe("Processing");
  });

  it("B10: the assistant's no is never worded as the recruiter's decision", () => {
    const canonical = toCanonical({
      application_id: "a", hiring_goal_id: "g", candidate: { name: "Alice Smith", function: null }, stage: "applied",
      stage_label: "Not Shortlisted", judgment: "not_relevant", lane: "3", eligibility: "ineligible", attention: false,
      explanation: null, created_at: new Date().toISOString(), updated_at: new Date().toISOString(),
    } as unknown as api.ApplicationListOut);
    expect(canonical.judgment).toBe("Not a match");
    expect(displayLabel(canonical.stageLabel)).toBe("Not decided yet");
  });

  it("maps workflow stage and shortlisting statuses correctly from list and details", () => {
    const rawApp: api.ApplicationListOut = {
      application_id: "app-stage-test",
      hiring_goal_id: "goal-1",
      candidate: { name: "Stage Tester", function: "Backend Engineer" },
      stage: "applied",
      stage_label: "Shortlisted",
      shortlisting_status: "shortlisted",
      shortlisting_label: "Shortlisted",
      investigation_status: "completed",
      judgment: "promising",
      lane: "1",
      eligibility: "eligible",
      attention: false,
      explanation: "Fully verified",
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    const canonical = toCanonical(rawApp);
    expect(canonical.stage).toBe("applied");
    expect(canonical.stageLabel).toBe("Shortlisted");
    expect(canonical.shortlistingStatus).toBe("shortlisted");
    expect(canonical.shortlistingLabel).toBe("Shortlisted");
    expect(canonical.investigationStatus).toBe("completed");

    const appOut: api.ApplicationOut = {
      candidate_id: "cand-detail-test",
      application_id: "app-stage-test",
      hiring_goal_id: "goal-1",
      eligibility_status: "eligible",
      stage: "applied",
      stage_label: "Ready for Shortlisting",
      shortlisting_status: "not_evaluated",
      shortlisting_label: "Ready for Evaluation",
      investigation_status: "completed",
      waiting_for: "none",
      current_lane: "2",
      name: "Detail Tester",
      email: "test@example.com",
      source: "upload",
      pii_cleared: true,
      created_at: new Date().toISOString(),
    };

    const canonicalFromDetail = toCanonicalFromDetails(appOut, null);
    expect(canonicalFromDetail.stage).toBe("applied");
    expect(canonicalFromDetail.stageLabel).toBe("Ready for Shortlisting");
    expect(canonicalFromDetail.shortlistingStatus).toBe("not_evaluated");
    expect(canonicalFromDetail.shortlistingLabel).toBe("Ready for Evaluation");
    expect(canonicalFromDetail.investigationStatus).toBe("completed");
    // Someone whose file couldn't be read is named on their page as they are in the list.
    expect(toCanonicalFromDetails({ ...appOut, name: null, resume_filename: "scan.pdf" }, null).displayName).toBe("scan.pdf (name not read)");
  });
});


describe("attentionReason for audit-added kinds", () => {
  it("tells the recruiter what to do, in their words", () => {
    expect(attentionReason("processing_failed")).toMatch(/couldn't finish reading/);
    expect(attentionReason("must_haves_open")).toMatch(/must-haves aren't established/);
    expect(attentionReason("screening_inconclusive")).toBe("A must-have is still open after their answer. Review it and decide.");
  });

  it("D32: someone found on LinkedIn who hasn't applied is 'Not yet applied' — no lane, no judgment", () => {
    const rawApp: api.ApplicationListOut = {
      application_id: "app-held",
      candidate: { name: "Asha Rao", function: null as any },
      stage: "sourced",
      stage_label: "Not yet applied",
      judgment: null,
      lane: null,
      eligibility: "pending",
      attention: false,
      explanation: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      invitation_state: "not_invited",
    };
    const c = toCanonical(rawApp);
    expect(c.judgment).toBe("Not yet applied");
    expect(c.lane).toBeNull();
    expect(c.lastActivityText).toMatch(/Not invited yet/);
    expect(toCanonical({ ...rawApp, invitation_state: "sent" }).lastActivityText).toMatch(/Invited to apply/);
    expect(invitationActivity("queued")).toMatch(/on its way/);
    expect(invitationActivity("not_sent")).toMatch(/wasn't sent/);
  });
});

describe("F-02: the assistant's view and the recruiter's decision are separate", () => {
  const step = (over: Partial<api.NextStep>): api.NextStep => ({
    phase: "shortlisted", phase_label: "Shortlisted", who: "you", kind: "schedule", label: "Shortlisted. No interview arranged yet.",
    action: "Schedule interview", since: null, ...over,
  });
  const decision = (action: api.RecruiterAction, label: string): api.StandingDecision => ({
    action, label, reason: "Spoke to them.", at: "2026-12-15T10:00:00Z", by: "Rina",
  });
  const base: api.ApplicationListOut = {
    application_id: "a", candidate: { name: "Asha", function: null }, stage: "applied", judgment: "progress", lane: "1",
    eligibility: "ineligible", attention: false, explanation: null, created_at: "2026-12-15T09:00:00Z", updated_at: "2026-12-15T09:00:00Z",
    stage_label: "Shortlisted by You", shortlisting_status: "shortlisted", shortlisting_label: "Shortlisted",
  };

  it("counts a decision as activity: the latest of the record and the step wins", () => {
    const at = (since: string | null) => toCanonical({ ...base, updated_at: "2026-12-15T06:00:00Z", next_step: step({ since }) }).updatedAt;
    expect(at("2026-12-15T07:00:00Z")).toBe("2026-12-15T07:00:00Z");
    expect(at("2026-12-14T07:00:00Z")).toBe("2026-12-15T06:00:00Z");
    expect(at(null)).toBe("2026-12-15T06:00:00Z");
    expect(toCanonical({ ...base, next_step: step({}), recruiter_decision: decision("hired", "Hired") }).updatedAt).toBe("2026-12-15T10:00:00Z");
  });

  it("an override keeps both: the assistant saw no match, the recruiter shortlisted", () => {
    const app = { ...base, twin_lane: "3", twin_judgment: "not_relevant", recruiter_decision: decision("advance", "Shortlisted"), next_step: step({}) };
    const listed = toCanonical(app);
    const detail = toCanonicalFromDetails(
      { ...(app as unknown as api.ApplicationOut), current_lane: "1", eligibility_status: "ineligible", waiting_for: "none", name: "Asha" },
      { lane: "1", decision_type: "progress", eligibility_status: "ineligible" },
    );
    for (const c of [listed, detail]) {
      expect(c.judgment).toBe("Not a match");
      expect(c.lane).toBe("3");
      expect(c.stageLabel).toBe("Shortlisted by You");
      expect(c.decision?.label).toBe("Shortlisted");
      expect(statusLabel(c)).toBe("Shortlisted");
      expect(c.needsAttention).toBe(true);
    }
  });

  it("a rejection never makes the assistant's strong match read as no match", () => {
    const c = toCanonical({
      ...base, lane: "3", judgment: "not_relevant", eligibility: "eligible", twin_lane: "1", twin_judgment: "progress",
      stage_label: "Not Progressing", recruiter_decision: decision("reject", "Not progressing"),
      next_step: step({ phase: "not_progressing", phase_label: "Not progressing", who: "nobody", kind: "role_closed", action: null }),
    });
    expect(c.judgment).toBe("Strongly Recommended");
    expect(statusLabel(c)).toBe("Not progressing");
  });

  it("a decision made without an assistant read is not called a match", () => {
    const c = toCanonical({ ...base, eligibility: "pending", twin_lane: null, recruiter_decision: decision("advance", "Shortlisted"), next_step: step({}) });
    expect(c.judgment).toBe("Not read");
  });

  it("F-06: an undecided strong match needs the recruiter", () => {
    const c = toCanonical({
      ...base, eligibility: "eligible", twin_lane: "1", twin_judgment: "progress", recruiter_decision: null, stage_label: "Ready for your decision",
      next_step: step({ phase: "new", phase_label: "New", kind: "decide", label: "Meets every must-have. Shortlist?", action: "Decide" }),
    });
    expect(c.needsAttention).toBe(true);
    expect(c.lastActivityText).toBe("Meets every must-have. Shortlist?");
    expect(statusLabel(c)).toBe("Strong match");
  });

  it("F-13: no screening is claimed when the server reports none", () => {
    expect(toCanonical({ ...base, twin_lane: "1" }).investigationStatus).toBe("not_started");
  });
});

describe("the assistant's view never reuses Needs you (problem 2)", () => {
  it("lane 4, must-haves met with fit to judge, is the recruiter's call", () => {
    expect(displayLabel("Recruiter Review")).toBe("Your call");
    expect(displayLabel("Needs Review")).toBe("Your call");
  });
});

describe("initialsOf", () => {
  it("leaves out a note in brackets, so an unread resume isn't 'A('", async () => {
    const { initialsOf } = await import("./canonical-state");
    expect(initialsOf("arjun.docx (name not read)")).toBe("A");
    expect(initialsOf("Arjun Mehta")).toBe("AM");
    expect(initialsOf("Unnamed candidate")).toBe("UC");
    expect(initialsOf("")).toBe("?");
  });
});
