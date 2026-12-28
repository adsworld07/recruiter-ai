/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { InterviewForm, InterviewsPanel } from "./interviews-panel";
import * as api from "@/lib/api";

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({ user: { user_id: "u1", email: "rina@example.com", name: "Rina", role: "recruiter", organization_id: "o1" } }),
}));

vi.mock("@/lib/api", () => ({
  getCalendarStatus: vi.fn(),
  findFreeTimes: vi.fn(),
  listInterviews: vi.fn(),
  listMessages: vi.fn(),
  setAutoFeedback: vi.fn(),
  interviewIcsUrl: (id: string) => `/api/v1/interviews/${id}/calendar.ics`,
}));

const members = (calendar: api.CalendarMember["calendar"]): api.CalendarStatusOut => ({
  providers: [{ id: "google", label: "Google Calendar" }],
  setup_needed: false,
  connection: null,
  members: [
    { user_id: "u1", name: "Rina", email: "rina@example.com", calendar },
    { user_id: "u2", name: "Dev", email: "dev@example.com", calendar: null },
  ],
});

describe("InterviewForm with calendars", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows free times on a connected calendar as the form opens, and offers the picked one for the chosen member", async () => {
    vi.mocked(api.getCalendarStatus).mockResolvedValue(members({ provider_label: "Google Calendar", status: "active" }));
    vi.mocked(api.findFreeTimes).mockResolvedValue({
      slots: [{ start: "2027-01-05T05:00:00+00:00", local: "2027-01-05T10:30", label: "Tue 05 Jan 2027, 10:30–11:15 IST" }],
      checked: ["Rina"], not_connected: [], unreadable: [], message: "Free for Rina.",
    });
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<InterviewForm applicationId="a1" submitLabel="Draft invitation" onSubmit={onSubmit} onCancel={vi.fn()} />);

    const who = await screen.findByRole("combobox", { name: "Interviewer" });
    expect(who).toHaveValue("u1"); // defaults to the signed-in person
    // The one thing to type is the meeting link: the cursor is already there.
    expect(screen.getByLabelText("Meeting link")).toHaveFocus();
    expect(screen.queryByText(/can't see calendars/)).not.toBeInTheDocument();
    // Shown as soon as the form opens: reading busy times changes nothing.
    const slot = await screen.findByRole("button", { name: /Tue 05 Jan 2027/ });
    expect(api.findFreeTimes).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Find free times again" })).toBeInTheDocument();
    expect(api.findFreeTimes).toHaveBeenCalledWith("a1", expect.objectContaining({ interviewer_user_ids: ["u1"], duration_minutes: 45 }));
    fireEvent.click(slot);
    expect(screen.getByLabelText("Offered time 1")).toHaveValue("2027-01-05T10:30");
    expect(screen.getByRole("button", { name: /Tue 05 Jan 2027/ })).toHaveAttribute("aria-pressed", "true");

    fireEvent.change(screen.getByLabelText("Meeting link"), { target: { value: "https://meet.example.com/x" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft invitation" }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    const sent = onSubmit.mock.calls[0][0] as api.InterviewIn;
    expect(sent.interviewer_user_id).toBe("u1");
    expect(sent.interviewer_name).toBeUndefined();
    expect(sent.slots).toEqual(["2027-01-05T10:30"]);
    expect(sent.auto_feedback_request).toBe(true);
  });

  it("says plainly when the chosen person has no calendar connected, and offers a link to connect", async () => {
    vi.mocked(api.getCalendarStatus).mockResolvedValue(members(null));
    render(<InterviewForm applicationId="a1" submitLabel="Draft invitation" onSubmit={vi.fn()} onCancel={vi.fn()} />);
    expect(await screen.findByText(/hasn't connected a calendar/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Connect yours" })).toHaveAttribute("href", "/settings?tab=calendar");
    expect(screen.queryByRole("button", { name: /Find free times/ })).not.toBeInTheDocument();
    expect(api.findFreeTimes).not.toHaveBeenCalled();
  });

  it("keeps the free-text interviewer for someone outside Recruiter AI", async () => {
    vi.mocked(api.getCalendarStatus).mockResolvedValue(members(null));
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<InterviewForm applicationId="a1" submitLabel="Draft invitation" onSubmit={onSubmit} onCancel={vi.fn()} />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Interviewer" }), { target: { value: "other" } });
    fireEvent.change(screen.getByLabelText("Interviewer's name"), { target: { value: "Guest Panel" } });
    fireEvent.change(screen.getByLabelText("Offered time 1"), { target: { value: "2027-01-05T10:30" } });
    expect(screen.getByText(/can't see this interviewer's calendar/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Meeting link"), { target: { value: "https://meet.example.com/x" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft invitation" }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ interviewer_name: "Guest Panel", interviewer_email: null });
  });

  it("still works when calendar status cannot be loaded", async () => {
    vi.mocked(api.getCalendarStatus).mockRejectedValue(new Error("offline"));
    render(<InterviewForm applicationId="a1" submitLabel="Draft invitation" onSubmit={vi.fn()} onCancel={vi.fn()} />);
    expect(await screen.findByLabelText("Interviewer")).toBeInTheDocument(); // the name field
    expect(screen.queryByRole("combobox", { name: "Interviewer" })).not.toBeInTheDocument();
  });
});

const confirmed = (calendar_state: api.CalendarSyncState): api.InterviewOut => ({
  id: "i1", application_id: "a1", previous_interview_id: null, status: "confirmed", interview_type: "Technical",
  interviewer_name: "Rina", interviewer_email: "rina@example.com", interviewer_user_id: "u1", duration_minutes: 45,
  timezone: "Asia/Kolkata", location: null, meeting_url: null, slots: [], confirmed_start: "2027-01-05T05:00:00+00:00",
  confirmed_label: "Tue 05 Jan 2027, 10:30–11:15 IST", confirmed_via: "candidate", candidate_note: null, status_reason: null,
  is_upcoming: true, invitation_message_id: null, invitation_state: null, cancellation_message_id: null, cancellation_state: null,
  can_confirm: false, can_complete: false, can_cancel: true, can_reschedule: true,
  calendar_state, calendar_provider_label: calendar_state === "created" ? "Google Calendar" : null, calendar_detail: null,
  created_at: null,
});

describe("Interview calendar line", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listMessages).mockResolvedValue([]);
  });

  it.each([
    ["created", "On the interviewer's Google Calendar."],
    ["pending", "Adding to the interviewer's calendar"],
    ["not_connected", "nobody on this interview has connected one"],
  ] as const)("shows %s plainly", async (state, text) => {
    vi.mocked(api.listInterviews).mockResolvedValue([confirmed(state)]);
    render(<InterviewsPanel applicationId="a1" />);
    expect(await screen.findByTestId("calendar-state")).toHaveTextContent(text);
  });

  it("problem 6: can open with the scheduling form showing", async () => {
    vi.mocked(api.listInterviews).mockResolvedValue([]);
    render(<InterviewsPanel applicationId="a1" startCreating />);
    expect(await screen.findByRole("button", { name: "Draft invitation" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Schedule an interview" })).toBeNull();
  });

  it("a broken connection points to Settings", async () => {
    vi.mocked(api.listInterviews).mockResolvedValue([confirmed("needs_reconnect")]);
    render(<InterviewsPanel applicationId="a1" />);
    expect(await screen.findByTestId("calendar-state")).toHaveTextContent("stopped working");
    expect(screen.getByRole("link", { name: "Reconnect in Settings" })).toHaveAttribute("href", "/settings?tab=calendar");
  });

  it("says nothing when calendar sync never applied", async () => {
    vi.mocked(api.listInterviews).mockResolvedValue([confirmed("none")]);
    render(<InterviewsPanel applicationId="a1" />);
    await screen.findByTestId("interview");
    expect(screen.queryByTestId("calendar-state")).not.toBeInTheDocument();
  });
});

describe("Automatic feedback request (B-04)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listMessages).mockResolvedValue([]);
  });
  const soon = { ...confirmed("none"), auto_feedback_request: true, confirmed_start: new Date(Date.now() + 86_400_000).toISOString() };

  it("says the interviewer will be asked, and can be switched off", async () => {
    vi.mocked(api.listInterviews).mockResolvedValue([soon]);
    vi.mocked(api.setAutoFeedback).mockResolvedValue({ ...soon, auto_feedback_request: false });
    render(<InterviewsPanel applicationId="a1" />);
    expect(await screen.findByText(/Rina is emailed for feedback when the interview ends/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Don't ask automatically" }));
    await waitFor(() => expect(api.setAutoFeedback).toHaveBeenCalledWith("i1", false));
  });

  it("is honest when there is no address to ask at", async () => {
    vi.mocked(api.listInterviews).mockResolvedValue([{ ...soon, interviewer_email: null }]);
    render(<InterviewsPanel applicationId="a1" />);
    expect(await screen.findByText(/you'll need to collect their feedback yourself/)).toBeInTheDocument();
  });
});

describe("an invitation drafted on this visit", () => {
  const draft = { ...confirmed("none"), id: "i2", status: "draft" as const, confirmed_start: null, confirmed_label: null, confirmed_via: null, invitation_message_id: "m2", slots: [{ start: "2027-01-06T05:00:00+00:00", label: "Wed 06 Jan 2027, 10:30 IST" }] } as api.InterviewOut;
  const invite = {
    id: "m2", application_id: "a1", interview_id: "i2", kind: "interview_invitation", delivery_state: "draft", can_approve: true, can_edit: true,
    recipient_email: "asha@example.com", subject: "Interview", body: "Hi Asha", fixed_block: "", content_hash: "h",
  } as unknown as api.CandidateMessageOut;
  const soon = { ...confirmed("none"), auto_feedback_request: true, confirmed_start: new Date(Date.now() + 86_400_000).toISOString() };

  beforeEach(() => {
    vi.clearAllMocks();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("is brought into view to approve, and one already waiting on opening is left where it is", async () => {
    vi.mocked(api.listMessages).mockResolvedValue([invite]);
    vi.mocked(api.listInterviews).mockResolvedValueOnce([soon, draft]);
    const { unmount } = render(<InterviewsPanel applicationId="a1" />);
    await screen.findAllByTestId("interview");
    await new Promise((r) => setTimeout(r, 20));
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled();
    unmount();

    vi.mocked(api.listInterviews).mockResolvedValueOnce([soon]).mockResolvedValue([soon, draft]);
    vi.mocked(api.setAutoFeedback).mockResolvedValue({ ...soon, auto_feedback_request: false });
    render(<InterviewsPanel applicationId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Don't ask automatically" }));
    await waitFor(() => expect(Element.prototype.scrollIntoView).toHaveBeenCalledWith({ block: "nearest" }));
  });
});
