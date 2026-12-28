import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { InterviewForm } from "./interviews-panel";
import * as api from "@/lib/api";

vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { user_id: "u1", email: "r@example.com", name: "Rina", role: "recruiter", organization_id: "o1" } }) }));
vi.mock("@/lib/api", async (o) => ({ ...(await o<typeof import("@/lib/api")>()), getCalendarStatus: vi.fn() }));

const step = (id: string, name: string, over: Partial<api.PlanStep> = {}): api.PlanStep => ({
  id, name, duration_minutes: 60, interviewer_user_id: null, interviewer_name: "Harper", interviewer_email: "harper@example.com", covers: [], covers_names: ["Kafka"], ...over });
const rounds = [step("s1", "Intro call", { duration_minutes: 30, interviewer_user_id: "u1", interviewer_name: "Rina" }), step("s2", "Technical")];

describe("scheduling from the role's interview plan (B-07, B-17)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getCalendarStatus).mockResolvedValue({ providers: [], setup_needed: false, connection: null, members: [
      { user_id: "u1", name: "Rina", email: "r@example.com", calendar: null }, { user_id: "u2", name: "Dev", email: "d@example.com", calendar: null }] });
  });

  it("offers the next round, filled in, so only the times are left", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<InterviewForm applicationId="a" rounds={rounds} doneRounds={["s1"]} submitLabel="Draft invitation" onSubmit={onSubmit} onCancel={vi.fn()} />);
    expect(await screen.findByLabelText("Round")).toHaveValue("s2");
    expect(screen.getByText(/60 minutes with Harper/)).toBeInTheDocument();
    expect(screen.getByText(/Covers Kafka/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Duration")).toBeNull();
    fireEvent.change(screen.getByLabelText("Offered time 1"), { target: { value: "2027-01-05T10:30" } });
    fireEvent.change(screen.getByLabelText("Meeting link"), { target: { value: "https://meet.example.com/x" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft invitation" }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(onSubmit.mock.calls[0][0]).toMatchObject({
      interview_type: "Technical", duration_minutes: 60, interviewer_name: "Harper", interviewer_email: "harper@example.com", plan_step: "s2" });
  });

  it("B7: asks where the interview is before drafting, even for a planned round", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<InterviewForm applicationId="a" rounds={rounds} doneRounds={["s1"]} submitLabel="Draft invitation" onSubmit={onSubmit} onCancel={vi.fn()} />);
    await screen.findByLabelText("Round");
    fireEvent.change(screen.getByLabelText("Offered time 1"), { target: { value: "2027-01-05T10:30" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft invitation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/no meeting link or place/);
    expect(onSubmit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "continue without one" }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ meeting_url: null, location: null });
  });

  it("a round can be changed for this person, or left out of the plan", async () => {
    render(<InterviewForm applicationId="a" rounds={rounds} doneRounds={[]} submitLabel="Draft" onSubmit={vi.fn()} onCancel={vi.fn()} />);
    await screen.findByLabelText("Round");
    fireEvent.click(screen.getByRole("button", { name: "Change details" }));
    expect(screen.getByLabelText("Duration")).toHaveValue("30");
    fireEvent.change(screen.getByLabelText("Round"), { target: { value: "" } });
    expect(screen.getByLabelText("Interview type")).toBeInTheDocument();
  });

  it("several people can interview together", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<InterviewForm applicationId="a" submitLabel="Draft" onSubmit={onSubmit} onCancel={vi.fn()} />);
    await screen.findByRole("combobox", { name: "Interviewer" });
    fireEvent.click(screen.getByRole("button", { name: "Add another interviewer" }));
    fireEvent.change(screen.getByLabelText("Interviewer 2"), { target: { value: "u2" } });
    fireEvent.click(screen.getByRole("button", { name: "Add another interviewer" }));
    fireEvent.change(screen.getByLabelText("Interviewer 3"), { target: { value: "other" } });
    fireEvent.change(screen.getByLabelText("Interviewer 3's name"), { target: { value: "Mina" } });
    fireEvent.change(screen.getByLabelText("Offered time 1"), { target: { value: "2027-01-05T10:30" } });
    fireEvent.change(screen.getByLabelText("Meeting link"), { target: { value: "https://meet.example.com/x" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft" }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(onSubmit.mock.calls[0][0].panel).toEqual([
      { user_id: "u2", name: "Dev", email: null }, { user_id: null, name: "Mina", email: null }]);
  });
});
