import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { WorkspaceHeader } from "./workspace-header";
import { CandidatesTab } from "./candidates-tab";
import { AssistantTab } from "./assistant-tab";
import { CanonicalCandidate } from "@/lib/canonical-state";
import * as api from "@/lib/api";
import * as sapi from "@/lib/sourcing-api";

// Mock Assistant chat hook to avoid network streaming in tests
vi.mock("@/components/search-room-assistant/hooks/use-assistant-chat", () => ({
  useAssistantChat: () => ({
    state: { messages: [], isStreaming: false, isHydrating: false, error: null },
    sendMessage: vi.fn(),
    scrollRef: { current: null },
    startNewChat: vi.fn(),
  }),
}));

// Mock CandidateWorkspace component to isolate CandidatesTab unit testing
vi.mock("@/components/candidate-workspace", () => ({
  default: ({ applicationId, onClose, onChanged }: { applicationId: string; onClose?: () => void; onChanged?: () => void }) => (
    <div data-testid="mock-candidate-workspace">
      <span>Candidate Workspace {applicationId}</span>
      <button onClick={onChanged}>Decide in workspace</button>
      {onClose && <button onClick={onClose} aria-label="Close modal button">Close</button>}
    </div>
  ),
}));

const mockGoal: api.HiringGoalOut = {
  id: "test-goal-id-1",
  title: "Senior Backend Engineer",
  description_raw: "We need a Senior Backend Engineer...",
  status: "published",
  target_hires: 1,
  intent_version: 1,
  requirements_version: 1,
  policy_version: 1,
  role: {
    id: "role-1",
    function_label: "Software Engineering",
    seniority: "Senior",
    location: "Remote",
    summary: "Senior backend developer",
    structured: {},
  },
  requirements: [
    {
      id: "req-1",
      stable_id: "req-1-s",
      version: 1,
      name: "PostgreSQL & AWS Stack",
      description: "Proficient in postgres",
      importance: "must_have",
      type: "technical",
      evidence_needed: null,
      unknown_policy: null,
      adjacent_policy: null,
      function_hint: null,
      source: "explicit",
      confirmation_state: "confirmed",
    },
    {
      id: "req-2",
      stable_id: "req-2-s",
      version: 1,
      name: "Startup Experience",
      description: "Fast-paced experience",
      importance: "preferred",
      type: "experience",
      evidence_needed: null,
      unknown_policy: null,
      adjacent_policy: null,
      function_hint: null,
      source: "explicit",
      confirmation_state: "confirmed",
    },
  ],
  public_job: {
    id: "job-1",
    slug: "senior-backend-engineer-test",
    public_title: "Senior Backend Engineer",
    public_description: "Job description...",
    location: "Remote",
    work_mode: "remote",
    employment_type: "full_time",
    status: "published",
    application_form: [
      { id: "years_exp", label: "Years Experience", type: "number", required: false },
    ],
    published_at: "2026-10-28T12:00:00Z",
    closed_at: null,
  },
};

const mockCandidates: CanonicalCandidate[] = [
  {
    id: "cand-1",
    displayName: "Alice Developer",
    displayFunction: "Software Engineering",
    email: "alice@example.com",
    phone: "+12025550123",
    linkedinUrl: "https://linkedin.com/in/alicedev-sample-000",
    customAnswers: { years_exp: 7 },
    source: "manual",
    judgment: "Strongly Recommended",
    lane: "1",
    stage: "Shortlisted",
    stageLabel: "Shortlisted",
    shortlistingStatus: "shortlisted",
    shortlistingLabel: "Shortlisted",
    decision: null,
    nextStep: null,
    investigationStatus: "completed",
    needsAttention: false,
    lastActivityText: "Mandatory requirements satisfied.",
    createdAt: "2026-10-28T10:00:00Z",
    updatedAt: "2026-10-28T10:00:00Z",
    criteria: [
      {
        characteristic_id: "req-1",
        name: "PostgreSQL & AWS Stack",
        assessment: "Strong evidence",
        is_core: true,
      },
      {
        characteristic_id: "req-2",
        name: "Startup Experience",
        assessment: "Unknown",
        is_core: false,
      },
    ],
    raw: {} as any,
  },
  {
    id: "cand-2",
    displayName: "Bob Engineer",
    displayFunction: "Software Engineering",
    email: "bob@example.com",
    source: "career_site",
    judgment: "Needs Investigation",
    lane: "2",
    stage: "Awaiting Candidate",
    stageLabel: "Awaiting Candidate",
    shortlistingStatus: "not_evaluated",
    shortlistingLabel: "Pending Screening",
    decision: null,
    nextStep: null,
    investigationStatus: "waiting",
    needsAttention: true,
    lastActivityText: "Clarification required on infrastructure claims.",
    createdAt: "2026-10-28T11:00:00Z",
    updatedAt: "2026-10-28T11:00:00Z",
    criteria: [
      {
        characteristic_id: "req-1",
        name: "PostgreSQL & AWS Stack",
        assessment: "Related evidence",
        is_core: true,
      },
    ],
    raw: {} as any,
  },
];

// The table tests look people up by name; the "Needs you" list would name them twice.
const quietCandidates = mockCandidates.map((c) => ({ ...c, needsAttention: false }));

describe("WorkspaceHeader", () => {
  it("renders role title, candidate count, and active tab correctly", () => {
    const onTabChange = vi.fn();
    const onToggleScorecard = vi.fn();

    render(
      <WorkspaceHeader
        goal={mockGoal}
        assistantStatus="Working"
        candidateCount={mockCandidates.length}
        activeTab="assistant"
        onTabChange={onTabChange}
        scorecardOpen={false}
        onToggleScorecard={onToggleScorecard}
        onRequestCloseRole={vi.fn()}
        onRequestShareRole={vi.fn()}
      />
    );

    expect(screen.getByRole("heading", { level: 1, name: "Senior Backend Engineer" })).toBeInTheDocument();
    expect(screen.getByText("Live · Assistant reading")).toBeInTheDocument();
    expect(screen.getByText("Assistant")).toBeInTheDocument();
    expect(screen.getByText("Candidates")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();

    // Click Candidates tab
    fireEvent.click(screen.getByRole("tab", { name: /candidates/i }));
    expect(onTabChange).toHaveBeenCalledWith("candidates");

    // What to look for is one press away, under More
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "What to look for" }));
    expect(onToggleScorecard).toHaveBeenCalled();
  });

  const header = (goal: Partial<typeof mockGoal> & Record<string, unknown>) => {
    const on = { edit: vi.fn(), copy: vi.fn(), close: vi.fn() };
    render(
      <WorkspaceHeader
        goal={{ ...mockGoal, ...goal } as typeof mockGoal}
        assistantStatus="Up to date" candidateCount={2} activeTab="assistant" onTabChange={vi.fn()} scorecardOpen={false}
        onToggleScorecard={vi.fn()} onRequestCloseRole={on.close} onRequestShareRole={vi.fn()}
        onRequestEditJob={on.edit} onRequestCopyRole={on.copy}
      />
    );
    return on;
  };

  it("offers to edit, copy and close a live role", () => {
    const on = header({});
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Edit job page" }));
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy this role" }));
    expect(on.edit).toHaveBeenCalled();
    expect(on.copy).toHaveBeenCalled();
    expect(screen.queryByRole("menu")).toBeNull();
    // Closing is under More too, never beside the everyday buttons.
    expect(screen.queryByRole("button", { name: "Close role" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Close role" }));
    expect(on.close).toHaveBeenCalled();
  });

  it("says how a closed role ended, and can only be copied", () => {
    header({ status: "closed", close_outcome: "stopped", close_reason: "Budget cut" });
    expect(screen.getByText("Stopped")).toHaveAttribute("title", "Budget cut");
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["What to look for", "Copy this role"]);
    expect(screen.queryByRole("button", { name: "Close role" })).toBeNull();
  });
});

describe("AssistantTab", () => {
  it("renders AI assessment summary metrics and attention items", () => {
    const onSelectCandidate = vi.fn();
    const onNavigateToCandidates = vi.fn();

    render(
      <AssistantTab
        goal={mockGoal}
        candidates={mockCandidates}
        onSelectCandidate={onSelectCandidate}
        onNavigateToCandidates={onNavigateToCandidates}
      />
    );

    expect(screen.getByText(/AI assessment/i)).toBeInTheDocument();
    expect(screen.getByText(/1 strong match/i)).toBeInTheDocument();
    expect(screen.getByText(/1 person needs you/i)).toBeInTheDocument();

    // Attention item for Bob
    const bobElements = screen.getAllByText("Bob Engineer");
    expect(bobElements.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Clarification required/i)).toBeInTheDocument();

    // Click review on Bob
    fireEvent.click(bobElements[0]);
    expect(onSelectCandidate).toHaveBeenCalledWith("cand-2");
  });

  it("uses the list's words: possible match, never investigating", () => {
    const { container } = render(<AssistantTab goal={mockGoal} candidates={mockCandidates} onSelectCandidate={vi.fn()} onNavigateToCandidates={vi.fn()} />);
    expect(container.textContent).not.toMatch(/investigat/i);
  });

  it("renders clear state when no candidates need attention", () => {
    const clearCandidates = [mockCandidates[0]]; // only Alice, no attention

    render(
      <AssistantTab
        goal={mockGoal}
        candidates={clearCandidates}
        onSelectCandidate={vi.fn()}
        onNavigateToCandidates={vi.fn()}
      />
    );

    expect(screen.getByText("You're clear")).toBeInTheDocument();
    expect(
      screen.getByText(/Nothing needs you right now/i)
    ).toBeInTheDocument();
  });
});

describe("CandidatesTab", () => {
  it("renders candidates table, criteria badges, and handles filtering and search", () => {
    const onSelectCandidate = vi.fn();
    const onRefreshCandidates = vi.fn().mockResolvedValue(undefined);

    render(
      <CandidatesTab
        goal={mockGoal}
        candidates={quietCandidates}
        onSelectCandidate={onSelectCandidate}
        onRefreshCandidates={onRefreshCandidates}
      />
    );

    // No count beside the heading when nothing is filtered: the tab already says "Candidates 2" (assistant-voice, problem 2).
    expect(screen.queryByText(/\b2 of 2\b/)).toBeNull();
    expect(document.querySelector(".hw-cand-count-badge")).toBeNull();

    // S1 (D19): rediscovery entry point sits in the toolbar
    expect(screen.getByRole("button", { name: /People you know/ })).toBeInTheDocument();

    // Five columns, in recruiter words (problem 3)
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent).filter(Boolean)).toEqual(["Name", "Next step", "AI assessment", "Must-haves", "Pay and notice"]);

    // Table rows
    expect(screen.getByText("Alice Developer")).toBeInTheDocument();
    expect(screen.getByText("Bob Engineer")).toBeInTheDocument();

    // The assistant's view, in plain words
    expect(screen.getByText("Strong match", { selector: ".hw-rec-badge" })).toBeInTheDocument();
    expect(screen.getByText("Possible match", { selector: ".hw-rec-badge" })).toBeInTheDocument();

    // Must-haves as words, not a "1/1" score
    expect(screen.getByText("Meets 1 of 1")).toBeInTheDocument();
    expect(screen.getByText("None shown yet")).toBeInTheDocument();
    expect(screen.queryByText("1/1")).toBeNull();

    // The Stage column is still one toggle away, under Columns
    fireEvent.click(screen.getByRole("button", { name: "Columns" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Stage" }));
    expect(screen.getByText("Shortlisted")).toBeInTheDocument();
    expect(screen.getByText("Waiting on candidate")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Stage" }));
    fireEvent.click(screen.getByRole("button", { name: "Columns" }));

    // Search filter
    const searchInput = screen.getByRole("textbox", { name: "Search candidates" });
    fireEvent.change(searchInput, { target: { value: "Alice" } });
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    expect(screen.getByText("Alice Developer")).toBeInTheDocument();
    expect(screen.queryByText("Bob Engineer")).not.toBeInTheDocument();

    // Clear search: the count goes again, with the filter.
    fireEvent.change(searchInput, { target: { value: "" } });
    expect(screen.getByText("Bob Engineer")).toBeInTheDocument();
    expect(document.querySelector(".hw-cand-count-badge")).toBeNull();

    // Status view filter: "Strong match"
    fireEvent.click(screen.getByText("Strong match", { selector: ".hw-view-pill span" }));
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    expect(screen.getByText("Alice Developer")).toBeInTheDocument();
    expect(screen.queryByText("Bob Engineer")).not.toBeInTheDocument();

    // Row selection and bulk action bar
    const checkboxes = screen.getAllByRole("checkbox");
    fireEvent.click(checkboxes[1]); // select Alice
    expect(screen.getByText("1 candidate selected")).toBeInTheDocument();
    expect(screen.getByText("Export CSV")).toBeInTheDocument();
  });

  it("opens the record beside the list, with next and previous, when a candidate is selected", () => {
    const onSelectCandidate = vi.fn();
    const onRefreshCandidates = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <CandidatesTab
        goal={mockGoal}
        candidates={quietCandidates}
        selectedCandidateId="cand-1"
        onSelectCandidate={onSelectCandidate}
        onRefreshCandidates={onRefreshCandidates}
      />
    );

    // Modal dialog rendered
    const modal = screen.getByRole("dialog", { name: /^candidate details$/i });
    expect(modal).toBeInTheDocument();

    // Since cand-1 is first (strongest), there is a next person but no previous one
    expect(screen.getByLabelText("Next candidate")).toBeEnabled();
    expect(screen.getByLabelText("Previous candidate")).toBeDisabled();

    // Clicking next candidate triggers onSelectCandidate with cand-2
    fireEvent.click(screen.getByLabelText("Next candidate"));
    expect(onSelectCandidate).toHaveBeenCalledWith("cand-2");

    // Pressing Escape triggers closing
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onSelectCandidate).toHaveBeenCalledWith(null);

    // Re-render with cand-2 selected (second candidate)
    rerender(
      <CandidatesTab
        goal={mockGoal}
        candidates={quietCandidates}
        selectedCandidateId="cand-2"
        onSelectCandidate={onSelectCandidate}
        onRefreshCandidates={onRefreshCandidates}
      />
    );

    // Now previous candidate button exists
    expect(screen.getByLabelText("Previous candidate")).toBeEnabled();
    expect(screen.getByLabelText("Next candidate")).toBeDisabled();

    // Clicking previous candidate triggers onSelectCandidate with cand-1
    fireEvent.click(screen.getByLabelText("Previous candidate"));
    expect(onSelectCandidate).toHaveBeenCalledWith("cand-1");
  });

  it("renders expandable columns and application input fields (Phone, LinkedIn, Custom Questions)", () => {
    const onSelectCandidate = vi.fn();
    const onRefreshCandidates = vi.fn().mockResolvedValue(undefined);

    render(
      <CandidatesTab
        goal={mockGoal}
        candidates={quietCandidates}
        selectedCandidateId={null}
        onSelectCandidate={onSelectCandidate}
        onRefreshCandidates={onRefreshCandidates}
      />
    );

    // Contact details and form answers are one click away, so they don't push the next step off screen.
    expect(screen.queryByText("Phone")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Columns" }));
    fireEvent.click(screen.getByText("Show all"));
    fireEvent.click(screen.getByRole("button", { name: "Columns" }));
    expect(screen.getByText("Phone")).toBeInTheDocument();
    expect(screen.getByText("LinkedIn")).toBeInTheDocument();
    expect(screen.getByText("Years Experience")).toBeInTheDocument();

    // Verify candidate values for application inputs are rendered
    expect(screen.getByText("+12025550123")).toBeInTheDocument();
    expect(screen.getByText("alicedev-sample-000")).toBeInTheDocument();
    expect(screen.getByText("7")).toBeInTheDocument();

    // Verify fixed/sticky candidate column and checkbox classes
    const stickyCandidateHeader = document.querySelector(".th-col-candidate");
    expect(stickyCandidateHeader).toBeInTheDocument();
    const stickyCandidateCells = document.querySelectorAll(".td-col-candidate");
    expect(stickyCandidateCells.length).toBe(mockCandidates.length);

    const stickyCheckboxHeader = document.querySelector(".th-checkbox");
    expect(stickyCheckboxHeader).toBeInTheDocument();
    const stickyCheckboxCells = document.querySelectorAll(".td-checkbox");
    expect(stickyCheckboxCells.length).toBe(mockCandidates.length);

    // Verify column resize handles are present
    const resizers = document.querySelectorAll(".hw-col-resizer");
    expect(resizers.length).toBeGreaterThan(0);

    // Verify Columns customization button exists and toggles popover
    const columnsBtn = screen.getByRole("button", { name: /columns/i });
    expect(columnsBtn).toBeInTheDocument();

    fireEvent.click(columnsBtn);
    expect(screen.getByText("Visible columns")).toBeInTheDocument();
    expect(screen.getByText("Reset widths")).toBeInTheDocument();
    expect(screen.getByText("Show all")).toBeInTheDocument();
  });

  it("F-02: shows the recruiter's decision and the assistant's view side by side", () => {
    const overridden: CanonicalCandidate = {
      ...quietCandidates[0], judgment: "Not a match", lane: "3", needsAttention: true, lastActivityText: "Shortlisted. No interview arranged yet.",
      decision: { action: "advance", label: "Shortlisted", reason: "Spoke to them", at: "2026-12-15T00:00:00Z", by: "Rina" },
      nextStep: { phase: "shortlisted", phase_label: "Shortlisted", who: "you", kind: "schedule", label: "Shortlisted. No interview arranged yet.", action: "Schedule interview", since: null },
    };
    render(<CandidatesTab goal={mockGoal} candidates={[overridden]} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />);
    expect(screen.getByText("Shortlisted", { selector: ".hw-cand-stage" })).toBeInTheDocument();
    expect(screen.getByText("Not a match", { selector: ".hw-rec-badge" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Shortlisted 1$/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Needs you 1 person" })).toBeInTheDocument();
  });

  it("B-05: strongest first, and one click back to newest", () => {
    const people = [
      { ...quietCandidates[1], displayName: "Newer Question", createdAt: "2026-11-02T00:00:00Z" },
      { ...quietCandidates[0], displayName: "Older Strong", createdAt: "2026-10-01T00:00:00Z" }];
    render(<CandidatesTab goal={mockGoal} candidates={people} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />);
    const names = () => [...document.querySelectorAll(".hw-cand-name-btn")].map((e) => e.textContent);
    expect(names()).toEqual(["Older Strong", "Newer Question"]);
    fireEvent.change(screen.getByLabelText("Sort candidates"), { target: { value: "date_desc" } });
    expect(names()).toEqual(["Newer Question", "Older Strong"]);
  });

  it("keeps every row where it is while the pointer is on the list, and re-sorts after", () => {
    const person = (id: string, name: string, shown: boolean) => ({
      ...quietCandidates[0], id, displayName: name, lane: "1" as const, createdAt: "2026-10-01T00:00:00Z",
      criteria: [{ name: "Python", assessment: shown ? "Strong evidence" : "Unknown", is_core: true }] }) as (typeof quietCandidates)[number];
    const list = (people: typeof quietCandidates) => <CandidatesTab goal={mockGoal} candidates={people} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />;
    const names = () => [...document.querySelectorAll(".hw-cand-name-btn")].map((e) => e.textContent);
    const { rerender } = render(list([person("r", "Rahul", true), person("s", "Sneha", false)]));
    fireEvent.mouseEnter(document.querySelector("tbody")!);
    // Sneha's resume has been read since, a new person arrived, and Rahul's answer changed his.
    const after = [person("r", "Rahul", false), person("s", "Sneha", true), person("n", "New Person", true)];
    rerender(list(after));
    expect(names()).toEqual(["Rahul", "Sneha", "New Person"]);
    fireEvent.mouseLeave(document.querySelector("tbody")!);
    // Sneha and New Person are equally strong and were added at the same moment: the id decides (D52), the same on every visit.
    expect(names()).toEqual(["New Person", "Sneha", "Rahul"]);
  });

  it("doesn't push the list down while the pointer is on it", () => {
    const calm = { ...quietCandidates[0], needsAttention: false };
    const list = (c: typeof calm) => <CandidatesTab goal={mockGoal} candidates={[c]} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />;
    const { rerender } = render(list(calm));
    fireEvent.mouseEnter(document.querySelector("tbody")!);
    rerender(list({ ...calm, needsAttention: true }));
    expect(screen.queryByRole("heading", { name: /^Needs you/ })).toBeNull(); // it opens above the rows
    fireEvent.mouseLeave(document.querySelector("tbody")!);
    expect(screen.getByRole("heading", { name: "Needs you 1 person" })).toBeInTheDocument();
  });

  it("the file picker in Add candidates can be reached with Tab (found by the keyboard-only run)", () => {
    render(<CandidatesTab goal={mockGoal} candidates={quietCandidates} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} addRequested onAddHandled={vi.fn()} />);
    const input = screen.getByRole("dialog", { name: "Add candidates" }).querySelector<HTMLInputElement>('input[type="file"]')!;
    expect(input.style.display).not.toBe("none");
    expect(input).toHaveClass("sr-only");
    input.focus();
    expect(document.activeElement).toBe(input);
  });

  it("names the files that were already on the role, and says nothing changed", async () => {
    const upload = vi.spyOn(api, "uploadResumesBulk").mockResolvedValue({
      job_ids: ["j1"], rejected: [], duplicates: [{ filename: "rahul (1).pdf", candidate_name: "Rahul Deshpande" }, { filename: "b.pdf", candidate_name: null }] });
    // The header's Add candidates opens the window on this tab.
    const handled = vi.fn();
    render(<CandidatesTab goal={mockGoal} candidates={quietCandidates} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} addRequested onAddHandled={handled} />);
    expect(screen.getByRole("dialog", { name: "Add candidates" })).toBeInTheDocument();
    expect(handled).toHaveBeenCalledTimes(1);
    fireEvent.change(document.querySelector('input[type="file"][multiple]')!, { target: { files: [new File(["x"], "rahul (1).pdf")] } });
    fireEvent.click(screen.getByRole("button", { name: "Add and read" }));
    const said = await screen.findByText(/already on this role/);
    expect(said).toHaveTextContent("1 added. 2 were already on this role, so nothing changed for them: rahul (1).pdf (Rahul Deshpande); b.pdf");
    // Something was added, so the way out says Done (closing cancels nothing), and nothing is left to send.
    const dialog = screen.getByRole("dialog", { name: "Add candidates" });
    expect(within(dialog).getByRole("button", { name: "Done" })).toBeEnabled();
    expect(within(dialog).queryByRole("button", { name: "Cancel" })).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Add and read" })).toBeDisabled();
    upload.mockRestore();
  });

  it("says the list was downloaded, with the page's own words for where people came from", async () => {
    const made: Blob[] = [];
    const before = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
    URL.createObjectURL = vi.fn((b: Blob) => { made.push(b); return "blob:x"; }) as typeof URL.createObjectURL;
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    // The number written on the resume, which the list itself doesn't carry.
    const list = vi.spyOn(api, "listApplications").mockResolvedValue([
      { application_id: quietCandidates[1].id, candidate: { name: "A", phone: "07700 900201" } } as unknown as api.ApplicationListOut]);
    render(<CandidatesTab goal={mockGoal} candidates={quietCandidates} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Export to CSV" }));
    expect(await screen.findByText(/^Downloaded \d+ (person|people)\.$/)).toBeInTheDocument();
    expect(made).toHaveLength(1);
    expect(list).toHaveBeenCalledWith(mockGoal.id, { phones: true });
    expect(await made[0].text()).toContain("07700 900201");
    // Nothing is downloaded with a gap nobody was told about.
    list.mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getByRole("button", { name: "Export to CSV" }));
    expect(await screen.findByText("Couldn't prepare the download. Try again.")).toBeInTheDocument();
    expect(made).toHaveLength(1);
    list.mockRestore();
    click.mockRestore();
    URL.createObjectURL = before.create;
    URL.revokeObjectURL = before.revoke;
  });

  it("takes resumes and a spreadsheet in one choice: reads the resumes, then shows the spreadsheet's columns", async () => {
    const upload = vi.spyOn(api, "uploadResumesBulk").mockResolvedValue({ job_ids: ["j1", "j2"], rejected: [], duplicates: [] });
    const preview = vi.spyOn(api, "previewCandidateCsv").mockResolvedValue({
      headers: ["Name", "Email"], suggested_mapping: { name: "Name", email: "Email" },
      fields: [{ key: "name", label: "Name" }, { key: "email", label: "Email" }],
      sample: [{ Name: "Indu Rao", Email: "indu@example.com" }], row_count: 2, truncated: false, max_rows: 1000,
    });
    const importCsv = vi.spyOn(api, "importCandidateCsv");
    // The header's Add candidates opens the window on this tab.
    const handled = vi.fn();
    render(<CandidatesTab goal={mockGoal} candidates={quietCandidates} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} addRequested onAddHandled={handled} />);
    expect(screen.getByRole("dialog", { name: "Add candidates" })).toBeInTheDocument();
    expect(handled).toHaveBeenCalledTimes(1);
    const sheet = new File(["Name,Email"], "people.csv", { type: "text/csv" });
    const resumes = [new File(["x"], "a.pdf"), new File(["y"], "b.docx")];
    fireEvent.change(document.querySelector('input[type="file"][multiple]')!, { target: { files: [...resumes, sheet] } });
    expect(screen.getByText("2 resumes and 1 spreadsheet selected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add and read" }));
    await waitFor(() => expect(upload).toHaveBeenCalledWith(mockGoal.id, resumes, expect.any(Function)));
    expect(await screen.findByText("2 resumes added. I'm reading them now.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Import 2 rows" })).toBeInTheDocument();
    expect(preview).toHaveBeenCalledWith(mockGoal.id, sheet);
    expect(importCsv).not.toHaveBeenCalled(); // nobody from the spreadsheet is added until Import
    upload.mockRestore(); preview.mockRestore(); importCsv.mockRestore();
  });

  it("B-05, B-09: select people to decide together or see side by side", () => {
    render(<CandidatesTab goal={mockGoal} candidates={quietCandidates} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />);
    fireEvent.click(screen.getByLabelText("Select candidate Alice Developer"));
    expect(screen.getByRole("button", { name: "Shortlist" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Compare" })).toBeNull();
    fireEvent.click(screen.getByLabelText("Select candidate Bob Engineer"));
    expect(screen.getByRole("button", { name: "Compare" })).toBeInTheDocument();
  });

  it("a role with no one yet keeps where the job is posted to one line, opened on demand", async () => {
    vi.spyOn(sapi, "getDistribution").mockResolvedValue({
      status: "published", published: true, sources: [], total: 0,
      feeds: { enabled: false, linkedin_feed_url: null, indeed_feed_url: null, linkedin_company_id: null, can_manage: true },
      links: { direct: "https://app.example/jobs/x", linkedin: "l", naukri: "n", referral: "r", careers: "c", linkedin_share: "ls", whatsapp_share: "ws", email_share: "es" },
      naukri_text: "", drafts: { linkedin_post: "", whatsapp: "", email_subject: "", email_body: "", linkedin_job_title: "", linkedin_job_description: "" },
      google: { structured_data: true, valid_through: null, rich_results_test_url: "u" },
    } as unknown as sapi.DistributionOut);
    render(<CandidatesTab goal={mockGoal} candidates={[]} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />);
    const toggle = await screen.findByRole("button", { name: /Where this job is posted/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("No candidates yet")).toBeInTheDocument();
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
  });

  it("problem 2: the box says the sentence; the row says only Needs you, nowhere else", () => {
    const { container } = render(<CandidatesTab goal={mockGoal} candidates={mockCandidates} onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />);
    // The box, with its count.
    expect(screen.getByRole("heading", { name: "Needs you 1 person" })).toBeInTheDocument();
    // The row: Bob is waiting on the recruiter, Alice is not.
    const rows = [...container.querySelectorAll("tbody tr")];
    const bob = rows.find((r) => r.textContent?.includes("Bob Engineer"))!;
    const alice = rows.find((r) => r.textContent?.includes("Alice Developer"))!;
    // assistant-voice, problem 2: the row only marks who needs the recruiter; the sentence is in the box (and the panel).
    expect(bob.querySelectorAll(".needs-marker")).toHaveLength(1);
    expect(bob.querySelector(".needs-marker")!.textContent).toBe("Needs you");
    expect(bob.textContent).not.toContain("Clarification required on infrastructure claims.");
    expect(screen.getAllByTestId("needs-you-item")[0].textContent).toContain("Clarification required on infrastructure claims.");
    expect(alice.textContent).not.toMatch(/needs you/i);
    // No filter pill, no dot by the name.
    expect(screen.queryByRole("button", { name: /^Needs you/ })).toBeNull();
    expect(container.querySelector(".hw-cand-attention-dot, .hw-needs-dot")).toBeNull();
    // Every "Needs you" on the list: the box's heading and Bob's row.
    const said = [...container.querySelectorAll("*")].filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && /needs you/i.test(n.nodeValue ?? "")));
    expect(said).toHaveLength(2);
  });

  it("problem 4: on a phone the list is cards, with the same facts and the same controls", () => {
    const original = window.matchMedia;
    window.matchMedia = vi.fn().mockImplementation((q: string) => ({
      matches: q === "(max-width: 640px)", media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    })) as unknown as typeof window.matchMedia;
    try {
      const onSelect = vi.fn();
      const { container } = render(<CandidatesTab goal={mockGoal} candidates={mockCandidates} onSelectCandidate={onSelect} onRefreshCandidates={vi.fn()} />);
      // No squeezed table, and no Columns control: cards have no columns.
      expect(container.querySelector("table")).toBeNull();
      expect(screen.queryByRole("button", { name: /Columns/ })).toBeNull();
      const cards = within(screen.getByRole("list", { name: "Candidates" })).getAllByRole("listitem");
      expect(cards).toHaveLength(2);
      const bob = cards.find((c) => c.textContent?.includes("Bob Engineer"))!;
      // Needs you is still said once on the person, as the table says it; the sentence is in the box above.
      expect(bob.querySelectorAll(".needs-marker")).toHaveLength(1);
      expect(bob.textContent).not.toContain("Clarification required on infrastructure claims.");
      expect(screen.getAllByTestId("needs-you-item")[0].textContent).toContain("Clarification required on infrastructure claims.");
      // Selecting still works, and the name opens the person.
      fireEvent.click(screen.getByLabelText("Select candidate Alice Developer"));
      fireEvent.click(screen.getByLabelText("Select candidate Bob Engineer"));
      expect(screen.getByRole("button", { name: "Compare" })).toBeInTheDocument();
      fireEvent.click(within(bob).getByRole("button", { name: "Bob Engineer" }));
      expect(onSelect).toHaveBeenCalledWith(mockCandidates.find((c) => c.displayName === "Bob Engineer")!.id);
      // The bulk actions are there for the selection (pinned above the tab bar by CSS).
      expect(container.querySelector(".hw-bulk-bar")).not.toBeNull();
      // Must-haves in words, never a fraction.
      expect(container.textContent).not.toMatch(/\b\d+\/\d+\b/);
    } finally {
      window.matchMedia = original;
    }
  });

  it("problem 2: a link to the Needs you list still opens it, with its pill", () => {
    render(<CandidatesTab goal={mockGoal} candidates={mockCandidates} initialFilter="needs_review" onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />);
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Needs you 1$/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("F-14: opens on the view it was asked for", () => {
    render(<CandidatesTab goal={mockGoal} candidates={quietCandidates} initialFilter="recommended" onSelectCandidate={vi.fn()} onRefreshCandidates={vi.fn()} />);
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Strong match/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("deciding refreshes the list and keeps the way to the next person", () => {
    const refresh = vi.fn().mockResolvedValue(undefined);
    const select = vi.fn();
    const waiting = quietCandidates.map((c) => ({ ...c, needsAttention: true }));
    const props = { goal: mockGoal, selectedCandidateId: "cand-1", initialFilter: "needs_review", onSelectCandidate: select, onRefreshCandidates: refresh };
    const { rerender } = render(<CandidatesTab {...props} candidates={waiting} />);
    fireEvent.click(screen.getByText("Decide in workspace"));
    expect(refresh).toHaveBeenCalled();
    // Decided: no longer in "Needs you", but the next person is still one key away.
    rerender(<CandidatesTab {...props} candidates={waiting.map((c) => (c.id === "cand-1" ? { ...c, needsAttention: false } : c))} />);
    fireEvent.click(screen.getByLabelText("Next candidate"));
    expect(select).toHaveBeenCalledWith("cand-2");
  });
});
