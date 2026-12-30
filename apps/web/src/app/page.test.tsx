/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { expect, test, describe, vi, beforeEach } from "vitest";
import HomePage from "./page";
import * as api from "@/lib/api";
import { _resetLastVisits } from "@/lib/assistant-since";

const mockPush = vi.fn();

// Mock next/navigation
vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: mockPush,
    replace: vi.fn(),
  }),
  usePathname: () => "/",
}));

// Mock auth context
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({
    user: {
      user_id: "u123",
      email: "recruiter@example.com",
      name: "Asha Recruiter",
      role: "recruiter",
      organization_id: "org123",
    },
    loading: false,
    logout: vi.fn(),
  }),
}));

// Mock api methods
vi.mock("@/lib/api", () => ({
  listHiringGoals: vi.fn(),
  getNextSteps: vi.fn(),
  getRoleSignals: vi.fn(),
  listDoneByAssistant: vi.fn(),
  getAssistantSince: vi.fn(),
}));

describe("HomePage Component", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getNextSteps).mockResolvedValue({ as_of: "", people: [], roles: [] });
    vi.mocked(api.getRoleSignals).mockResolvedValue({});
    vi.mocked(api.listDoneByAssistant).mockResolvedValue([]);
  });

  test("B-15, B-18: a role in trouble says so, and the assistant's own work is listed", async () => {
    vi.mocked(api.listHiringGoals).mockResolvedValue([{ id: "g1", title: "Backend", status: "published", requirements: [], public_job: null } as unknown as api.HiringGoalOut]);
    vi.mocked(api.getRoleSignals).mockResolvedValue({ g1: { health: { kind: "no_applicants", text: "Open for 9 days and nobody has applied yet.", action: "share" }, suggestion: null } });
    vi.mocked(api.listDoneByAssistant).mockResolvedValue([{ id: "d", title: "t", text: "Asked Harper for feedback.", at: new Date().toISOString(), application_id: "a", candidate_name: "Asha", hiring_goal_id: "g1", role_title: "Backend" }]);
    render(<HomePage />);
    expect(await screen.findByText("Open for 9 days and nobody has applied yet.")).toBeInTheDocument();
    expect(await screen.findByText("Asked Harper for feedback.")).toBeInTheDocument();
  });

  test("242: coming back to Home shows what happened meanwhile", async () => {
    vi.mocked(api.listHiringGoals).mockResolvedValue([]);
    render(<HomePage />);
    await waitFor(() => expect(api.getNextSteps).toHaveBeenCalledTimes(1));
    document.dispatchEvent(new Event("visibilitychange"));
    await waitFor(() => expect(api.getNextSteps).toHaveBeenCalledTimes(2));
  });

  test("Home still works when the extras don't load", async () => {
    vi.mocked(api.listHiringGoals).mockResolvedValue([{ id: "g1", title: "Backend", status: "published", requirements: [], public_job: null } as unknown as api.HiringGoalOut]);
    vi.mocked(api.getRoleSignals).mockRejectedValue(new Error("x"));
    vi.mocked(api.listDoneByAssistant).mockRejectedValue(new Error("x"));
    render(<HomePage />);
    expect(await screen.findByText("All caught up")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("says where you are, greets you, and New role is one press away", async () => {
    vi.mocked(api.listHiringGoals).mockResolvedValueOnce([]);

    render(<HomePage />);

    expect(screen.getByRole("heading", { name: "Overview", level: 1 })).toBeInTheDocument();
    expect(screen.getByText(/^Good (morning|afternoon|evening), Asha/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New role" })).toHaveAttribute("href", "/goals/new");
    // While loading the line holds its place; then it says what is true for a new workspace.
    expect(await screen.findByText(/Your workspace is ready/)).toBeInTheDocument();
  });

  test("a new workspace gets one onboarding panel, not empty stats", async () => {
    vi.mocked(api.listHiringGoals).mockResolvedValueOnce([]);

    render(<HomePage />);

    await waitFor(() => {
      expect(screen.getByText("Describe your first role")).toBeInTheDocument();
    });
    expect(screen.queryByText("Live roles")).not.toBeInTheDocument();
    // Nothing claims work a new workspace doesn't have.
    expect(screen.queryByText(/Here is what the assistant did/)).toBeNull();
    expect(screen.getByText(/Your workspace is ready/)).toBeInTheDocument();
    expect(screen.queryByText("All caught up")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /create your first role/i }));
    expect(mockPush).toHaveBeenCalledWith("/goals/new");
  });

  test("F-05: every draft is listed, even when several share a title", async () => {
    const duplicateGoals: api.HiringGoalOut[] = [
      {
        id: "g-1",
        title: "Senior Backend Engineer",
        description_raw: "Initial creation",
        status: "job_drafted",
        target_hires: 1,
        intent_version: 1,
        requirements_version: 1,
        policy_version: 1,
        role: null,
        requirements: [],
        public_job: null,
      },
      {
        id: "g-2",
        title: "Senior Backend Engineer",
        description_raw: "Initial creation",
        status: "job_drafted",
        target_hires: 1,
        intent_version: 1,
        requirements_version: 1,
        policy_version: 1,
        role: null,
        requirements: [],
        public_job: null,
      },
      {
        id: "g-3",
        title: "Senior Backend Engineer",
        description_raw: "Initial creation",
        status: "job_drafted",
        target_hires: 1,
        intent_version: 1,
        requirements_version: 1,
        policy_version: 1,
        role: null,
        requirements: [],
        public_job: null,
      },
    ];

    vi.mocked(api.listHiringGoals).mockResolvedValueOnce(duplicateGoals);

    render(<HomePage />);

    await waitFor(() => {
      expect(document.querySelector(".section-count")?.textContent).toBe("3");
      const reviewButtons = screen.getAllByRole("button", { name: /review draft/i });
      expect(reviewButtons).toHaveLength(3);
    });

    const reviewBtn = screen.getAllByRole("button", { name: /review draft/i })[0];
    fireEvent.click(reviewBtn);
    expect(mockPush).toHaveBeenCalledWith("/goals/new?id=g-1");
  });

  test("allows filtering and searching roles", async () => {
    const goals: api.HiringGoalOut[] = [
      {
        id: "g-live",
        title: "Founding Frontend Engineer",
        description_raw: "Initial creation",
        status: "published",
        target_hires: 1,
        intent_version: 1,
        requirements_version: 1,
        policy_version: 1,
        role: null,
        requirements: [],
        public_job: {
          id: "pj-1",
          slug: "founding-frontend",
          public_title: "Founding Frontend Engineer",
          public_description: "Role desc",
          location: "Bengaluru, India",
          work_mode: "hybrid",
          employment_type: "full_time",
          status: "published",
          application_form: null,
          published_at: "2026-10-28T12:00:00Z",
          closed_at: null,
        },
      },
      {
        id: "g-draft",
        title: "Data Platform Lead",
        description_raw: "Initial creation",
        status: "job_drafted",
        target_hires: 1,
        intent_version: 1,
        requirements_version: 1,
        policy_version: 1,
        role: null,
        requirements: [],
        public_job: null,
      },
    ];

    vi.mocked(api.listHiringGoals).mockResolvedValueOnce(goals);
    vi.mocked(api.getNextSteps).mockResolvedValue({ as_of: "", people: [], roles: [] });

    render(<HomePage />);

    await waitFor(() => {
      expect(screen.getByText("Founding Frontend Engineer")).toBeInTheDocument();
      expect(screen.getAllByText("Data Platform Lead").length).toBeGreaterThanOrEqual(1);
    });

    // Filter to Live
    const liveFilterBtn = screen.getByRole("button", { name: /^live$/i });
    fireEvent.click(liveFilterBtn);

    expect(screen.getByText("Founding Frontend Engineer")).toBeInTheDocument();
    // In roles section, Data Platform Lead should not appear
    const draftHeading = screen.queryByRole("heading", { name: "Data Platform Lead" });
    // Note: Data Platform Lead is still in 'Needs your review' section above, but filtered out of Your Roles list
    expect(screen.queryByText(/Role description drafted/i)).not.toBeInTheDocument();

    // Filter to Drafts
    const draftFilterBtn = screen.getByRole("button", { name: /^drafts$/i });
    fireEvent.click(draftFilterBtn);

    expect(screen.queryByText("0 Candidates")).not.toBeInTheDocument();

    // Search filter
    const allFilterBtn = screen.getByRole("button", { name: /^all$/i });
    fireEvent.click(allFilterBtn);

    const searchInput = screen.getByPlaceholderText("Search roles…");
    fireEvent.change(searchInput, { target: { value: "Frontend" } });

    expect(screen.getByText("Founding Frontend Engineer")).toBeInTheDocument();
    expect(screen.queryByText(/Role description drafted/i)).not.toBeInTheDocument();
  });

  test("handles API errors gracefully and offers retry", async () => {
    vi.mocked(api.listHiringGoals).mockRejectedValueOnce(new Error("Network connection error"));

    render(<HomePage />);

    await waitFor(() => {
      expect(screen.getByText("Network connection error")).toBeInTheDocument();
    });

    const retryBtn = screen.getByRole("button", { name: /retry/i });
    expect(retryBtn).toBeInTheDocument();
    // A failed load must never read as "nothing needs you".
    expect(screen.queryByText("All caught up")).not.toBeInTheDocument();

    vi.mocked(api.listHiringGoals).mockResolvedValueOnce([]);
    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(screen.getByText("Describe your first role")).toBeInTheDocument();
    });
  });

  test("B-01: says who is waiting on whom, with one request for every role", async () => {
    const live = (id: string) => ({
      id, title: `Role ${id}`, description_raw: "x", status: "published", target_hires: 1, intent_version: 1, requirements_version: 1,
      policy_version: 1, role: null, requirements: [], public_job: null,
    }) as api.HiringGoalOut;
    const p = (id: string, name: string, step: Partial<api.NextStep>): api.NextStepsOut["people"][number] => ({
      application_id: id, hiring_goal_id: "g1", role_title: "Role g1", candidate_name: name, resume_filename: null,
      next_step: { phase: "new", phase_label: "New", who: "you", kind: "decide", label: "", action: null, since: null, ...step },
    });
    vi.mocked(api.listHiringGoals).mockResolvedValueOnce([live("g1"), live("g2"), { ...live("g3"), status: "closed" }]);
    vi.mocked(api.getNextSteps).mockResolvedValue({
      as_of: "", roles: [{ hiring_goal_id: "g1", title: "Role g1", status: "published", candidates: 2, needs_you: 1, phases: {} }],
      people: [
        p("a", "Asha Rao", { label: "Meets every must-have. Shortlist?", action: "Decide" }),
        p("b", "Bala Iyer", { who: "interviewer", kind: "feedback_due", label: "Waiting for feedback from Meera." }),
      ],
    });
    render(<HomePage />);
    expect(await screen.findByText(/^Good \w+, Asha\. 1 person needs you across 2 live roles\. Waiting on 1 interviewer\.$/)).toBeInTheDocument();
    expect(screen.getByText("Waiting for feedback from Meera.").closest("a")).toHaveAttribute("href", "/goals/g1?tab=candidates&candidate=b");
    fireEvent.click(screen.getByRole("button", { name: "Decide: Asha Rao" }));
    expect(mockPush).toHaveBeenCalledWith("/goals/g1?tab=candidates&candidate=a");
    // The role named on the item opens the role itself, and only that.
    mockPush.mockClear();
    const role = screen.getAllByRole("link", { name: "Role g1" }).find((a) => a.classList.contains("list-row-role"))!;
    expect(role).toHaveAttribute("href", "/goals/g1");
    fireEvent.click(role);
    expect(mockPush).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Closed" }));
    expect(screen.getByRole("link", { name: "Role g3" })).toHaveAttribute("href", "/goals/g3");
    expect(api.getNextSteps).toHaveBeenCalledTimes(1);
  });

  test("never says all caught up when it could not find out", async () => {
    vi.mocked(api.listHiringGoals).mockResolvedValueOnce([]);
    vi.mocked(api.getNextSteps).mockRejectedValueOnce(new Error("Could not reach the server"));
    render(<HomePage />);
    expect(await screen.findByText("Could not reach the server")).toBeInTheDocument();
    expect(screen.queryByText("All caught up")).not.toBeInTheDocument();
  });

  describe("the assistant-first Home", () => {
    const live = (id: string, title = `Role ${id}`) => ({
      id, title, description_raw: "x", status: "published", target_hires: 1, intent_version: 1, requirements_version: 1,
      policy_version: 1, role: null, requirements: [], public_job: null,
    }) as api.HiringGoalOut;
    const person = (id: string, name: string, step: Partial<api.NextStep>): api.NextStepsOut["people"][number] => ({
      application_id: id, hiring_goal_id: "g1", role_title: "Backend Engineer", candidate_name: name, resume_filename: null,
      next_step: { phase: "shortlisted", phase_label: "Shortlisted", who: "you", kind: "decide", label: "", action: null, since: null, ...step },
    });

    test("Needs you is one count, in people; each row says what the assistant did, then the one thing left, with one main button", async () => {
      vi.mocked(api.listHiringGoals).mockResolvedValueOnce([live("g1", "Backend Engineer")]);
      vi.mocked(api.getNextSteps).mockResolvedValue({
        as_of: "",
        roles: [{ hiring_goal_id: "g1", title: "Backend Engineer", status: "published", candidates: 3, needs_you: 2, not_told: 0, reading: 0, phases: { new: 1, shortlisted: 2 } }],
        people: [
          person("a", "Arjun Mehta", { kind: "schedule", label: "Kavya said yes. No interview arranged yet.", action: "Schedule interview", client_replied: true }),
          person("b", "Meera Iyer", { phase: "new", kind: "decide", label: "Meets every must-have. Shortlist?", action: "Decide" }),
          person("c", "Suresh Rao", { who: "candidate", kind: "offer_answer", label: "Considering the offer." }),
        ],
      });
      render(<HomePage />);
      await screen.findByText("Arjun Mehta");
      const heading = screen.getByRole("heading", { name: /^Needs you/ });
      expect(heading.textContent).toBe("Needs you · 2 people");
      const list = heading.closest("section")!.querySelector("ul")!;
      const rows = Array.from(list.querySelectorAll("li"));
      expect(rows).toHaveLength(2);
      expect(rows[0].textContent).toContain("Kavya said yes.");
      // The client's yes is theirs, not the assistant's: no Assistant glyph.
      expect(rows[0].querySelector(".assistant-line")).toBeNull();
      expect(rows[0].querySelector(".assistant-glyph")).toBeNull();
      expect(screen.getByText("Kavya said yes.")).toHaveClass("needs-did");
      expect(rows[0].textContent).toContain("Pick a time and I'll draft the invitation to Arjun.");
      expect(rows[0].textContent).not.toMatch(/found|free times/i); // no calendar was read here
      expect(rows[1].querySelector(".assistant-line")?.textContent).toBe("I read their resume. They meet every must-have.");
      // The assistant's line is led by its glyph, hidden from screen readers: the words say it.
      expect(rows[1].querySelector(".assistant-line > .assistant-glyph")).toHaveAttribute("aria-hidden", "true");
      for (const row of rows) {
        const buttons = row.querySelectorAll("button");
        expect(buttons).toHaveLength(1);
        expect(buttons[0]).toHaveClass("btn-primary");
      }
      expect(screen.getByText("Nothing reaches a candidate or client until you approve it.")).toBeInTheDocument();
      // The whole row opens the item, as it always has; the role named on it opens only the role.
      mockPush.mockClear();
      fireEvent.click(rows[0].querySelector(".needs-next")!);
      expect(mockPush).toHaveBeenCalledTimes(1);
      expect(mockPush.mock.calls[0][0]).toContain("candidate=a");
      mockPush.mockClear();
      fireEvent.click(rows[0].querySelector("a.list-row-role")!);
      expect(mockPush).not.toHaveBeenCalled();
      // The same number as the role's own count.
      expect(screen.getByText("2 need you")).toBeInTheDocument();
      // Roles: one compact row, its stages in words.
      expect(screen.getByText("1 new")).toBeInTheDocument();
      expect(screen.getByText("2 shortlisted")).toBeInTheDocument();
    });

    test("Now: shows only while resumes are really being read", async () => {
      vi.mocked(api.listHiringGoals).mockResolvedValue([live("g1")]);
      vi.mocked(api.getNextSteps).mockResolvedValueOnce({
        as_of: "", people: [],
        roles: [{ hiring_goal_id: "g1", title: "Role g1", status: "published", candidates: 4, needs_you: 0, not_told: 0, reading: 3, phases: { new: 4 } }],
      });
      const { unmount } = render(<HomePage />);
      const now = await screen.findByRole("status");
      expect(now.textContent).toBe("Now:I'm reading 3 resumes.");
      expect(now.querySelector(".assistant-glyph")).not.toBeNull();
      // The working line runs while the same jobs are open.
      expect(document.querySelector(".assistant-working-line")).not.toBeNull();
      unmount();
      vi.mocked(api.getNextSteps).mockResolvedValueOnce({
        as_of: "", people: [],
        roles: [{ hiring_goal_id: "g1", title: "Role g1", status: "published", candidates: 4, needs_you: 0, not_told: 0, reading: 0, phases: { new: 4 } }],
      });
      render(<HomePage />);
      expect(await screen.findByText("All caught up")).toBeInTheDocument();
      expect(screen.queryByText("Now:")).toBeNull();
      // Nothing being read: no working line (never on an idle screen).
      expect(document.querySelector(".assistant-working-line")).toBeNull();
    });

    test("Now: looks again every 15 seconds while reading, and goes away when the reading is done", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      try {
        const role = (reading: number) => ({ hiring_goal_id: "g1", title: "Role g1", status: "published", candidates: 4, needs_you: 0, not_told: 0, reading, phases: { new: 4 } });
        vi.mocked(api.listHiringGoals).mockResolvedValue([live("g1")]);
        vi.mocked(api.getNextSteps)
          .mockResolvedValueOnce({ as_of: "", people: [], roles: [role(3)] })
          .mockResolvedValue({ as_of: "", people: [], roles: [role(0)] });
        // A visit before this one, so the "since" card counts.
        _resetLastVisits();
        window.localStorage.setItem("recruiter-ai.lastVisit.u123.home", "2026-12-19T09:00:00.000Z");
        const counts = (read: number) => ({ since: "2026-12-19T09:00:00.000Z", clamped: false, total: read, counts: { read, questions: 0, answers: 0, feedback: 0, rejection_drafts: 0, meets_all: 0, client_replies: 0 } });
        let readingDone = false;
        vi.mocked(api.getAssistantSince).mockImplementation(async () => counts(readingDone ? 3 : 0) as api.AssistantSince);
        render(<HomePage />);
        expect(await screen.findByText("Now:")).toBeInTheDocument();
        expect(await screen.findByText("Nothing new since you were last here.")).toBeInTheDocument();
        const callsWhileReading = vi.mocked(api.getAssistantSince).mock.calls.length;
        readingDone = true;
        await vi.advanceTimersByTimeAsync(15_000);
        await waitFor(() => expect(screen.queryByText("Now:")).toBeNull());
        // What was just read joins the card, counted from the same last visit.
        expect(await screen.findByText(/^resumes read\./)).toBeInTheDocument();
        const later = vi.mocked(api.getAssistantSince).mock.calls.slice(callsWhileReading);
        expect(later.length).toBe(1);
        expect(later[0][0]).toBe("2026-12-19T09:00:00.000Z");
        expect(api.getNextSteps).toHaveBeenCalledTimes(2);
        // Nothing running: no more asking.
        await vi.advanceTimersByTimeAsync(60_000);
        expect(api.getNextSteps).toHaveBeenCalledTimes(2);
      } finally {
        vi.useRealTimers();
      }
    });

    test("a role still being set up is listed under Roles to finish, not counted as a person", async () => {
      vi.mocked(api.listHiringGoals).mockResolvedValueOnce([{ ...live("g9", "Designer"), status: "job_drafted" }]);
      render(<HomePage />);
      expect(await screen.findByRole("heading", { name: "Roles to finish" })).toBeInTheDocument();
      expect(screen.getByRole("heading", { name: "Needs you" })).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Review draft: Designer" }));
      expect(mockPush).toHaveBeenCalledWith("/goals/new?id=g9");
    });
  });
});
