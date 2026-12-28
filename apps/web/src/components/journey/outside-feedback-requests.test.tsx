import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type * as api from "@/lib/api";
import * as sapi from "@/lib/sourcing-api";
import { OutsideFeedbackRequests } from "./outside-feedback-requests";

const request = (over: Partial<sapi.FeedbackRequestOut>): sapi.FeedbackRequestOut => ({
  id: "r1", application_id: "a1", interview_id: "i1", reviewer_name: "Robin", reviewer_email: "robin@example.com",
  interview_type: "Introduction call", status: "open", email_state: "sent", expires_at: null, created_at: null,
  submitted_at: null, feedback_id: null, automatic: true, asked_at: null, ...over,
});
const show = async (over: Partial<sapi.FeedbackRequestOut>) => {
  vi.spyOn(sapi, "listFeedbackRequests").mockResolvedValue([request(over)]);
  render(<OutsideFeedbackRequests applicationId="a1" interviews={[]} onChanged={async () => {}} />);
  return (await screen.findByText("Robin")).closest("li")!;
};
afterEach(() => vi.restoreAllMocks());

it("does not claim someone was asked before the interview has happened", async () => {
  const row = await show({});
  expect(row).toHaveTextContent("Has the link to prepare. Asked for feedback when the interview ends.");
  expect(row).not.toHaveTextContent(/ended|Waiting for their feedback/);
});

it("says they were asked once the interview has ended", async () => {
  expect(await show({ asked_at: "2026-12-18T05:30:00Z" })).toHaveTextContent("Waiting for their feedback · asked automatically when the interview ended");
});

it("offers interviews that took place, told apart by their time, and not cancelled ones", async () => {
  vi.spyOn(sapi, "listFeedbackRequests").mockResolvedValue([]);
  const iv = (id: string, status: string, confirmed_label: string | null) => ({ id, status, confirmed_label, interview_type: "Introduction call", interviewer_name: "Robin" }) as api.InterviewOut;
  render(<OutsideFeedbackRequests applicationId="a1" onChanged={async () => {}}
    interviews={[iv("i1", "confirmed", "Fri 18 Dec, 10:30"), iv("i2", "cancelled", null), iv("i3", "proposed", null)]} />);
  fireEvent.click(screen.getByRole("button", { name: "Ask for feedback by link" }));
  expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual([
    "Not linked to a scheduled interview", "Introduction call with Robin, Fri 18 Dec, 10:30", "Introduction call with Robin"]);
});

it("problem 6: can open with the request form showing", async () => {
  vi.spyOn(sapi, "listFeedbackRequests").mockResolvedValue([]);
  render(<OutsideFeedbackRequests applicationId="a1" interviews={[]} onChanged={async () => {}} startOpen />);
  expect(await screen.findByLabelText("Their name")).toBeInTheDocument();
  expect(screen.getByLabelText("Their email")).toBeInTheDocument();
});
