/// <reference types="@testing-library/jest-dom" />
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import NewGoalPage from "./page";

const replace = vi.fn();
const router = { push: vi.fn(), replace };
const params = new URLSearchParams("id=g1");
vi.mock("next/navigation", () => ({ useRouter: () => router, useSearchParams: () => params, usePathname: () => "/goals/new" }));
vi.mock("@/components/app-shell", () => ({ default: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }));
vi.mock("@/components/ui/toast", () => ({ useToast: () => ({ showToast: vi.fn() }) }));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getHiringGoal: vi.fn(), getMessages: vi.fn(), getIdealCandidate: vi.fn(), generatePublicJobDraft: vi.fn(), savePublicJobDraft: vi.fn(), chatWithAssistant: vi.fn(),
  editCharacteristic: vi.fn(), confirmIdealCandidate: vi.fn(), publishPublicJob: vi.fn(), editPublicJob: vi.fn(), getAcknowledgement: vi.fn(),
}));

const goal = (over: object) => ({
  id: "g1", title: "Platform engineer", status: "job_drafted", success_criteria: null, public_job: null,
  role: {
    id: "r1", title: "Platform engineer", seniority: null, location: "Bengaluru", summary: null,
    structured: { job_facts: { work_mode: "hybrid", employment_type: "full_time", pay: "₹30–40 lakh a year" } },
  },
  ...over,
}) as unknown as api.HiringGoalOut;

describe("Opening a role", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
    vi.mocked(api.getMessages).mockResolvedValue([]);
    vi.mocked(api.getAcknowledgement).mockRejectedValue(new Error("off"));
    vi.mocked(api.savePublicJobDraft).mockResolvedValue({} as never);
    vi.mocked(api.generatePublicJobDraft).mockResolvedValue({
      title: "Platform engineer", about_role: "Run the platform.", why_this_role: "", company_context: "",
      responsibilities: ["Run it"], qualifications: ["Python"], skills: [], nice_to_have: [], application_form: [],
    } as never);
  });

  it("F-08, F-15: what the recruiter said about the job is already filled in", async () => {
    vi.mocked(api.getHiringGoal).mockResolvedValue(goal({}));
    render(<NewGoalPage />);
    expect(await screen.findByLabelText("Location")).toHaveValue("Bengaluru");
    expect(screen.getByLabelText("Work mode")).toHaveValue("hybrid");
    expect(screen.getByLabelText("Employment type")).toHaveValue("full_time");
    expect(screen.getByLabelText("Pay")).toHaveValue("₹30–40 lakh a year");
  });

  it("F-26: says which application fields an applicant can skip", async () => {
    vi.mocked(api.getHiringGoal).mockResolvedValue(goal({}));
    render(<NewGoalPage />);
    await screen.findByLabelText("Location");
    const row = (field: string) => screen.getByText(field, { selector: "div,span,label" }).parentElement?.textContent ?? "";
    expect(row("Phone")).toContain("Optional");
    expect(row("LinkedIn profile")).toContain("Optional");
    expect(row("Email")).toContain("Required");
  });

  const saved = {
    public_title: "Platform lead", public_description: "## About the role\nMy own words.", location: "Pune", work_mode: "onsite",
    employment_type: "full_time", pay: "", application_form: [], status: "draft", updated_at: "2026-12-15T10:00:00+00:00",
  };

  it("B1: reopening a draft shows the recruiter's words and never rewrites them", async () => {
    vi.mocked(api.getHiringGoal).mockResolvedValue(goal({ public_job: saved }));
    render(<NewGoalPage />);
    expect(await screen.findByDisplayValue("Platform lead")).toBeInTheDocument();
    expect(screen.getByLabelText("Location")).toHaveValue("Pune");
    expect(api.generatePublicJobDraft).not.toHaveBeenCalled();
    expect(api.savePublicJobDraft).not.toHaveBeenCalled(); // nothing was edited
  });

  it("a copied role shows its draft on a phone, and isn't asked who it is hiring (recruiter run, finding 207)", async () => {
    vi.mocked(api.getHiringGoal).mockResolvedValue(goal({ public_job: saved }));
    const { container } = render(<NewGoalPage />);
    await screen.findByDisplayValue("Platform lead");
    expect(container.querySelector(".workspace-preview-pane")).not.toHaveClass("mobile-hidden");
    expect(screen.queryByText(/Who are you hiring/)).toBeNull();
    expect(screen.getByText(/Tell me what to change/)).toBeInTheDocument();
  });

  it("on a phone, a question still waiting for an answer comes before the draft", async () => {
    const waiting = goal({ public_job: saved }) as unknown as { role: { structured: object } };
    waiting.role.structured = { active_clarifications: [{ id: "c1", question: "How strict is Java?", reason: "x", input_type: "single_select", options: [] }] };
    vi.mocked(api.getHiringGoal).mockResolvedValue(waiting as unknown as api.HiringGoalOut);
    const { container } = render(<NewGoalPage />);
    await screen.findByDisplayValue("Platform lead");
    expect(container.querySelector(".workspace-preview-pane")).toHaveClass("mobile-hidden");
  });

  it("B1: an edit is saved without being asked, and again on the way out", async () => {
    vi.mocked(api.getHiringGoal).mockResolvedValue(goal({ public_job: saved }));
    const { unmount } = render(<NewGoalPage />);
    const title = await screen.findByDisplayValue("Platform lead");
    fireEvent.change(title, { target: { value: "Principal engineer" } });
    await waitFor(() => expect(api.savePublicJobDraft).toHaveBeenCalledWith("g1", expect.objectContaining({ public_title: "Principal engineer" }), false), { timeout: 2000 });
    fireEvent.change(title, { target: { value: "Principal engineer, data" } });
    unmount();
    expect(api.savePublicJobDraft).toHaveBeenLastCalledWith("g1", expect.objectContaining({ public_title: "Principal engineer, data" }), true);
  });

  it("a closed role opens its record, not the setup screen", async () => {
    vi.mocked(api.getHiringGoal).mockResolvedValue(goal({ status: "closed" }));
    render(<NewGoalPage />);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/goals/g1"));
    expect(api.generatePublicJobDraft).not.toHaveBeenCalled();
  });

  it("250: what I ask for after confirming still reaches the job page", async () => {
    const confirmed = goal({ status: "evaluation_drafted", public_job: saved });
    vi.mocked(api.getHiringGoal).mockResolvedValue(confirmed);
    vi.mocked(api.getIdealCandidate).mockResolvedValue({ id: "i1", version: 1, status: "draft", narrative: null, characteristics: [
      { id: "c1", stable_id: "s1", name: "Python", description: "Python services", importance: "must_have", why_it_matters: null, source: "explicit" },
    ] } as never);
    vi.mocked(api.chatWithAssistant).mockResolvedValue(confirmed);
    vi.mocked(api.generatePublicJobDraft).mockResolvedValue({
      title: "Platform lead", about_role: "Run the platform for our client.", why_this_role: "", company_context: "",
      responsibilities: [], qualifications: [], skills: [], nice_to_have: [], changed_sections: ["about_role"],
    } as never);
    vi.mocked(api.editPublicJob).mockImplementation(async (_id, job) => goal({ status: "evaluation_drafted", public_job: { ...saved, ...job } }));
    render(<NewGoalPage />);
    await screen.findByText("Read the job description");
    expect(api.generatePublicJobDraft).not.toHaveBeenCalled(); // opening the page changes nothing
    fireEvent.change(screen.getByLabelText("Message the assistant"), { target: { value: "Say our client, not the name" } });
    fireEvent.keyDown(screen.getByLabelText("Message the assistant"), { key: "Enter" });
    expect(await screen.findByText(/Run the platform for our client\./)).toBeInTheDocument();
    expect(api.editPublicJob).toHaveBeenCalledTimes(1);
    expect(api.savePublicJobDraft).not.toHaveBeenCalled(); // that one is only for a page not confirmed yet
  });

  describe("publishing after an edit", () => {
    const card = { id: "i1", version: 1, status: "draft", narrative: null, characteristics: [
      { id: "c1", stable_id: "s1", name: "Python", description: "Python services", importance: "must_have", why_it_matters: null, source: "explicit" },
    ] } as unknown as api.IdealCandidateOut;
    const edit = async () => {
      vi.mocked(api.getIdealCandidate).mockResolvedValue(card);
      const g = goal({ status: "evaluation_drafted", public_job: saved });
      vi.mocked(api.getHiringGoal).mockResolvedValue({ ...g, role: { ...g.role, function_decided: true } } as never);
      render(<NewGoalPage />);
      fireEvent.click(await screen.findByRole("button", { name: "Edit Python" }));
      fireEvent.change(screen.getByLabelText("What it means"), { target: { value: "Five years of Python" } });
      fireEvent.click(screen.getByTestId("save-edit-btn"));
    };

    it("adding asks for a must-have or a nice-to-have by name, and says what isn't checked", async () => {
      await edit();
      expect(screen.getByText(/I don't check place, work mode or pay on a resume \(here: Pune, on-site\)/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Add a must-have" }));
      fireEvent.change(screen.getByLabelText("Requirement"), { target: { value: "Kafka" } });
      fireEvent.click(screen.getByTestId("save-edit-btn"));
      // It is where I put it: with the must-haves.
      expect(screen.getByRole("button", { name: "Move Kafka to nice-to-haves" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Add a nice-to-have" })).toBeInTheDocument();
    });

    it("one button saves the change and publishes", async () => {
      vi.mocked(api.publishPublicJob).mockResolvedValue(goal({ status: "published" }));
      await edit();
      fireEvent.click(screen.getByRole("button", { name: "Save and publish" }));
      await waitFor(() => expect(api.publishPublicJob).toHaveBeenCalledTimes(1));
      expect(api.editCharacteristic).toHaveBeenCalledWith("g1", "s1", expect.objectContaining({ description: "Five years of Python" }));
      expect(vi.mocked(api.editCharacteristic).mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(api.confirmIdealCandidate).mock.invocationCallOrder[0]);
    });

    it("says where the page can appear, and offers the reply to applicants once it is live", async () => {
      vi.mocked(api.publishPublicJob).mockImplementation(async () => {
        const live = goal({ status: "published" });
        vi.mocked(api.getHiringGoal).mockResolvedValue(live); // from here the server says so too
        return live;
      });
      vi.mocked(api.getAcknowledgement).mockResolvedValue({ enabled: false, subject: "s", body: "b" } as never);
      await edit();
      expect(screen.getByText("Publishing puts the job page online. Google for Jobs may list it too.")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Save and publish" }));
      expect(await screen.findByText(/People who apply on the job page don't get a reply yet\./)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Write the reply" }));
      expect(await screen.findByRole("dialog", { name: "Reply to everyone who applies" })).toBeInTheDocument();
    });

    it("publishes nothing when the change could not be saved", async () => {
      vi.mocked(api.editCharacteristic).mockRejectedValueOnce(new Error("Service busy"));
      await edit();
      fireEvent.click(screen.getByRole("button", { name: "Save and publish" }));
      await waitFor(() => expect(api.editCharacteristic).toHaveBeenCalled());
      expect(await screen.findByRole("button", { name: "Save and publish" })).toBeEnabled();
      expect(api.confirmIdealCandidate).not.toHaveBeenCalled();
      expect(api.publishPublicJob).not.toHaveBeenCalled();
    });
  });

  it("a new role is ready for the brief, and a phone shows the draft once it is written", async () => {
    vi.mocked(api.getHiringGoal).mockResolvedValue(goal({}));
    const { container } = render(<NewGoalPage />);
    await screen.findByLabelText("Location");
    // Opened on an existing role, the composer does not steal focus.
    expect(screen.getByLabelText("Message the assistant")).not.toHaveFocus();
    // The draft was written on this visit, so the phone view switches to it.
    await waitFor(() => expect(container.querySelector(".workspace-preview-pane")).not.toHaveClass("mobile-hidden"));
  });

  it("starting a role from scratch puts the cursor in the brief", async () => {
    params.delete("id");
    try {
      render(<NewGoalPage />);
      expect(await screen.findByLabelText("Message the assistant")).toHaveFocus();
    } finally {
      params.set("id", "g1");
    }
  });
});
