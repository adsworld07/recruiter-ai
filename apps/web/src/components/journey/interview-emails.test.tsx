import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { InterviewEmails } from "./interview-emails";
import * as api from "@/lib/api";

vi.mock("@/lib/api", async (o) => ({ ...(await o<typeof import("@/lib/api")>()), approveMessages: vi.fn(), editMessage: vi.fn() }));

const msg = (id: string, kind: api.MessageKind, over: Partial<api.CandidateMessageOut> = {}) => ({
  id, kind, application_id: "a", hiring_goal_id: "g", interview_id: "i", status: "draft", delivery_state: "draft", candidate_name: "Asha",
  recipient_email: "asha@example.com", reply_to: "rina@example.com", from_label: "Acme", subject: `Subject ${id}`, body: `Body ${id}`,
  fixed_block: `Block ${id}`, content_hash: `hash-${id}`, approved_by: null, approved_at: null, sent_at: null, error_detail: null, created_at: null,
  can_edit: true, can_approve: true, can_cancel: true, can_retry: false, can_confirm_delivery: false, ...over,
}) as api.CandidateMessageOut;
const three = [msg("inv", "interview_invitation"), msg("con", "interview_confirmation"), msg("rem", "interview_reminder")];

describe("one approval for the invitation, the confirmation and the reminder (D37)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows all three in full and sends exactly those words to that address", async () => {
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 3, queued: 1, batch_id: "b", messages: [] });
    const onChanged = vi.fn();
    render(<InterviewEmails messages={three} onChanged={onChanged} />);
    for (const id of ["inv", "con", "rem"]) {
      expect(screen.getByDisplayValue(`Body ${id}`)).toBeInTheDocument();
      expect(screen.getByText(new RegExp(`Block ${id}`))).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole("button", { name: "Approve all 3" }));
    expect(api.approveMessages).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("group", { name: "Confirm sending" })).getByRole("button", { name: /asha@example.com/ }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(api.approveMessages).toHaveBeenCalledWith(
      ["inv", "con", "rem"].map((id) => ({ message_id: id, recipient_email: "asha@example.com", content_hash: `hash-${id}` })));
  });

  it("saves edited words first, so what was on screen is what is approved", async () => {
    vi.mocked(api.editMessage).mockResolvedValue(msg("con", "interview_confirmation", { body: "See you then", content_hash: "new-hash" }));
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 3, queued: 1, batch_id: "b", messages: [] });
    render(<InterviewEmails messages={three} onChanged={vi.fn()} />);
    fireEvent.change(screen.getByDisplayValue("Body con"), { target: { value: "See you then" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve all 3" }));
    fireEvent.click(screen.getByRole("button", { name: /Send to asha/ }));
    await waitFor(() => expect(api.approveMessages).toHaveBeenCalled());
    expect(api.editMessage).toHaveBeenCalledWith("con", { subject: "Subject con", body: "See you then" });
    expect(vi.mocked(api.approveMessages).mock.calls[0][0][1].content_hash).toBe("new-hash");
  });

  it("a later email can be left out", async () => {
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 2, queued: 1, batch_id: "b", messages: [] });
    render(<InterviewEmails messages={three} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole("checkbox", { name: /reminder/i }));
    fireEvent.click(screen.getByRole("button", { name: "Approve 2" }));
    fireEvent.click(screen.getByRole("button", { name: /Send to asha/ }));
    await waitFor(() => expect(api.approveMessages).toHaveBeenCalled());
    expect(vi.mocked(api.approveMessages).mock.calls[0][0].map((i) => i.message_id)).toEqual(["inv", "con"]);
  });

  it("after a time is agreed, the emails carry it, and a reminder for an interview within a day is left out", async () => {
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 1, queued: 1, batch_id: "b", messages: [] });
    const soon = new Date(Date.now() + 10 * 60_000).toISOString();
    const followups = [
      msg("con", "interview_confirmation", { fixed_block: "When: [the time they choose]\nWhat: Technical" }),
      msg("rem", "interview_reminder", { fixed_block: "When: [the time they choose]" }),
    ];
    render(<InterviewEmails messages={followups} onChanged={vi.fn()} agreed={{ start: soon, label: "Sun 20 Dec 2026, 16:22–16:37 IST" }} />);
    expect(screen.queryByText(/the time they choose/)).toBeNull();
    expect(screen.getByText(/When: Sun 20 Dec 2026, 16:22–16:37 IST/)).toBeInTheDocument();
    expect(screen.getByText(/Sent when you approve/)).toBeInTheDocument();
    expect(screen.getByText(/Not needed: the interview is less than a day away/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Reminder/ })).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: /^Approve/ }));
    fireEvent.click(within(screen.getByRole("group", { name: "Confirm sending" })).getByRole("button", { name: /asha@example.com/ }));
    await waitFor(() => expect(api.approveMessages).toHaveBeenCalledWith([{ message_id: "con", recipient_email: "asha@example.com", content_hash: "hash-con" }]));
  });
});
