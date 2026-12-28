/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import Page from "./page";
import * as api from "@/lib/api";

vi.mock("next/navigation", () => ({ useParams: () => ({ token: "tok" }) }));
vi.mock("@/lib/api", () => ({
  getPublicInterview: vi.fn(),
  respondPublicInterview: vi.fn(),
  publicInterviewIcsUrl: (t: string) => `/api/v1/i/${t}/calendar.ics`,
}));

const view: api.PublicInterviewOut = {
  candidate_name: "Asha", role_title: "Backend Engineer", organization_name: "Acme", interview_type: "Technical",
  interviewer_name: "Dev", duration_minutes: 45, timezone: "Asia/Kolkata", status: "proposed", status_text: "Choose a time below.",
  slots: [{ start: "2030-01-10T05:00:00+00:00", label: "Thu 10 Jan 2030, 10:30–11:15 IST (Asia/Kolkata)" }],
  confirmed_start: null, confirmed_label: null, location: null, meeting_url: null, can_respond: true, said_none_work: false,
};

describe("Interview invitation page", () => {
  beforeEach(() => vi.clearAllMocks());

  it("lets the candidate pick an offered time and shows the confirmation", async () => {
    vi.mocked(api.getPublicInterview).mockResolvedValue(view);
    vi.mocked(api.respondPublicInterview).mockResolvedValue({
      ...view, status: "confirmed", status_text: "Your interview is confirmed.", can_respond: false,
      confirmed_start: view.slots[0].start, confirmed_label: view.slots[0].label, meeting_url: "https://meet.example.com/x",
    });
    render(<Page />);
    fireEvent.click(await screen.findByLabelText(/Thu 10 Jan 2030/));
    fireEvent.click(screen.getByRole("button", { name: "Confirm this time" }));
    await waitFor(() => expect(api.respondPublicInterview).toHaveBeenCalledWith("tok", { slot_start: view.slots[0].start }));
    expect(await screen.findByText("Add to my calendar")).toBeInTheDocument();
    expect(screen.getByText("https://meet.example.com/x")).toBeInTheDocument();
  });

  it("a dead link says so and offers nothing to submit", async () => {
    vi.mocked(api.getPublicInterview).mockRejectedValue(new Error("Invitation not found"));
    render(<Page />);
    expect(await screen.findByRole("alert")).toHaveTextContent("isn't available");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("explains a time that was taken meanwhile and shows what is left", async () => {
    const left = { start: "2030-01-11T05:00:00+00:00", label: "Fri 11 Jan 2030, 10:30–11:15 IST (Asia/Kolkata)" };
    vi.mocked(api.getPublicInterview).mockResolvedValueOnce({ ...view, slots: [...view.slots, left] }).mockResolvedValue({ ...view, slots: [left] });
    vi.mocked(api.respondPublicInterview).mockRejectedValue(new Error("That time is no longer available. Please choose another."));
    render(<Page />);
    fireEvent.click(await screen.findByLabelText(/Thu 10 Jan 2030/));
    fireEvent.click(screen.getByRole("button", { name: "Confirm this time" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no longer available");
    expect(screen.queryByLabelText(/Thu 10 Jan 2030/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirm this time" })).toBeDisabled();
  });

  it("with no times left, asks when the candidate is free", async () => {
    vi.mocked(api.getPublicInterview).mockResolvedValue({ ...view, slots: [] });
    vi.mocked(api.respondPublicInterview).mockResolvedValue({ ...view, slots: [], can_respond: false, said_none_work: true });
    render(<Page />);
    fireEvent.change(await screen.findByLabelText(/usually available/), { target: { value: "Evenings" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(api.respondPublicInterview).toHaveBeenCalledWith("tok", { none_work: true, note: "Evenings" }));
  });
});
