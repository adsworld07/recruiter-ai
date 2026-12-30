/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { MessageCard } from "./message-card";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({
  approveMessages: vi.fn(),
  editMessage: vi.fn(),
  cancelMessage: vi.fn(),
  retryMessage: vi.fn(),
  confirmMessageDelivery: vi.fn(),
  whatsappLink: vi.fn(),
}));

const draft: api.CandidateMessageOut = {
  id: "m1", application_id: "a1", hiring_goal_id: "g1", interview_id: null, kind: "rejection", status: "draft",
  delivery_state: "draft", candidate_name: "Asha", recipient_email: "asha@example.com", reply_to: "rina@example.com",
  subject: "Your application", body: "Hi Asha,\n\nThank you.", fixed_block: "", content_hash: "h".repeat(64),
  approved_by: null, approved_at: null, sent_at: null, error_detail: null, created_at: "2026-12-12T00:00:00Z",
  can_edit: true, can_approve: true, can_cancel: true, can_retry: false, can_confirm_delivery: false,
};

describe("MessageCard", () => {
  it("138: discarding asks once more, in place, so a second click can't discard the next person's", async () => {
    vi.mocked(api.cancelMessage).mockResolvedValue({ ...draft, status: "cancelled" });
    render(<MessageCard message={draft} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Discard draft" }));
    expect(api.cancelMessage).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Discard it" }));
    await waitFor(() => expect(api.cancelMessage).toHaveBeenCalledWith("m1"));
  });

  beforeEach(() => vi.clearAllMocks());

  it("asks for a second confirmation naming the recipient, then approves the exact content", async () => {
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 1, queued: 1, batch_id: null, messages: [] });
    const onChanged = vi.fn();
    render(<MessageCard message={draft} onChanged={onChanged} />);
    // The assistant's line, led by its glyph.
    expect((screen.getByText(/^I drafted this rejection email for Asha\./)).parentElement!.querySelector(".assistant-glyph")).not.toBeNull();
    expect((screen.getByText(/^I drafted this rejection email for Asha\./)).parentElement).toHaveClass("assistant-line");
    fireEvent.click(screen.getByRole("button", { name: "Approve and send to Asha" }));
    expect(api.approveMessages).not.toHaveBeenCalled();
    expect(screen.getByRole("group", { name: "Confirm sending" })).toHaveTextContent("cannot be recalled");
    fireEvent.click(screen.getByRole("button", { name: "Send to asha@example.com" }));
    await waitFor(() =>
      expect(api.approveMessages).toHaveBeenCalledWith([
        { message_id: "m1", recipient_email: "asha@example.com", content_hash: "h".repeat(64) },
      ]),
    );
    expect(onChanged).toHaveBeenCalled();
  });

  it("says the added details go above the sign-off, as they do in the email", () => {
    const body = "Hi Asha,\n\nPlease choose a time.\n\nKind regards,\nRina";
    const { rerender } = render(<MessageCard message={{ ...draft, body, fixed_block: "When: Monday" }} onChanged={vi.fn()} />);
    expect(screen.getByText(/Added by Recruiter AI above your sign-off/)).toBeInTheDocument();
    rerender(<MessageCard key="b" message={{ ...draft, body: "Hi Asha,\n\nSee you.", fixed_block: "When: Monday" }} onChanged={vi.fn()} />);
    expect(screen.getByText("Added by Recruiter AI below your message (not editable)")).toBeInTheDocument();
  });

  it("shows a sent message in the order it was read: details, then the sign-off", () => {
    const body = "Hi Asha,\n\nPlease choose a time.\n\nKind regards,\nRina";
    const { container } = render(<MessageCard message={{ ...draft, body, fixed_block: "When: Monday", can_edit: false }} onChanged={vi.fn()} />);
    const text = container.textContent!;
    expect(text.indexOf("When: Monday")).toBeLessThan(text.indexOf("Kind regards"));
  });

  it("45: an edited message is approved as it reads on screen, without a separate save", async () => {
    vi.mocked(api.editMessage).mockResolvedValue({ ...draft, body: "changed", content_hash: "n".repeat(64) });
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 1, queued: 1, batch_id: null, messages: [] });
    render(<MessageCard message={draft} onChanged={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "changed" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve and send to Asha" }));
    // The last step has the cursor, and the words can't change under it.
    const send = screen.getByRole("button", { name: "Send to asha@example.com" });
    expect(send).toHaveFocus();
    expect(screen.getByLabelText("Message")).toHaveAttribute("readonly");
    expect(api.editMessage).not.toHaveBeenCalled();
    fireEvent.click(send);
    await waitFor(() => expect(api.approveMessages).toHaveBeenCalledWith([
      { message_id: "m1", recipient_email: "asha@example.com", content_hash: "n".repeat(64) }]));
    expect(api.editMessage).toHaveBeenCalledWith("m1", { subject: "Your application", body: "changed" });
  });

  it("if the edit can't be saved, nothing is approved", async () => {
    vi.mocked(api.editMessage).mockRejectedValue(new Error("It changed since you opened it."));
    render(<MessageCard message={draft} onChanged={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "changed" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve and send to Asha" }));
    fireEvent.click(screen.getByRole("button", { name: "Send to asha@example.com" }));
    expect(await screen.findByText("It changed since you opened it.")).toBeInTheDocument();
    expect(api.approveMessages).not.toHaveBeenCalled();
  });

  it("an edited message can still be saved for later without approving it", async () => {
    vi.mocked(api.editMessage).mockResolvedValue({ ...draft, body: "changed" });
    render(<MessageCard message={draft} onChanged={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "changed" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.editMessage).toHaveBeenCalledWith("m1", { subject: "Your application", body: "changed" }));
    expect(api.approveMessages).not.toHaveBeenCalled();
  });

  it("an unconfirmed delivery offers confirmation, never a resend", () => {
    render(
      <MessageCard
        message={{ ...draft, status: "sending", delivery_state: "unconfirmed", can_edit: false, can_approve: false, can_cancel: false, can_confirm_delivery: true }}
        onChanged={vi.fn()}
      />,
    );
    expect(screen.getByText(/Delivery unconfirmed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "It was delivered" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Retry|Approve/ })).not.toBeInTheDocument();
  });

  describe("sharing approved words in WhatsApp (B-19)", () => {
    const sent = { ...draft, kind: "interview_invitation" as const, status: "sent", delivery_state: "sent" as const, can_edit: false, can_approve: false, can_cancel: false };

    it("opens WhatsApp with words already approved and never claims they were sent", async () => {
      vi.mocked(api.whatsappLink).mockResolvedValue({ url: "https://wa.me/919876543210?text=Hi" });
      const tab = { location: { href: "" }, opener: {} as unknown, close: vi.fn() };
      const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
      render(<MessageCard message={sent} onChanged={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: "Open in WhatsApp" }));
      await waitFor(() => expect(tab.location.href).toBe("https://wa.me/919876543210?text=Hi"));
      expect(open).toHaveBeenCalledWith("", "_blank"); // during the click, or the browser blocks it
      expect(screen.getByText(/press send there/)).toBeInTheDocument();
    });

    it("says why when there is no number, and leaves no empty tab", async () => {
      vi.mocked(api.whatsappLink).mockRejectedValue(new Error("There is no phone number with a country code for this person."));
      const tab = { location: { href: "" }, opener: {}, close: vi.fn() };
      vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
      render(<MessageCard message={sent} onChanged={vi.fn()} />);
      fireEvent.click(screen.getByRole("button", { name: "Open in WhatsApp" }));
      expect(await screen.findByText(/no phone number/)).toBeInTheDocument();
      expect(tab.close).toHaveBeenCalled();
    });

    it("isn't offered for a draft or a rejection", () => {
      const { rerender } = render(<MessageCard message={{ ...draft, kind: "general" }} onChanged={vi.fn()} />);
      expect(screen.queryByRole("button", { name: "Open in WhatsApp" })).toBeNull();
      rerender(<MessageCard message={{ ...sent, kind: "rejection" }} onChanged={vi.fn()} />);
      expect(screen.queryByRole("button", { name: "Open in WhatsApp" })).toBeNull();
    });
  });

  it("never claims the assistant wrote an email the recruiter may have written", () => {
    render(<MessageCard message={{ ...draft, kind: "general" }} onChanged={vi.fn()} />);
    expect(screen.queryByText(/I drafted/)).toBeNull();
    expect(screen.getByRole("button", { name: "Approve and send to Asha" })).toBeInTheDocument();
  });
});

it("names the role-closed email in a sentence (finding 99)", () => {
  render(<MessageCard message={{ ...draft, kind: "role_closed" }} onChanged={vi.fn()} />);
  expect(screen.getByText(/^I drafted this email about the role closing for Asha\./)).toBeInTheDocument();
});

it("a sent email says where the reply comes and how to keep it here (finding 74)", () => {
  const sent = { ...draft, kind: "general" as const, delivery_state: "sent" as const, status: "sent", can_edit: false, can_approve: false, can_cancel: false };
  const { rerender } = render(<MessageCard message={sent} onChanged={vi.fn()} />);
  expect(screen.getByText("Their reply comes to rina@example.com, not to this page. To keep it here, tell me what they said, or add a note under Interviews.")).toBeInTheDocument();
  rerender(<MessageCard message={{ ...sent, kind: "rejection" }} onChanged={vi.fn()} />);
  expect(screen.queryByText(/not to this page/)).toBeNull();
});
