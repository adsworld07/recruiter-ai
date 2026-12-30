/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { InviteToApplyPanel } from "./invite-to-apply-panel";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({
  getInvitation: vi.fn(),
  draftInvitation: vi.fn(),
  approveMessages: vi.fn(),
}));

const view = (over: Partial<api.InvitationView> = {}): api.InvitationView => ({
  held: true, can_invite: true, reason: null, recipient_email: null,
  from_label: "Rina at Acme", reply_to: "rina@acme.test", message: null,
  preview: {
    subject: "Backend Engineer at Acme: would you be interested?",
    body: "Hi Asha,\n\nApply if it sounds good.",
    fixed_block: "Why you're receiving this: Acme saw your profile on LinkedIn.",
  },
  ...over,
});

const message = (over: Partial<api.CandidateMessageOut> = {}): api.CandidateMessageOut => ({
  id: "m1", application_id: "a1", hiring_goal_id: "g1", interview_id: null, kind: "apply_invitation",
  status: "draft", delivery_state: "draft", candidate_name: "Asha", recipient_email: "asha@example.com",
  reply_to: "rina@acme.test", subject: "s", body: "b", fixed_block: "f", content_hash: "h1",
  approved_by: null, approved_at: null, sent_at: null, error_detail: null, created_at: null,
  ...over,
} as api.CandidateMessageOut);

describe("InviteToApplyPanel (D32)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows the editable invitation and the fixed notice; nothing is sent on load", async () => {
    vi.mocked(api.getInvitation).mockResolvedValue(view());
    render(<InviteToApplyPanel applicationId="a1" />);
    expect(await screen.findByText(/Not yet applied: invite them to apply/)).toBeInTheDocument();
    expect(screen.getByLabelText("Subject")).toHaveValue("Backend Engineer at Acme: would you be interested?");
    expect(screen.getByText(/Why you're receiving this/)).toBeInTheDocument();
    expect(api.draftInvitation).not.toHaveBeenCalled();
    expect(api.approveMessages).not.toHaveBeenCalled();
  });

  it("needs an email; Send drafts exactly what's shown and approves that hash", async () => {
    vi.mocked(api.getInvitation).mockResolvedValueOnce(view()).mockResolvedValue(
      view({ message: message({ status: "approved", delivery_state: "sent" }) }),
    );
    vi.mocked(api.draftInvitation).mockResolvedValue(message());
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 1, queued: 1, batch_id: null, messages: [] });
    const onChanged = vi.fn();
    render(<InviteToApplyPanel applicationId="a1" onChanged={onChanged} />);
    await screen.findByLabelText("Their email");

    fireEvent.click(screen.getByRole("button", { name: "Send invitation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/email address first/);
    expect(api.draftInvitation).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Their email"), { target: { value: "asha@example.com" } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hi Asha — edited." } });
    // The assistant says what it did; the button names who it goes to.
    // The assistant's line, led by its glyph.
    expect((screen.getByText("I drafted this invitation from the job. Read it, then send it yourself.")).parentElement!.querySelector(".assistant-glyph")).not.toBeNull();
    expect((screen.getByText("I drafted this invitation from the job. Read it, then send it yourself.")).parentElement).toHaveClass("assistant-line");
    fireEvent.click(screen.getByRole("button", { name: "Send invitation to asha@example.com" }));
    await waitFor(() => expect(api.approveMessages).toHaveBeenCalled());
    expect(api.draftInvitation).toHaveBeenCalledWith("a1", {
      email: "asha@example.com",
      subject: "Backend Engineer at Acme: would you be interested?",
      body: "Hi Asha — edited.",
    });
    expect(api.approveMessages).toHaveBeenCalledWith([
      { message_id: "m1", recipient_email: "asha@example.com", content_hash: "h1" },
    ]);
    expect(await screen.findByText(/Sent to the candidate/)).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalled();
  });

  it("gives the server's reason when an invitation can't be sent, with no Send", async () => {
    vi.mocked(api.getInvitation).mockResolvedValue(
      view({ can_invite: false, reason: "The job page isn't published, so there's nothing to apply to." }),
    );
    render(<InviteToApplyPanel applicationId="a1" />);
    expect(await screen.findByText(/isn't published/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Send invitation/ })).toBeNull();
  });

  it("renders nothing for someone who has applied", async () => {
    vi.mocked(api.getInvitation).mockResolvedValue(view({ held: false }));
    const { container } = render(<InviteToApplyPanel applicationId="a1" />);
    await waitFor(() => expect(api.getInvitation).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
