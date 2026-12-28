/** Recruiter run, 23 Dec 2026: scheduling for a role in another country, and being told before a double booking. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { InterviewForm, InterviewsPanel } from "./interviews-panel";

vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ user: { user_id: "u1", name: "Rohan" } }) }));

const calendar = { providers: [], setup_needed: false, connection: null, members: [
  { user_id: "u1", name: "Rohan", email: "r@example.com", calendar: { provider_label: "Google Calendar", status: "active" } }] } as unknown as api.CalendarStatusOut;
// 10:00 in London is 15:30 in India (January).
const londonTimes = { slots: [
  { start: "2027-01-05T10:00:00+00:00", local: "2027-01-05T10:00", label: "Tue 05 Jan 2027, 10:00–10:45 GMT (Europe/London)" },
  { start: "2027-01-05T12:00:00+00:00", local: "2027-01-05T12:00", label: "Tue 05 Jan 2027, 12:00–12:45 GMT (Europe/London)" },
  { start: "2027-01-06T10:00:00+00:00", local: "2027-01-06T10:00", label: "Wed 06 Jan 2027, 10:00–10:45 GMT (Europe/London)" },
], checked: ["Rohan"], not_connected: [], unreadable: [], message: "Free for Rohan." };

const base = {
  application_id: "a1", previous_interview_id: null, interview_type: "Technical", interviewer_name: "Rohan", interviewer_email: "r@example.com",
  interviewer_user_id: "u1", duration_minutes: 45, timezone: "Asia/Kolkata", location: null, meeting_url: "https://meet.example.com/a",
  slots: [{ start: "2030-12-20T05:00:00Z", label: "Fri 20 Dec 2030, 10:30" }], confirmed_start: null, confirmed_label: null,
  confirmed_via: null, candidate_note: null, status_reason: null, is_upcoming: true, invitation_message_id: null, invitation_state: null,
  cancellation_message_id: null, cancellation_state: null, can_confirm: false, can_complete: false, can_cancel: true,
  can_reschedule: true, calendar_state: "none", calendar_provider_label: null, calendar_detail: null, created_at: null,
} as const;
const show = (...rows: object[]) => vi.spyOn(api, "listInterviews").mockResolvedValue(rows as unknown as api.InterviewOut[]);

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  const real = Intl.DateTimeFormat.prototype.resolvedOptions;
  vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockImplementation(function (this: Intl.DateTimeFormat) {
    return { ...real.call(this), timeZone: "Asia/Kolkata" };
  });
  vi.spyOn(api, "getCalendarStatus").mockResolvedValue(calendar);
  vi.spyOn(api, "listMessages").mockResolvedValue([]);
  vi.spyOn(api, "listRoleReviews").mockResolvedValue([]);
  vi.spyOn(api, "findFreeTimes").mockResolvedValue(londonTimes as api.FreeTimesOut);
});
afterEach(() => vi.restoreAllMocks());

const form = (over: Partial<React.ComponentProps<typeof InterviewForm>> = {}) =>
  render(<InterviewForm applicationId="a1" submitLabel="Draft invitation" onSubmit={vi.fn()} onCancel={vi.fn()} {...over} />);

describe("a role in London, booked from India", () => {
  it("starts in London time and says so", async () => {
    form({ rolePlace: "London, hybrid" });
    await waitFor(() => expect(api.findFreeTimes).toHaveBeenCalledWith("a1", expect.objectContaining({ timezone: "Europe/London" })));
    expect(screen.getByLabelText(/Time zone/)).toHaveValue("Europe/London");
    expect(screen.getByText(/Times are in London time, where the role is/)).toBeInTheDocument();
    // Each time also says when it is for the person booking it.
    const slot = await screen.findByRole("button", { name: /Tue 05 Jan 2027, 10:00/ });
    expect(slot).toHaveTextContent("10:00");
    expect(slot).toHaveTextContent("15:30 for you");
  });

  it("stays in the recruiter's own time when the place says nothing", async () => {
    form({ rolePlace: "Remote" });
    expect(await screen.findByLabelText(/Time zone/)).toHaveValue("Asia/Kolkata");
    expect(screen.queryByText(/where the role is/)).toBeNull();
  });

  it("reads the calendar again when the time zone changes, and keeps the moment that was picked", async () => {
    form({ rolePlace: "London" });
    fireEvent.click(await screen.findByRole("button", { name: /Tue 05 Jan 2027, 10:00/ }));
    fireEvent.click(screen.getByRole("button", { name: "Add another time" }));
    fireEvent.change(screen.getByLabelText("Offered time 2"), { target: { value: "2027-01-07T09:00" } });
    fireEvent.change(screen.getByLabelText(/Time zone/), { target: { value: "Asia/Kolkata" } });
    await waitFor(() => expect(api.findFreeTimes).toHaveBeenLastCalledWith("a1", expect.objectContaining({ timezone: "Asia/Kolkata" })));
    expect(screen.getByLabelText("Offered time 1")).toHaveValue("2027-01-05T15:30"); // the same moment
    expect(screen.getByLabelText("Offered time 2")).toHaveValue("2027-01-07T09:00"); // typed: left as typed
  });
});

describe("the free times", () => {
  it("are grouped by day, and a second press takes one back", async () => {
    form({ rolePlace: "London" });
    const day = await screen.findByRole("group", { name: "Tue 5 Jan" });
    expect(within(day).getAllByRole("button")).toHaveLength(2);
    const ten = within(day).getByRole("button", { name: /10:00/ });
    fireEvent.click(ten);
    expect(ten).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(ten);
    expect(ten).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByLabelText("Offered time 1")).toHaveValue("");
  });
});

describe("the form", () => {
  it("calls a first interview a first interview, whatever the job", async () => {
    form();
    expect(await screen.findByLabelText("Interview type")).toHaveValue("First interview");
  });

  it("offers the client contacts already on this role", async () => {
    form({ contacts: [{ name: "Vivek Shah", email: "vivek@client.example.com" }] });
    fireEvent.change(await screen.findByRole("combobox", { name: "Interviewer" }), { target: { value: "other" } });
    fireEvent.change(screen.getByLabelText("Interviewer's name"), { target: { value: "Vivek Shah" } });
    expect(screen.getByLabelText(/^Interviewer email/)).toHaveValue("vivek@client.example.com");
  });
});

describe("a time the interviewer is already booked for", () => {
  const warning = "Tue 29 Dec 2026, 10:00 IST overlaps another confirmed interview with Rohan.";
  const draft = { ...base, id: "d1", status: "draft", can_correct: true, can_reschedule: false };

  it("is said on the interview itself, beside what is approved", async () => {
    show(draft);
    vi.spyOn(api, "correctInterview").mockResolvedValue({ interview: draft, invitation: null, followups: [], warnings: [warning] } as never);
    render(<InterviewsPanel applicationId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Change this draft" }));
    fireEvent.click(await screen.findByRole("button", { name: "Save the draft" }));
    const card = await screen.findByRole("article", { name: /Draft/ });
    expect(await within(card).findByText(warning)).toBeInTheDocument();
  });

  it("is said after rescheduling too", async () => {
    const old = { ...base, id: "o1", status: "confirmed", confirmed_start: "2030-12-18T05:00:00Z", confirmed_label: "Wed 18 Dec 2030, 10:30" };
    const list = show(old);
    vi.spyOn(api, "rescheduleInterview").mockImplementation(async () => {
      list.mockResolvedValue([{ ...draft, previous_interview_id: "o1" }, old] as unknown as api.InterviewOut[]);
      return { interview: draft, invitation: null, followups: [], warnings: [warning] } as never;
    });
    render(<InterviewsPanel applicationId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Reschedule" }));
    fireEvent.change(await screen.findByLabelText("Offered time 1"), { target: { value: "2030-12-21T10:30" } });
    fireEvent.click(screen.getByRole("button", { name: "Draft new times" }));
    expect(await within(await screen.findByRole("article", { name: /Draft/ })).findByText(warning)).toBeInTheDocument();
  });
});

describe("before it is approved or cancelled", () => {
  it("names the emails the interviewers get", async () => {
    show({ ...base, id: "d1", status: "draft", with_whom: "Rohan and Vivek", panel: [{ user_id: null, name: "Vivek", email: "v@example.com" }] });
    render(<InterviewsPanel applicationId="a1" />);
    const card = await screen.findByRole("article", { name: /Draft/ });
    expect(within(card).getByText(/Rohan and Vivek are emailed the details once a time is chosen/)).toBeInTheDocument();
    expect(within(card).getByText(/calendar invitation/)).toBeInTheDocument();
  });

  it("says what cancelling a booked interview does", async () => {
    show({ ...base, id: "c1", status: "confirmed", confirmed_start: "2030-12-18T05:00:00Z", confirmed_label: "Wed 18 Dec 2030, 10:30",
      calendar_state: "created", invitation_state: "sent" });
    render(<InterviewsPanel applicationId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel interview" }));
    expect(screen.getByText(/draft an email telling the candidate, for you to approve/)).toBeInTheDocument();
    expect(screen.getByText(/Rohan is told by email straight away/)).toBeInTheDocument();
    expect(screen.getByText(/comes off the calendar/)).toBeInTheDocument();
  });

  it("says once that the candidate needs other times", async () => {
    show({ ...base, id: "p1", status: "proposed", invitation_state: "sent", candidate_note: "Mornings are best." });
    render(<InterviewsPanel applicationId="a1" />);
    const card = await screen.findByTestId("interview");
    expect(within(card).queryByText(/Waiting for the candidate/)).toBeNull();
    expect(within(card).getByText("Needs new times")).toBeInTheDocument();
    expect(within(card).getByRole("note")).toHaveTextContent("None of these times work for the candidate. They wrote: “Mornings are best.”");
  });
});
