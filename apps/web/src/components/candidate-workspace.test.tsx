/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import CandidateWorkspace, { investigationStatusLabel, screeningLine } from "./candidate-workspace";
import * as api from "@/lib/api";
import { announcePeopleChanged } from "@/lib/messages-events";

vi.mock("@/lib/api", async (original) => ({
  // Anything not named below rejects instead of reaching the network.
  ...Object.fromEntries(Object.entries(await original<object>()).map(([k, v]) => [k, typeof v === "function" ? vi.fn().mockRejectedValue(new Error(k)) : v])),
  getApplication: vi.fn(),
  getHiringGoal: vi.fn(),
  getJudgment: vi.fn(),
  getEvidence: vi.fn(),
  getTimeline: vi.fn(),
  getInvestigationReport: vi.fn(),
  listScreeningCommunications: vi.fn().mockResolvedValue([]),
  listMessages: vi.fn().mockResolvedValue([]),
  listDecisions: vi.fn().mockResolvedValue([]),
  getApplicationResume: vi.fn(),
  fetchResumeBlob: vi.fn(),
  getResumeDownloadUrl: vi.fn(),
  getResumeFileUrl: vi.fn(),
  getStory: vi.fn().mockResolvedValue(null),
  getUiPreferences: vi.fn().mockResolvedValue({ evidence_auto_expand: true }),
}));

describe("CandidateWorkspace", () => {
  const originalCreateObjectURL = window.URL.createObjectURL;
  const originalRevokeObjectURL = window.URL.revokeObjectURL;

  beforeEach(() => {
    vi.clearAllMocks();
    window.URL.createObjectURL = vi.fn(() => "blob:mock-pdf-url");
    window.URL.revokeObjectURL = vi.fn();

    vi.mocked(api.getApplication).mockResolvedValue({
      candidate_id: "cand-1",
      application_id: "app-1",
      hiring_goal_id: "goal-1",
      eligibility_status: "eligible",
      stage: "evaluated",
      stage_label: "Shortlisted",
      waiting_for: "none",
      current_lane: "lane_1",
      name: "Asha Testcase",
      email: "aditya@example.com",
      source: "upload",
      pii_cleared: false,
      created_at: new Date().toISOString(),
    });

    vi.mocked(api.getHiringGoal).mockResolvedValue({
      id: "goal-1",
      title: "Senior Backend Engineer",
      description_raw: "Job description",
      status: "published",
      target_hires: 1,
      intent_version: 1,
      requirements_version: 1,
      policy_version: 1,
      requirements: [],
      ideal_candidate: null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });

    vi.mocked(api.getJudgment).mockResolvedValue({
      summary: { text: "Candidate has strong backend architecture evidence." },
      recommendation: "Strongly Recommended",
      characteristics: [],
    });

    vi.mocked(api.getEvidence).mockResolvedValue([]);
    vi.mocked(api.getTimeline).mockResolvedValue([]);
    vi.mocked(api.getInvestigationReport).mockResolvedValue(null);

    vi.mocked(api.getApplicationResume).mockResolvedValue({
      has_resume: true,
      filename: "Asha_Testcase_Resume.pdf",
      mime_type: "application/pdf",
      file_size: 86673,
      preview_type: "pdf",
    });

    vi.mocked(api.fetchResumeBlob).mockResolvedValue(new Blob(["pdf bytes"]));
  });

  it("dates the assistant's read by when it was written, not by later events", async () => {
    vi.mocked(api.getJudgment).mockResolvedValue({ summary: { text: "Strong.", at: "2026-12-10T06:30:00Z" } });
    vi.mocked(api.getTimeline).mockResolvedValue([{ id: "e", event_type: "Feedback requested", summary: "x", created_at: "2026-12-15T06:30:00Z" }] as never);
    render(<CandidateWorkspace applicationId="app-1" />);
    expect((await screen.findByText(/^Written /)).textContent).toContain("Dec 10");
  });

  it("F2: someone whose file couldn't be read is not described as missing the must-haves", async () => {
    const base = await api.getApplication("app-1");
    vi.mocked(api.getApplication).mockResolvedValue({ ...base, resume_status: "unreadable" });
    vi.mocked(api.getJudgment).mockResolvedValue(null as never);
    vi.mocked(api.getStory).mockResolvedValueOnce({ read: "", recommendations: [], open: ["Python"], requirements: [
      { requirement_id: "r1", name: "Python", importance: "must_have", state: null, verdict: "open", resume: [], answers: [], ratings: [], said: [] }] });
    render(<CandidateWorkspace applicationId="app-1" />);
    expect(await screen.findByText("I couldn't read this resume, so I haven't judged them.")).toBeInTheDocument();
    expect(await screen.findByText("I haven't read their resume.")).toBeInTheDocument();
    expect(screen.queryByText(/don't show|doesn't show|Nothing on the resume settles/)).toBeNull();
  });

  it("185: someone with no resume is not read, even once the role has closed: no verdict, no gaps", async () => {
    const base = await api.getApplication("app-1");
    vi.mocked(api.getApplication).mockResolvedValue({ ...base, stage: "received", stage_label: "Needs Review", current_lane: null, eligibility_status: "pending",
      shortlisting_status: "needs_review", resume_status: null, processing_status: null,
      next_step: { phase: "new", phase_label: "New", who: "nobody", kind: "role_closed", label: "This role is closed.", action: null, since: null } });
    vi.mocked(api.getJudgment).mockResolvedValue(null as never);
    vi.mocked(api.getStory).mockResolvedValueOnce({ read: "", recommendations: [], open: ["Python"], requirements: [
      { requirement_id: "r1", name: "Python", importance: "must_have", state: null, verdict: "open", resume: [], answers: [], ratings: [], said: [] }] });
    render(<CandidateWorkspace applicationId="app-1" />);
    expect(await screen.findByText("There is no resume on file, so I haven't judged them.")).toBeInTheDocument();
    expect(screen.queryByText(/don't show|doesn't show|Nothing on the resume settles|^Your call$|^Reading$/)).toBeNull();
  });

  it("186: someone whose data was erased is said to be erased, and nobody is asked to name them again", async () => {
    const base = await api.getApplication("app-1");
    vi.mocked(api.getApplication).mockResolvedValue({ ...base, name: null, email: null, pii_cleared: true, resume_filename: "[erased]", stage_label: "Awaiting Investigation", current_lane: "2",
      next_step: { phase: "new", phase_label: "New", who: "nobody", kind: "erased", label: "This person's data was erased.", action: null, since: null } });
    vi.mocked(api.getStory).mockResolvedValueOnce({ read: "", recommendations: [], open: [], requirements: [
      { requirement_id: "r1", name: "Python", importance: "must_have", state: "supported", verdict: "shown", resume: [], answers: [], ratings: [], said: [] }] });
    render(<CandidateWorkspace applicationId="app-1" />);
    expect(await screen.findByRole("heading", { name: "Erased person" })).toBeInTheDocument();
    expect(await screen.findByText(/^They meet the must-have, Python\./)).toBeInTheDocument();
    expect(screen.queryByText(/Add name|Add email|No email on|name not read|^Queued$/)).toBeNull();
  });

  it("F-02: an override shows the decision, the assistant's read and what is next, each as itself", async () => {
    const base = await api.getApplication("app-1");
    vi.mocked(api.getApplication).mockResolvedValue({
      ...base, current_lane: "1", twin_lane: "3", twin_judgment: "not_relevant",
      recruiter_decision: { action: "advance", label: "Shortlisted", reason: "Spoke to them", at: "2026-12-15T00:00:00Z", by: "Rina" },
      next_step: { phase: "shortlisted", phase_label: "Shortlisted", who: "you", kind: "schedule", label: "Shortlisted. No interview arranged yet.", action: "Schedule interview", since: null },
    });
    render(<CandidateWorkspace applicationId="app-1" />);
    expect(await screen.findByText((_, el) => /^AI assessment: Not a match/.test(el?.textContent ?? "") && !!el?.querySelector(".assistant-label"))).toBeInTheDocument();
    expect(screen.getByText("Shortlisted", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText(/^Shortlisted. Pick a time and I'll draft the invitation to /, { selector: ".step-next" })).toBeInTheDocument();
  });

  it("B-09: while someone is being read it asks one question, and loads the rest only when that changes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const reading = { ...(await api.getApplication("app-1")), stage_label: "Evaluating Candidate", shortlisting_status: "evaluating", current_lane: null };
      vi.mocked(api.getApplication).mockResolvedValue(reading);
      vi.mocked(api.getJudgment).mockResolvedValue(null);
      render(<CandidateWorkspace applicationId="app-1" />);
      await screen.findByText("Asha Testcase");
      const before = vi.mocked(api.getTimeline).mock.calls.length;
      await vi.advanceTimersByTimeAsync(9500);
      expect(vi.mocked(api.getApplication).mock.calls.length).toBeGreaterThanOrEqual(3);
      expect(vi.mocked(api.getTimeline).mock.calls.length).toBe(before);
      vi.mocked(api.getApplication).mockResolvedValue({ ...reading, stage_label: "Needs Review", shortlisting_status: "needs_review", current_lane: "4" });
      await vi.advanceTimersByTimeAsync(3500);
      expect(vi.mocked(api.getTimeline).mock.calls.length).toBe(before + 1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("242: a time the candidate picked shows when I come back to the page, or while it is open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const step = (label: string) => ({ phase: "interviewing", phase_label: "Interviewing", who: "candidate", kind: "interview", label, action: null, since: null }) as never;
      const waiting = { ...(await api.getApplication("app-1")), stage_label: "Shortlisted", shortlisting_status: "shortlisted", current_lane: "1", next_step: step("Choosing a time for the first interview.") };
      const interview = (status: string) => [{ id: "i1", application_id: "app-1", interview_type: "First interview", status, status_text: "", duration_minutes: 45,
        timezone: "Asia/Kolkata", interviewer_name: "Rohan", slots: [], cancellation_state: null, confirmed_start: null }] as never;
      vi.mocked(api.getApplication).mockResolvedValue(waiting);
      vi.mocked(api.listInterviews).mockResolvedValue(interview("proposed"));
      render(<CandidateWorkspace applicationId="app-1" />);
      await screen.findByText("Asha Testcase");
      await waitFor(() => expect(api.listInterviews).toHaveBeenCalled());
      const loads = () => vi.mocked(api.getTimeline).mock.calls.length;
      const before = loads();
      // Nothing happened: nothing on the page is asked for again, so nothing I am typing is touched.
      document.dispatchEvent(new Event("visibilitychange"));
      await vi.advanceTimersByTimeAsync(100);
      expect(loads()).toBe(before);
      await vi.advanceTimersByTimeAsync(6000);
      expect(screen.getByText("Proposed")).toBeInTheDocument();
      vi.mocked(api.listInterviews).mockResolvedValue(interview("confirmed"));
      vi.mocked(api.getApplication).mockResolvedValue({ ...waiting, next_step: step("Interview on Mon 28 Dec, 13:00.") });
      document.dispatchEvent(new Event("visibilitychange"));
      await vi.advanceTimersByTimeAsync(200);
      expect(loads()).toBe(before + 1);
      expect(await screen.findByText("Confirmed")).toBeInTheDocument(); // the interview's own card too
      // Left open, never touched.
      vi.mocked(api.getApplication).mockResolvedValue({ ...waiting, next_step: step("Asked for other times.") });
      await vi.advanceTimersByTimeAsync(31000);
      expect(loads()).toBe(before + 2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the phone number under the name, ready to call", async () => {
    const base = await api.getApplication("app-1");
    vi.mocked(api.getApplication).mockResolvedValue({ ...base, phone: "+91 98765 43210" });
    render(<CandidateWorkspace applicationId="app-1" />);
    expect(await screen.findByRole("link", { name: "+91 98765 43210" })).toHaveAttribute("href", "tel:+91 98765 43210");
  });

  it("B-09: shows every source for a requirement on the first page", async () => {
    vi.mocked(api.getStory).mockResolvedValueOnce({
      read: "Shown: Kafka.", open: [], recommendations: [],
      requirements: [{ requirement_id: "r", name: "Kafka", importance: "must_have", state: "supported", verdict: "shown", resume: ["Ran Kafka"], answers: [],
        ratings: [{ interviewer: "Harper", rating: 4, label: "Strong", note: "" }], said: [] }] });
    render(<CandidateWorkspace applicationId="app-1" />);
    expect(await screen.findByText("Harper: Strong")).toBeInTheDocument();
    expect(screen.getByText("Ran Kafka")).toBeInTheDocument();
  });

  it("problem 5: the assistant's read is one plain paragraph, its note is one click away, and Activity does not repeat it", async () => {
    const note = "Recommended for the shortlist. Shown in the resume: Kafka, Python and five years of backend work.";
    vi.mocked(api.getJudgment).mockResolvedValue({ summary: { text: `The candidate provides strong evidence for 2 requirements. ${note}` } });
    vi.mocked(api.getStory).mockResolvedValueOnce({
      read: "", open: [], recommendations: [],
      requirements: [
        { requirement_id: "r1", name: "Kafka", importance: "must_have", state: "supported", verdict: "shown", resume: ["Ran Kafka"], answers: [], ratings: [], said: [] },
        { requirement_id: "r2", name: "Payments", importance: "must_have", state: null, verdict: "open", resume: [], answers: [], ratings: [], said: [] },
      ] });
    vi.mocked(api.getTimeline).mockResolvedValue([
      { id: "d", title: "Decision Updated", why: note, created_at: "2026-12-15T06:30:00Z" },
      { id: "c", title: "Candidate Received", why: "Resume received.", created_at: "2026-12-15T06:00:00Z" },
    ] as never);
    render(<CandidateWorkspace applicationId="app-1" />);
    const read = await screen.findByText(/^Asha shows 1 of 2 must-haves: Kafka\. Nothing yet on Payments\./);
    expect(read).toHaveClass("cw-read-text");
    // The recorded note is kept, behind a disclosure.
    const more = screen.getByText("My full note");
    expect(more.tagName).toBe("SUMMARY");
    expect(more.closest("details")).not.toHaveAttribute("open");
    // Activity keeps the event and drops the repeated words; other lines stay.
    // An older row with no actor, under a title only the assistant writes, is said in its voice.
    expect(await screen.findByText("I updated my read")).toBeInTheDocument();
    expect(screen.getByText("Resume received.")).toBeInTheDocument();
    const said = [...document.querySelectorAll(".cw-vtimeline-desc")].map((e) => e.textContent);
    expect(said).not.toContain(note);
  });

  it("names the assistant's read the same way as the list, and says Needs you once", async () => {
    const base = await api.getApplication("app-1");
    vi.mocked(api.getApplication).mockResolvedValue({
      // As the sim API returns a person whose screening question awaits approval.
      ...base, stage: "applied", stage_label: "Needs Review", current_lane: "2", twin_lane: "2", twin_judgment: "needs_investigation",
      waiting_for: "recruiter", eligibility_status: "pending", shortlisting_status: "needs_review",
      next_step: { phase: "new", phase_label: "New", who: "you", kind: "screening_approval", label: "I drafted a screening question. It needs your approval.", action: "Review question", since: null },
    } as never);
    vi.mocked(api.getJudgment).mockResolvedValue({ lane: "2", decision_type: "needs_investigation", eligibility_status: "pending", summary: { text: "Read." } });
    render(<CandidateWorkspace applicationId="app-1" />);
    // Needs you once, then what the assistant already did (led by the assistant glyph) and the one action (ink): the same words as Home.
    expect(await screen.findByText("Needs you", { selector: ".needs-marker" })).toBeInTheDocument();
    expect(screen.getByText(/^I drafted one screening question for /, { selector: ".assistant-line > span" }).parentElement!.querySelector(".assistant-glyph")).not.toBeNull();
    expect(screen.getByText(/^Approve it and I'll send it to /, { selector: ".step-next" })).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("The assistant's screening question");
    expect(screen.getByText((_, el) => el?.textContent === "AI assessment: Possible match" && !!el.querySelector(".assistant-label"))).toBeInTheDocument();
    // No stage chip repeating that the recruiter is needed.
    expect(screen.queryByText("Your call")).toBeNull();
    expect(screen.queryByText("Needs Review")).toBeNull();
  });

  it("a strong match waiting on the recruiter has no 'Ready for you' chip beside Needs you", async () => {
    // Seen in the partner-ready first-run walk: "Ready for your decision" beside the Needs-you line.
    const base = await api.getApplication("app-1");
    vi.mocked(api.getApplication).mockResolvedValue({
      ...base, stage: "shortlisted", stage_label: "Ready for you", current_lane: "1", twin_lane: "1", twin_judgment: "progress",
      waiting_for: "recruiter", eligibility_status: "eligible", shortlisting_status: "shortlisted", current_decision_id: null,
      next_step: { phase: "new", phase_label: "New", who: "you", kind: "decide", label: "I read their resume. They meet every must-have.", action: "Decide", since: null },
    } as never);
    render(<CandidateWorkspace applicationId="app-1" />);
    expect(await screen.findByText("Needs you", { selector: ".needs-marker" })).toBeInTheDocument();
    expect(screen.queryByText("Ready for you")).toBeNull();
  });

  it("problem 4: Activity marks the assistant's own entries with the assistant glyph, with words; everyone else's keep a dot", async () => {
    vi.mocked(api.getTimeline).mockResolvedValue([
      { id: "t", title: "Role Fit Assessed", why: "Read against the requirements.", actor: "twin", created_at: "2026-12-15T06:30:00Z" },
      { id: "r", title: "Marked not progressing", why: "Rina: no Go.", actor: "recruiter", created_at: "2026-12-15T07:00:00Z" },
      { id: "u", title: "Applied", why: "From the job page.", actor: null, created_at: "2026-12-15T05:00:00Z" },
    ] as never);
    render(<CandidateWorkspace applicationId="app-1" />);
    const item = async (title: string) => (await screen.findByText(title)).closest(".cw-vtimeline-item")!;
    // In the assistant's own voice (A1b), still marked by the assistant glyph and with words.
    const assistant = await item("I read them against your requirements");
    expect(assistant).toHaveClass("cw-vtimeline-item--assistant");
    // The glyph takes the dot's place, decorative; the words say "Assistant".
    expect(assistant.querySelector(".assistant-glyph.cw-vtimeline-glyph")).toHaveAttribute("aria-hidden", "true");
    expect(assistant.querySelector(".cw-vtimeline-dot")).toBeNull();
    expect(assistant.querySelector(".cw-vtimeline-assistant-tag")!.textContent).toBe("Assistant · ");
    for (const other of [await item("Marked not progressing"), await item("Applied")]) {
      expect(other).not.toHaveClass("cw-vtimeline-item--assistant");
      expect(other.querySelector(".assistant-glyph, .cw-vtimeline-assistant-tag")).toBeNull();
      expect(other.querySelector(".cw-vtimeline-dot")).not.toBeNull();
    }
  });

  it("shows one tab's screen at a time", async () => {
    render(<CandidateWorkspace applicationId="app-1" />);
    await screen.findByText("Asha Testcase");
    for (const name of [/^Requirements/, /^Interviews/, /^Screening/, /^Messages/, /^Resume/]) {
      const tab = screen.getByRole("tab", { name });
      fireEvent.click(tab);
      expect(tab).toHaveAttribute("aria-selected", "true");
      // Hidden panels are out of the accessibility tree: exactly one is on screen.
      expect(screen.getAllByRole("tabpanel")).toHaveLength(1);
      expect(screen.getByRole("tabpanel")).toHaveAttribute("id", tab.getAttribute("aria-controls"));
    }
  });

  it("opens on the tab where the person's next step is done, and the recruiter's choice then stands", async () => {
    const base = await api.getApplication("app-1");
    vi.mocked(api.getApplication).mockResolvedValue({ ...base, next_step: { phase: "new", phase_label: "New", who: "you", kind: "screening_approval", label: "I drafted a screening question. It needs your approval.", action: "Review question", since: null } });
    render(<CandidateWorkspace applicationId="app-1" />);
    await screen.findByText("Asha Testcase");
    expect(screen.getByRole("tab", { name: "Screening" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: "Requirements" }));
    expect(screen.getByRole("tab", { name: "Requirements" })).toHaveAttribute("aria-selected", "true");
  });

  it("arrow keys on the tabs move between tabs, not between candidates", async () => {
    const changeCandidate = vi.fn();
    window.addEventListener("keydown", changeCandidate);
    render(<CandidateWorkspace applicationId="app-1" />);
    fireEvent.keyDown(await screen.findByRole("tab", { name: "Requirements" }), { key: "ArrowRight" });
    expect(screen.getByRole("tab", { name: "Interviews" })).toHaveFocus();
    expect(screen.getByRole("tab", { name: "Interviews" })).toHaveAttribute("aria-selected", "true");
    expect(changeCandidate).not.toHaveBeenCalled();
    window.removeEventListener("keydown", changeCandidate);
  });

  it("opens the resume beside the evidence, and puts the activity back when closed", async () => {
    render(<CandidateWorkspace applicationId="app-1" />);
    const button = await screen.findByRole("button", { name: "Open resume beside" });
    expect(api.getApplicationResume).not.toHaveBeenCalled();
    fireEvent.click(button);
    expect(await screen.findByText("Asha_Testcase_Resume.pdf")).toBeInTheDocument();
    expect(screen.getByText("Candidate has strong backend architecture evidence.")).toBeVisible();
    expect(screen.queryByLabelText("Candidate activity timeline")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Close resume" }));
    expect(screen.queryByText("Asha_Testcase_Resume.pdf")).toBeNull();
    expect(screen.getByLabelText("Candidate activity timeline")).toBeInTheDocument();
  });

  it("the Resume tab shows the resume on its own", async () => {
    render(<CandidateWorkspace applicationId="app-1" />);
    fireEvent.click(await screen.findByRole("tab", { name: "Resume" }));
    expect(await screen.findByText("Asha_Testcase_Resume.pdf")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Requirements" })).toBeNull();
  });
});

// T4: no surface may present an unsent screening question as delivered.
describe("CandidateWorkspace screening delivery accuracy", () => {
  const report = {
    application_id: "app-1",
    investigation_id: "inv-1",
    status: "waiting",
    purpose: "Clarify ownership",
    turns: [{ question: "Which services did you personally own?", response: "" }],
    findings: [],
    unresolved_uncertainties: [],
    recruiter_attention_needed: false,
    summary: "A screening question was prepared but has not been sent to the candidate.",
  };
  const comm = (delivery_state: api.ScreeningDeliveryState, status: string) => ({
    communication_id: "comm-1",
    investigation_id: "inv-1",
    status,
    delivery_state,
    candidate_name: "Synthetic Candidate",
    recipient_email: "synthetic@example.com",
    role_title: "Backend Engineer",
    question_id: "q-1",
    question: "Which services did you personally own?",
    requirement_name: null,
    reason: "Ownership unclear",
    error_detail: null,
    approved_by_user_id: null,
    approved_at: null,
    approved_recipient_email: null,
    declined_by_user_id: null,
    declined_at: null,
    sent_at: null,
  });

  it("does not show an unapproved question as a sent message", async () => {
    vi.mocked(api.getInvestigationReport).mockResolvedValue(report);
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([comm("awaiting_approval", "pending_approval")]);
    render(<CandidateWorkspace applicationId="app-1" />);
    const box = await screen.findByRole("group", { name: "Screening question" });
    // One line in the assistant's voice, one action, and nothing that reads as sent.
    expect(box).toHaveTextContent("My question is drafted. Nothing is sent until you approve it.");
    expect(within(box).getAllByRole("button")).toHaveLength(1);
    expect(within(box).getByRole("button", { name: "Review the question" })).toBeInTheDocument();
    expect(box).not.toHaveTextContent(/was prepared|awaiting your approval|waiting for the answer/i);
    expect(screen.queryByText("Awaiting candidate response")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /^Messages/ }));
    const messages = within(screen.getByRole("tabpanel"));
    expect(messages.queryByText("Which services did you personally own?")).not.toBeInTheDocument();
    expect(messages.queryByText("Sent")).not.toBeInTheDocument();
    expect(screen.queryByText("Delivered & Read")).not.toBeInTheDocument();
  });

  it("shows the question as sent only after the email was sent", async () => {
    vi.mocked(api.getInvestigationReport).mockResolvedValue({
      ...report,
      summary: "The screening question was sent; waiting for the candidate's answer.",
    });
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([comm("sent", "sent")]);
    render(<CandidateWorkspace applicationId="app-1" />);
    expect(await screen.findByRole("group", { name: "Screening question" })).toHaveTextContent("I sent my question to Asha. I'm waiting for the answer.");
    fireEvent.click(screen.getByRole("tab", { name: /^Messages/ }));
    const messages = within(screen.getByRole("tabpanel"));
    expect(messages.getByText("Which services did you personally own?")).toBeInTheDocument();
    expect(messages.getByText("Sent")).toBeInTheDocument();
    // No reply is shown until the candidate actually answered.
    expect(screen.queryByText("Verified & Evaluated")).not.toBeInTheDocument();
  });

  it("76: a note or a decision recorded in the chat shows here without a reload", async () => {
    render(<CandidateWorkspace applicationId="app-1" />);
    await screen.findByRole("tab", { name: "Requirements" });
    const before = vi.mocked(api.getTimeline).mock.calls.length;
    announcePeopleChanged();
    await waitFor(() => expect(vi.mocked(api.getTimeline).mock.calls.length).toBe(before + 1));
  });

  it("61: Review invitation goes to where it is approved", async () => {
    const base = await api.getApplication("app-1");
    vi.mocked(api.getApplication).mockResolvedValue({ ...base, next_step: {
      phase: "new", phase_label: "New", who: "you", kind: "screening_approval", label: "I drafted a screening question.", action: "Approve question", since: null } });
    render(<CandidateWorkspace applicationId="app-1" />);
    fireEvent.click(await screen.findByRole("tab", { name: "Requirements" }));
    fireEvent.click(await screen.findByRole("button", { name: "Review question" }));
    expect(screen.getByRole("tab", { name: "Screening" })).toHaveAttribute("aria-selected", "true");
  });
});

describe("screeningLine", () => {
  const SENT_WORDS = /I sent|waiting for the answer|answered/i;
  it.each([
    ["waiting", "awaiting_approval", "My question about Kubernetes is drafted. Nothing is sent until you approve it.", "Review the question"],
    ["waiting", "queued", "You approved my question about Kubernetes. It hasn't reached Priya yet.", "Open screening"],
    ["waiting", "approved_not_sent", "You approved my question about Kubernetes. It hasn't reached Priya yet.", "Open screening"],
    ["waiting", "sending", "You approved my question about Kubernetes. It hasn't reached Priya yet.", "Open screening"],
    ["waiting", "unconfirmed", "I can't confirm my question reached Priya, so I won't send it again on my own.", "Check delivery"],
    ["waiting", "not_sent", "My question about Kubernetes wasn't sent.", "Open screening"],
    ["waiting", "bounced", "My question bounced, so it never reached Priya. Check their email address.", "Check the address"],
    ["cancelled", "declined", "My question about Kubernetes wasn't sent.", "Open screening"],
    ["cancelled", null, "My question about Kubernetes wasn't sent.", "Open screening"],
    ["waiting", "legacy", "My question about Kubernetes wasn't sent.", "Open screening"],
    ["waiting", "sent", "I sent my question about Kubernetes to Priya. I'm waiting for the answer.", "Open screening"],
    ["completed", "sent", "Priya answered my question. I've read the answer against the requirements.", "Read the answer"],
  ] as const)("status %s + delivery %s -> %s", (status, delivery, text, action) => {
    const line = screeningLine(status, delivery, { name: "Priya Rao", checks: "Kubernetes" });
    expect(line.text).toBe(text);
    expect(line.action).toBe(action);
    // T4: only a sent question may read as contact.
    if (delivery !== "sent") expect(line.text).not.toMatch(SENT_WORDS);
    // First person, never "the assistant".
    expect(line.text).not.toMatch(/\bthe Assistant\b|\byour Assistant\b/i);
  });

  it("never guesses a name", () => {
    expect(screeningLine("cancelled", "declined", { name: "Candidate" }).text).toBe("My question wasn't sent.");
    expect(screeningLine("waiting", "awaiting_approval").text).toBe("My question is drafted. Nothing is sent until you approve it.");
  });
});

describe("investigationStatusLabel", () => {
  it.each([
    ["waiting", "waiting", "awaiting_approval", "Awaiting your approval"],
    ["waiting", "waiting", "queued", "Approved, not yet sent"],
    ["waiting", "waiting", "approved_not_sent", "Approved, not yet sent"],
    ["waiting", "waiting", "sending", "Approved, not yet sent"],
    ["waiting", "waiting", "unconfirmed", "Delivery unconfirmed"],
    ["waiting", "waiting", "not_sent", "Not sent"],
    ["waiting", "waiting", "legacy", "Not sent"],
    ["cancelled", "waiting", "declined", "Not used"],
    ["cancelled", null, null, "Not used"],
    ["waiting", "waiting", "sent", "Awaiting candidate response"],
    ["completed", "completed", "sent", "Completed"],
    [null, "completed", null, "Completed"],
    ["executing", null, "sent", "In progress"],
    [null, null, null, "Not started"],
  ] as const)("report %s / canonical %s / delivery %s -> %s", (report, canonical, delivery, expected) => {
    expect(investigationStatusLabel(report, canonical, delivery)).toBe(expected);
  });

  it("never reports a pre-send question as awaiting the candidate", () => {
    const preSend = ["awaiting_approval", "queued", "approved_not_sent", "sending", "unconfirmed", "not_sent", "declined", "legacy"] as const;
    for (const delivery of preSend) {
      expect(investigationStatusLabel("waiting", "waiting", delivery)).not.toBe("Awaiting candidate response");
    }
  });
});
