import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { InterviewPlanDialog } from "./interview-plan-dialog";

const step = (name: string, over: Partial<api.PlanStep> = {}): api.PlanStep => ({
  id: null, name, duration_minutes: 60, interviewer_user_id: null, interviewer_name: null, interviewer_email: null, covers: ["s1"], ...over });
const plan = (over: Partial<api.InterviewPlanOut> = {}): api.InterviewPlanOut => ({
  steps: [], suggested: [step("Introduction call", { duration_minutes: 30, covers: [] }), step("Skills interview")],
  requirements: [{ stable_id: "s1", name: "Kafka", importance: "must_have" }, { stable_id: "s2", name: "Go", importance: "nice_to_have" }], ...over });
const members = [{ user_id: "u1", name: "Rina", email: "r@example.com", role: "admin" }];

describe("a role's interview plan (B-07)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "getOrganization").mockResolvedValue({ id: "o", name: "Acme", created_at: "", current_user_role: "admin", members } as unknown as api.OrganizationOut);
  });

  it("starts from a suggestion that isn't saved until the recruiter saves it", async () => {
    vi.spyOn(api, "getInterviewPlan").mockResolvedValue(plan());
    const save = vi.spyOn(api, "saveInterviewPlan").mockResolvedValue(plan());
    const onClose = vi.fn();
    render(<InterviewPlanDialog hiringGoalId="g1" onClose={onClose} />);
    expect(await screen.findByText(/suggested from what this role needs/)).toBeInTheDocument();
    expect(screen.getByLabelText("Round 2 name")).toHaveValue("Skills interview");
    fireEvent.change(screen.getByLabelText("Round 1 interviewer"), { target: { value: "u1" } });
    fireEvent.change(screen.getByLabelText("Round 2 interviewer"), { target: { value: "other" } });
    fireEvent.change(screen.getByLabelText("Round 2 interviewer's name"), { target: { value: "Harper" } });
    fireEvent.change(screen.getByLabelText("Round 2 interviewer's email"), { target: { value: "harper@example.com" } });
    fireEvent.click(screen.getAllByRole("checkbox", { name: /Go/ })[1]);
    fireEvent.click(screen.getByRole("button", { name: "Save plan" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    const [goal, steps] = save.mock.calls[0];
    expect(goal).toBe("g1");
    expect(steps[0]).toMatchObject({ name: "Introduction call", interviewer_user_id: "u1", interviewer_name: "Rina" });
    expect(steps[1]).toMatchObject({ interviewer_user_id: null, interviewer_name: "Harper", interviewer_email: "harper@example.com", covers: ["s1", "s2"] });
  });

  it("rounds can be added up to four and removed, and gaps are named", async () => {
    vi.spyOn(api, "getInterviewPlan").mockResolvedValue(plan({ steps: [step("Only", { id: "x", covers: [] })] }));
    render(<InterviewPlanDialog hiringGoalId="g1" onClose={vi.fn()} />);
    await screen.findByLabelText("Round 1 name");
    expect(screen.getByText(/No round covers Kafka/)).toBeInTheDocument();
    for (let i = 0; i < 3; i++) fireEvent.click(screen.getByRole("button", { name: "Add a round" }));
    expect(screen.queryByRole("button", { name: "Add a round" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove round 4" }));
    expect(screen.queryByLabelText("Round 4 name")).toBeNull();
    expect(screen.getByRole("button", { name: "Save plan" })).toBeDisabled(); // two rounds have no name yet
  });

  it("a server refusal stays on screen with the plan", async () => {
    vi.spyOn(api, "getInterviewPlan").mockResolvedValue(plan({ steps: [step("Only", { id: "x" })] }));
    vi.spyOn(api, "saveInterviewPlan").mockRejectedValue(new Error("The requirements changed since you opened this."));
    const onClose = vi.fn();
    render(<InterviewPlanDialog hiringGoalId="g1" onClose={onClose} />);
    fireEvent.click(await screen.findByRole("button", { name: "Save plan" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("requirements changed");
    expect(onClose).not.toHaveBeenCalled();
  });
});
