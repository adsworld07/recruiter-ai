/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ScreeningApprovalPanel, SCREENING_REFRESH_MS } from "./screening-approval-panel";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({
  listScreeningCommunications: vi.fn(),
  approveScreeningCommunication: vi.fn(),
  declineScreeningCommunication: vi.fn(),
  retryScreeningCommunication: vi.fn(),
  confirmScreeningDelivery: vi.fn(),
}));

const base: api.ScreeningCommunicationOut = {
  communication_id: "comm-1",
  investigation_id: "inv-1",
  status: "pending_approval",
  delivery_state: "awaiting_approval",
  candidate_name: "Asha Testcase",
  recipient_email: "asha.testcase@example.com",
  role_title: "Backend Engineer",
  question_id: "q-1",
  question: "Which production services were you personally accountable for?",
  requirement_name: "Production ownership",
  reason: "Ownership is not established by the resume.",
  error_detail: null,
  approved_by_user_id: null,
  approved_at: null,
  approved_recipient_email: null,
  declined_by_user_id: null,
  declined_at: null,
  sent_at: null,
};

describe("ScreeningApprovalPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows exactly what will be sent before approval", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([base]);
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    // Candidate and role are already on the page around the panel.
    expect(await screen.findByText("asha.testcase@example.com")).toBeInTheDocument();
    expect(screen.getByText(base.question!)).toBeInTheDocument();
    expect(screen.getByText("Production ownership")).toBeInTheDocument();
    expect(screen.getByText(base.reason!)).toBeInTheDocument();
    expect(screen.getByText(/Nothing has been sent/)).toBeInTheDocument();
  });

  it("B13: shows the email itself, and says the question is on the page it links to", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([
      { ...base, email_subject: "A question about Backend Engineer", email_body: "Hi Asha, open [their private link]" }]);
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    expect(await screen.findByText("A question about Backend Engineer")).toBeInTheDocument();
    expect(screen.getByText(/open \[their private link\]/)).toBeInTheDocument();
    expect(screen.getByText("Question on the page the link opens")).toBeInTheDocument();
  });

  it("shows the email as it will look until it is sent, header and footer included", async () => {
    const html = "<html><head></head><body>Northwind Talent, Hi Asha, Powered by Recruiter AI</body></html>";
    const item = { ...base, email_subject: "A few questions", email_body: "Hi Asha", email_html: html };
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([item]);
    const { unmount } = render(<ScreeningApprovalPanel applicationId="app-1" />);
    expect((await screen.findByTitle("The email they'll get")).getAttribute("srcdoc")).toContain("Powered by Recruiter AI");
    unmount();
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([{ ...item, delivery_state: "sent" }]);
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    expect(await screen.findByText("A few questions")).toBeInTheDocument();
    expect(screen.queryByTitle("The email they'll get")).toBeNull();
  });

  it("approves the exact recipient and question that were shown", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([base]);
    vi.mocked(api.approveScreeningCommunication).mockResolvedValue({
      communication_id: "comm-1",
      status: "approved",
      queued: true,
      message: "Approved and queued for sending.",
    });
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    // The assistant's line, led by its glyph.
    expect((await screen.findByText(/^I drafted one question that checks “Production ownership”\./)).parentElement!.querySelector(".assistant-glyph")).not.toBeNull();
    expect((screen.getByText(/^I drafted one question that checks “Production ownership”\./)).parentElement).toHaveClass("assistant-line");
    fireEvent.click(screen.getByRole("button", { name: "Approve and send to asha.testcase@example.com" }));
    await waitFor(() =>
      expect(api.approveScreeningCommunication).toHaveBeenCalledWith("app-1", "comm-1", {
        recipient_email: "asha.testcase@example.com",
        question_id: "q-1",
      }),
    );
  });

  it("declines without sending", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([base]);
    vi.mocked(api.declineScreeningCommunication).mockResolvedValue({
      communication_id: "comm-1",
      status: "declined",
      queued: null,
      message: "Declined.",
    });
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Don't send" }));
    await waitFor(() => expect(api.declineScreeningCommunication).toHaveBeenCalledWith("app-1", "comm-1"));
    expect(api.approveScreeningCommunication).not.toHaveBeenCalled();
  });

  it("a question that was not sent says so in words that can't be read as the candidate declining", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([{ ...base, status: "declined", delivery_state: "declined" }]);
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    expect(await screen.findByText("Not used. This question was never sent.")).toBeInTheDocument();
    expect(screen.queryByText(/Declined/)).toBeNull();
  });

  it("offers retry for an approved email that was not sent", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([
      { ...base, status: "approved", delivery_state: "approved_not_sent" },
    ]);
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    expect(await screen.findByText(/Approved, not sent yet/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry sending" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Approve and send/ })).not.toBeInTheDocument();
  });

  it("says a bounced question never arrived, offers no resend, and opens the email editor", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([
      { ...base, status: "failed", delivery_state: "bounced", error_detail: "Bounced: the address doesn't accept mail." },
    ]);
    const opened = vi.fn();
    window.addEventListener("recruiter-ai:edit-candidate-email", opened);
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    expect(await screen.findByText("Bounced. It never reached them.")).toBeInTheDocument();
    expect(screen.getByText(/It bounced: the address doesn't accept mail\. Check their email address/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry sending" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Change their email" }));
    window.removeEventListener("recruiter-ai:edit-candidate-email", opened);
    expect(opened).toHaveBeenCalledTimes(1);
  });

  it("reloads when the panel says these emails changed elsewhere", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([{ ...base }]);
    const { rerender } = render(<ScreeningApprovalPanel applicationId="app-1" refreshKey={0} />);
    await waitFor(() => expect(api.listScreeningCommunications).toHaveBeenCalledTimes(1));
    rerender(<ScreeningApprovalPanel applicationId="app-1" refreshKey={1} />);
    await waitFor(() => expect(api.listScreeningCommunications).toHaveBeenCalledTimes(2));
  });

  it("asks the recruiter to resolve an unconfirmed delivery and offers no resend", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([
      { ...base, status: "sending", delivery_state: "unconfirmed" },
    ]);
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    expect(await screen.findByText(/Delivery unconfirmed/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry sending" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "It was not delivered" }));
    await waitFor(() =>
      expect(api.confirmScreeningDelivery).toHaveBeenCalledWith("app-1", "comm-1", "not_sent"),
    );
  });

  it("offers no actions once sent or declined", async () => {
    vi.mocked(api.listScreeningCommunications).mockResolvedValue([
      { ...base, communication_id: "a", status: "sent", delivery_state: "sent" },
      { ...base, communication_id: "b", status: "declined", delivery_state: "declined" },
    ]);
    render(<ScreeningApprovalPanel applicationId="app-1" />);
    expect(await screen.findByText("Sent to the candidate.")).toBeInTheDocument();
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("shows a queued email without a retry button and refreshes until it changes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.mocked(api.listScreeningCommunications)
        .mockResolvedValueOnce([{ ...base, status: "approved", delivery_state: "queued" }])
        .mockResolvedValue([{ ...base, status: "sent", delivery_state: "sent" }]);
      render(<ScreeningApprovalPanel applicationId="app-1" />);
      expect(await screen.findByText("Approved and queued for sending.")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Retry sending" })).not.toBeInTheDocument();
      await vi.advanceTimersByTimeAsync(SCREENING_REFRESH_MS + 10);
      expect(await screen.findByText("Sent to the candidate.")).toBeInTheDocument();
      expect(api.listScreeningCommunications).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });
});

