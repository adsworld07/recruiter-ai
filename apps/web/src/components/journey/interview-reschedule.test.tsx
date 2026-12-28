/** Problem 2: while new times wait to be sent, both cards say what still stands. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { InterviewsPanel } from "./interviews-panel";

vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { user_id: "u1", name: "Rina" } }) }));
afterEach(() => vi.restoreAllMocks());

const base = {
  application_id: "a1", previous_interview_id: null, interview_type: "Technical", interviewer_name: "Dev", interviewer_email: null,
  interviewer_user_id: null, duration_minutes: 45, timezone: "Asia/Kolkata", location: null, meeting_url: null,
  slots: [{ start: "2030-12-20T05:00:00Z", label: "Fri 20 Dec 2030, 10:30" }], confirmed_start: null, confirmed_label: null,
  confirmed_via: null, candidate_note: null, status_reason: null, is_upcoming: true, invitation_message_id: null, invitation_state: null,
  cancellation_message_id: null, cancellation_state: null, can_confirm: false, can_complete: false, can_cancel: true,
  can_reschedule: true, calendar_state: "none", calendar_provider_label: null, calendar_detail: null, created_at: null,
} as const;

it("says the booked interview stands until the new times are sent", async () => {
  vi.spyOn(api, "listMessages").mockResolvedValue([]);
  vi.spyOn(api, "listInterviews").mockResolvedValue([
    { ...base, id: "new", status: "draft", previous_interview_id: "old", can_reschedule: false },
    { ...base, id: "old", status: "confirmed", confirmed_start: "2030-12-18T05:00:00Z", confirmed_label: "Wed 18 Dec 2030, 10:30" },
  ] as unknown as api.InterviewOut[]);
  render(<InterviewsPanel applicationId="a1" />);

  const old = await screen.findByRole("article", { name: "Technical interview, Confirmed" });
  expect(within(old).getByText(/stands until the new times are sent/i)).toBeInTheDocument();
  const fresh = screen.getByRole("article", { name: "Technical interview, Draft" });
  expect(within(fresh).getByText(/interview on Wed 18 Dec 2030, 10:30 still stands/i)).toBeInTheDocument();
  expect(within(fresh).getByRole("button", { name: "Discard new times" })).toBeInTheDocument();
});

it("corrects a draft with everything already filled in", async () => {
  const draft = { ...base, id: "d1", status: "draft", can_reschedule: false, can_correct: true, meeting_url: "https://meet.example.com/a" };
  vi.spyOn(api, "listMessages").mockResolvedValue([]);
  vi.spyOn(api, "listInterviews").mockResolvedValue([draft] as unknown as api.InterviewOut[]);
  vi.spyOn(api, "getCalendarStatus").mockResolvedValue({ members: [] } as never);
  const correct = vi.spyOn(api, "correctInterview").mockResolvedValue({} as never);
  render(<InterviewsPanel applicationId="a1" />);
  fireEvent.click(await screen.findByRole("button", { name: "Change this draft" }));
  // 05:00 UTC is 10:30 in the interview's own time zone, whatever the recruiter's browser says.
  const time = screen.getByLabelText("Offered time 1");
  expect(time).toHaveValue("2030-12-20T10:30");
  fireEvent.change(time, { target: { value: "2030-12-20T12:00" } });
  fireEvent.click(screen.getByRole("button", { name: "Save the draft" }));
  await waitFor(() => expect(correct).toHaveBeenCalledWith("d1", expect.objectContaining({
    slots: ["2030-12-20T12:00"], timezone: "Asia/Kolkata", duration_minutes: 45, interviewer_name: "Dev", meeting_url: "https://meet.example.com/a" })));
});

it("doesn't say it is waiting for the candidate when the invitation wasn't sent", async () => {
  vi.spyOn(api, "listMessages").mockResolvedValue([]);
  vi.spyOn(api, "listInterviews").mockResolvedValue([
    { ...base, id: "p1", status: "proposed", invitation_state: "not_sent" },
    { ...base, id: "p2", status: "proposed", invitation_state: "sent", interview_type: "Final" },
  ] as unknown as api.InterviewOut[]);
  render(<InterviewsPanel applicationId="a1" />);
  const unsent = await screen.findByRole("article", { name: "Technical interview, Proposed" });
  expect(within(unsent).getByText("The invitation wasn't sent, so the candidate can't choose a time yet.")).toBeInTheDocument();
  expect(within(unsent).queryByText(/Waiting for the candidate/)).toBeNull();
  expect(within(screen.getByRole("article", { name: "Final interview, Proposed" })).getByText(/Waiting for the candidate/)).toBeInTheDocument();
});

it("when an approved cancellation is sent, the interview leaves the upcoming list without a reload", async () => {
  const cancelled = { ...base, id: "c1", status: "cancelled", cancellation_message_id: "m1", cancellation_state: "queued" };
  const msg = (delivery_state: string) => ({ id: "m1", kind: "interview_cancellation", delivery_state, recipient_email: "asha@example.com",
    subject: "Interview cancelled", body: "Hi Asha", content_hash: "h", can_edit: false, can_approve: false, can_cancel: delivery_state === "queued",
    can_retry: false, can_confirm_delivery: false, approved_at: "2030-12-01T00:00:00Z" });
  const messages = vi.spyOn(api, "listMessages").mockResolvedValue([msg("queued")] as never);
  const interviews = vi.spyOn(api, "listInterviews").mockResolvedValue([cancelled] as unknown as api.InterviewOut[]);
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    render(<InterviewsPanel applicationId="a1" />);
    expect(await screen.findByRole("button", { name: "Don't send" })).toBeInTheDocument();
    messages.mockResolvedValue([msg("sent")] as never);
    interviews.mockResolvedValue([{ ...cancelled, cancellation_state: "sent" }] as unknown as api.InterviewOut[]);
    const before = interviews.mock.calls.length;
    await vi.advanceTimersByTimeAsync(5500);
    await waitFor(() => expect(interviews.mock.calls.length).toBeGreaterThan(before));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Don't send" })).toBeNull());
    expect(screen.getByText(/Past and cancelled \(1\)/)).toBeInTheDocument();
  } finally {
    vi.useRealTimers();
  }
});

it("after the interview has happened, its unsent confirmation and reminder are offered for discarding, not sending", async () => {
  const past = new Date(Date.now() - 60 * 60_000).toISOString();
  const draft = (id: string, kind: string) => ({ id, kind, interview_id: "e1", delivery_state: "draft", status: "draft", recipient_email: "asha@example.com",
    subject: "s", body: "b", fixed_block: "When: [the time they choose]", content_hash: id, can_edit: true, can_approve: true, can_cancel: true,
    can_retry: false, can_confirm_delivery: false, approved_at: null });
  vi.spyOn(api, "listMessages").mockResolvedValue([draft("c", "interview_confirmation"), draft("r", "interview_reminder")] as never);
  vi.spyOn(api, "listInterviews").mockResolvedValue([
    { ...base, id: "e1", status: "confirmed", confirmed_start: past, confirmed_label: "Today, 10:00", duration_minutes: 15 },
  ] as unknown as api.InterviewOut[]);
  const cancel = vi.spyOn(api, "cancelMessage").mockResolvedValue({} as never);
  render(<InterviewsPanel applicationId="a1" />);
  expect(await screen.findByText(/The interview has ended, so the confirmation and reminder drafted for it aren't needed/)).toBeInTheDocument();
  expect(screen.queryByText("Also tell them by email?")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Discard them" }));
  await waitFor(() => expect(cancel).toHaveBeenCalledTimes(2));
});
