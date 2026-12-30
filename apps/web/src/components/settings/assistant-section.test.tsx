import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { ToastProvider } from "@/components/ui/toast";
import AssistantSection from "./assistant-section";

let role = "admin";
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { user_id: "u", role } }) }));
const show = () => render(<ToastProvider><AssistantSection /></ToastProvider>);

describe("Settings → The assistant (B-15, B-16)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    role = "admin";
    vi.spyOn(api, "getWorkingAgreements").mockResolvedValue([{ key: "nudge_feedback", sentence: "Remind them once, after one working day.", on: true }]);
    vi.spyOn(api, "getRetention").mockResolvedValue({ months: null });
    vi.spyOn(api, "getInboundSenders").mockResolvedValue({ senders: [] });
  });

  it("turns a routine job off, in a sentence", async () => {
    const set = vi.spyOn(api, "setWorkingAgreement").mockResolvedValue([{ key: "nudge_feedback", sentence: "Remind them once, after one working day.", on: false }]);
    show();
    const box = await screen.findByRole("checkbox", { name: "Remind them once, after one working day." });
    expect(box).toBeChecked();
    fireEvent.click(box);
    await waitFor(() => expect(set).toHaveBeenCalledWith("nudge_feedback", false));
    await waitFor(() => expect(box).not.toBeChecked());
  });

  it("says how many people a retention period would clear before it is saved", async () => {
    vi.spyOn(api, "previewRetention").mockResolvedValue({ people: 7 });
    const save = vi.spyOn(api, "saveRetention").mockResolvedValue({ months: 12 });
    show();
    fireEvent.change(await screen.findByLabelText("Keep candidate data for"), { target: { value: "12" } });
    expect(await screen.findByText(/7 people/)).toBeInTheDocument();
    expect(save).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Save and delete them" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith(12));
  });

  it("allows outside senders one per line", async () => {
    const save = vi.spyOn(api, "saveInboundSenders").mockResolvedValue({ senders: ["agency@example.com", "two@example.org"] });
    show();
    fireEvent.change(await screen.findByLabelText("Who else may forward resumes"), { target: { value: "agency@example.com\n two@example.org \n" } });
    fireEvent.click(screen.getByRole("button", { name: "Save senders" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith(["agency@example.com", "two@example.org"]));
  });

  it("a recruiter can read these but not change them", async () => {
    role = "recruiter";
    show();
    expect(await screen.findByRole("checkbox")).toBeDisabled();
    expect(screen.getByText(/Only an admin can change/)).toBeInTheDocument();
    expect(screen.getByLabelText("Keep candidate data for")).toBeDisabled();
  });
});
