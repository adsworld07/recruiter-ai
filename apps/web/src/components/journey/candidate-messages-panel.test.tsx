/// <reference types="@testing-library/jest-dom" />
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { CandidateMessagesPanel } from "./candidate-messages-panel";

const draft = {
  id: "m1", application_id: "a1", hiring_goal_id: "g1", interview_id: null, kind: "general", status: "draft", delivery_state: "draft",
  candidate_name: "Asha", recipient_email: "asha@example.com", reply_to: null, subject: "About the role", body: "Hi Asha,", fixed_block: "",
  content_hash: "h", approved_by: null, approved_at: null, sent_at: null, error_detail: null, created_at: null,
  can_edit: true, can_approve: true, can_cancel: true, can_retry: false, can_confirm_delivery: false,
} as unknown as api.CandidateMessageOut;

describe("Write an email, from the bar's menu (recruiter run, findings 45 and 57)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "listDecisions").mockResolvedValue([]);
  });

  it("opens the email straight away, with the cursor in the message", async () => {
    const list = vi.spyOn(api, "listMessages").mockResolvedValue([]);
    const start = vi.spyOn(api, "draftMessage").mockImplementation(async () => { list.mockResolvedValue([draft]); return draft; });
    const { rerender } = render(<CandidateMessagesPanel applicationId="a1" hasEmail write={0} />);
    await screen.findByText(/No emails to this candidate yet/);
    expect(start).not.toHaveBeenCalled();
    rerender(<CandidateMessagesPanel applicationId="a1" hasEmail write={1} />);
    await waitFor(() => expect(screen.getByLabelText("Message")).toHaveFocus());
    expect(start).toHaveBeenCalledTimes(1);
  });

  it("goes back to the email already being written instead of starting another", async () => {
    vi.spyOn(api, "listMessages").mockResolvedValue([draft]);
    const start = vi.spyOn(api, "draftMessage");
    const { rerender } = render(<CandidateMessagesPanel applicationId="a1" hasEmail write={0} />);
    await screen.findByLabelText("Message");
    rerender(<CandidateMessagesPanel applicationId="a1" hasEmail write={1} />);
    await waitFor(() => expect(screen.getByLabelText("Message")).toHaveFocus());
    expect(start).not.toHaveBeenCalled();
  });
});

it("after Undo elsewhere, it no longer says they are not progressing (recruiter run, finding 201)", async () => {
  vi.restoreAllMocks();
  vi.spyOn(api, "listMessages").mockResolvedValue([]);
  const decisions = vi.spyOn(api, "listDecisions").mockResolvedValue([{ is_current: true, by: "recruiter", action: "reject" }] as never);
  const { rerender } = render(<CandidateMessagesPanel applicationId="a1" hasEmail refreshKey={0} />);
  await screen.findByRole("button", { name: "Draft rejection email" });
  decisions.mockResolvedValue([]);
  rerender(<CandidateMessagesPanel applicationId="a1" hasEmail refreshKey={1} />);
  await waitFor(() => expect(screen.queryByRole("button", { name: "Draft rejection email" })).toBeNull());
  expect(screen.queryByText(/they have not been told/)).toBeNull();
});
