/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { CandidateActionBar } from "./candidate-action-bar";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({
  listDecisions: vi.fn(),
  recordDecision: vi.fn(),
  undoDecision: vi.fn(),
  previewMessage: vi.fn(),
  draftRejectionWith: vi.fn(),
  draftMessage: vi.fn(),
  approveMessages: vi.fn(),
}));

const decided = (action: api.RecruiterAction): api.DecisionOut => ({
  id: "d1", by: "recruiter", by_user_id: "u1", action, decision_type: "x", lane: "3", reason: "r",
  created_at: "2026-12-12T00:00:00Z", is_current: true, undoable: true, is_undo_restore: false,
});
const preview: api.MessagePreview = {
  kind: "rejection", subject: "Your application", body: "Hi Asha,\n\nWe have decided not to move forward.",
  recipient_email: "asha@example.com", reply_to: "rina@example.com",
};

function renderBar(nextKind: string | null = null, over: { roleClosed?: boolean } = {}) {
  const props = { applicationId: "a1", candidateName: "Asha Rao", onChanged: vi.fn(), onScheduleInterview: vi.fn(), onWriteEmail: vi.fn(), onReview: vi.fn(), nextKind, ...over };
  render(<CandidateActionBar {...props} />);
  return props;
}

describe("CandidateActionBar", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listDecisions).mockResolvedValue([]);
  });

  it("has one primary button, the positive next step; Not progressing is secondary but still one press and N", async () => {
    renderBar();
    const no = await screen.findByRole("button", { name: /Not progressing/ });
    const yes = screen.getByRole("button", { name: /Shortlist/ });
    const region = screen.getByRole("region", { name: "Decide on this candidate" });
    expect(region.querySelectorAll('[data-emphasis="primary"]')).toHaveLength(1);
    expect(yes).toHaveAttribute("data-emphasis", "primary");
    expect(no).toHaveAttribute("data-emphasis", "secondary");
    expect(no).toHaveAttribute("aria-keyshortcuts", "N");
    // Drawn as an outline, not a filled ink button.
    expect(no).toHaveClass("btn-secondary");
    expect(no).not.toHaveClass("btn-primary");
    expect(yes).toHaveClass("btn-primary");
    fireEvent.click(no);
    expect(await screen.findByRole("dialog", { name: "Not progressing Asha" })).toBeInTheDocument();
  });

  it("N opens a reason step; a reason is required; then offers the email without sending it", async () => {
    vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("reject"), notice: null });
    vi.mocked(api.previewMessage).mockResolvedValue(preview);
    renderBar();
    await screen.findByRole("button", { name: /Not progressing/ });
    fireEvent.keyDown(window, { key: "n" });
    const dialog = await screen.findByRole("dialog", { name: "Not progressing Asha" });
    fireEvent.click(screen.getByRole("button", { name: /Confirm/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("short reason");
    expect(api.recordDecision).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText(/Why\?/), { target: { value: "Needs more Go" } });
    fireEvent.keyDown(dialog, { key: "Enter", ctrlKey: true });
    await waitFor(() => expect(api.recordDecision).toHaveBeenCalledWith("a1", { action: "reject", reason: "Needs more Go", missed: [] }));
    const reply = await screen.findByRole("dialog", { name: "Also tell Asha?" });
    expect(reply).toHaveTextContent("asha@example.com");
    expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toContain("not to move forward");

    fireEvent.click(screen.getByRole("button", { name: "Don't send" }));
    expect(api.approveMessages).not.toHaveBeenCalled();
    expect(api.draftRejectionWith).not.toHaveBeenCalled();
  });

  it("undoing the decision takes back the offer to tell them", async () => {
    vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("reject"), notice: null });
    vi.mocked(api.previewMessage).mockResolvedValue(preview);
    vi.mocked(api.undoDecision).mockResolvedValue({ message: "Decision undone." } as Awaited<ReturnType<typeof api.undoDecision>>);
    renderBar();
    fireEvent.click(await screen.findByRole("button", { name: /Not progressing/ }));
    fireEvent.change(screen.getByLabelText(/Why\?/), { target: { value: "Wrong button" } });
    vi.mocked(api.listDecisions).mockResolvedValue([decided("reject")]);
    fireEvent.click(screen.getByRole("button", { name: /Confirm/ }));
    await screen.findByRole("dialog", { name: "Also tell Asha?" });
    vi.mocked(api.listDecisions).mockResolvedValue([]);
    const undo = await screen.findByRole("button", { name: "Undo" });
    await waitFor(() => expect(undo).toBeEnabled(), { timeout: 2000 }); // held for a moment against a double-click
    fireEvent.click(undo);
    expect(await screen.findByRole("status")).toHaveTextContent("Decision undone.");
    expect(screen.queryByRole("button", { name: /^Send to Asha/ })).not.toBeInTheDocument();
  });

  it("Send drafts the exact text shown and approves that content for that recipient", async () => {
    vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("reject"), notice: null });
    vi.mocked(api.previewMessage).mockResolvedValue(preview);
    vi.mocked(api.draftRejectionWith).mockResolvedValue({ id: "m1", content_hash: "h".repeat(64) } as api.CandidateMessageOut);
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 1, queued: 1, batch_id: null, messages: [] });
    renderBar();
    fireEvent.click(await screen.findByRole("button", { name: /Not progressing/ }));
    fireEvent.change(screen.getByLabelText(/Why\?/), { target: { value: "Needs more Go" } });
    fireEvent.click(screen.getByRole("button", { name: /Confirm/ }));
    await screen.findByRole("dialog", { name: "Also tell Asha?" });
    // The assistant's line, led by its glyph.
    expect((screen.getByText(/^I drafted a kind note for Asha\./)).parentElement!.querySelector(".assistant-glyph")).not.toBeNull();
    expect((screen.getByText(/^I drafted a kind note for Asha\./)).parentElement).toHaveClass("assistant-line");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hi Asha, thank you." } });
    fireEvent.click(screen.getByRole("button", { name: /^Send to Asha/ }));
    await waitFor(() =>
      expect(api.approveMessages).toHaveBeenCalledWith([{ message_id: "m1", recipient_email: "asha@example.com", content_hash: "h".repeat(64) }]),
    );
    expect(api.draftRejectionWith).toHaveBeenCalledWith("a1", { subject: "Your application", body: "Hi Asha, thank you." });
  });

  it("a shortlisting asks for the reason only, contacts nobody and offers the next step", async () => {
    vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("advance"), notice: null });
    const props = renderBar("decide");
    fireEvent.click(await screen.findByRole("button", { name: /^Shortlist/ }));
    fireEvent.change(screen.getByLabelText(/Why\?/), { target: { value: "Strong Python" } });
    vi.mocked(api.listDecisions).mockResolvedValue([decided("advance")]);
    fireEvent.click(screen.getByRole("button", { name: /Confirm/ }));
    await waitFor(() => expect(api.recordDecision).toHaveBeenCalledWith("a1", { action: "advance", reason: "Strong Python", missed: [] }));
    expect(await screen.findByRole("status")).toHaveTextContent("Shortlisted. Nothing was sent to Asha.");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(api.previewMessage).not.toHaveBeenCalled();
    expect(props.onWriteEmail).not.toHaveBeenCalled();
  });

  it("offers Schedule interview first to a shortlisted person with none arranged, and the offer stays one press", async () => {
    vi.mocked(api.listDecisions).mockResolvedValue([decided("advance")]);
    const props = renderBar("schedule");
    const schedule = await screen.findByRole("button", { name: "Schedule interview" });
    const offer = screen.getByRole("button", { name: "Offer made" });
    expect(schedule.compareDocumentPosition(offer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(schedule);
    expect(props.onScheduleInterview).toHaveBeenCalled();
    // The decision reads as a state; the one filled button is the next step.
    const region = screen.getByRole("region", { name: "Decide on this candidate" });
    expect(region.querySelectorAll('[data-emphasis="primary"]')).toHaveLength(1);
    expect(schedule).toHaveAttribute("data-emphasis", "primary");
    expect(offer).toHaveAttribute("data-emphasis", "secondary");
    expect(screen.queryByRole("button", { name: /Shortlisted/ })).not.toBeInTheDocument();
    expect(region).toHaveTextContent("Decided: Shortlisted");
  });

  it("once an interview is arranged, the offer is the one primary step", async () => {
    vi.mocked(api.listDecisions).mockResolvedValue([decided("advance")]);
    renderBar("feedback");
    const offer = await screen.findByRole("button", { name: "Offer made" });
    expect(offer).toHaveAttribute("data-emphasis", "primary");
    expect(screen.queryByRole("button", { name: "Schedule interview" })).not.toBeInTheDocument();
  });

  it("shortcuts are ignored while typing, and a decided candidate shows the state with undo", async () => {
    vi.mocked(api.listDecisions).mockResolvedValue([decided("advance")]);
    renderBar();
    expect(await screen.findByText("Shortlisted")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
    const input = document.createElement("input");
    document.body.appendChild(input);
    fireEvent.keyDown(input, { key: "n" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  describe("recruiter run, December 2026", () => {
    const primary = () => screen.getByRole("region", { name: "Decide on this candidate" }).querySelectorAll('[data-emphasis="primary"]');

    it("14: Escape closes the small menu and nothing behind it", async () => {
      const behind = vi.fn();
      document.addEventListener("keydown", behind);
      renderBar();
      await screen.findByRole("button", { name: /Shortlist/ });
      fireEvent.click(screen.getByRole("button", { name: "More actions" }));
      fireEvent.keyDown(document.body, { key: "Escape" });
      expect(screen.queryByRole("menu")).toBeNull();
      expect(behind).not.toHaveBeenCalled();
      document.removeEventListener("keydown", behind);
    });

    it("30: the keys that confirm a decision never send the rejection that opens next", async () => {
      vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("reject"), notice: null });
      vi.mocked(api.previewMessage).mockResolvedValue(preview);
      renderBar();
      fireEvent.click(await screen.findByRole("button", { name: /Not progressing/ }));
      fireEvent.change(screen.getByLabelText(/Why\?/), { target: { value: "Needs more Go" } });
      fireEvent.keyDown(screen.getByRole("dialog"), { key: "Enter", ctrlKey: true });
      const reply = await screen.findByRole("dialog", { name: "Also tell Asha?" });
      fireEvent.keyDown(reply, { key: "Enter", ctrlKey: true });
      fireEvent.keyDown(reply, { key: "Enter", metaKey: true });
      expect(api.draftRejectionWith).not.toHaveBeenCalled();
      expect(api.approveMessages).not.toHaveBeenCalled();
    });

    it("28 and 108: the reason box says it is needed and fits any role", async () => {
      renderBar();
      fireEvent.click(await screen.findByRole("button", { name: /Not progressing/ }));
      const box = screen.getByLabelText(/Why\? Needed, internal only/);
      expect(box.getAttribute("placeholder")).toBe("What was missing?");
    });

    it("61 and 110: when an invitation or a question waits for approval, that is the main button", async () => {
      vi.mocked(api.listDecisions).mockResolvedValue([decided("advance")]);
      const props = renderBar("send_invitation");
      await screen.findByText("Shortlisted");
      fireEvent.click(await screen.findByRole("button", { name: "Review invitation" }));
      expect(props.onReview).toHaveBeenCalled();
      expect(primary()).toHaveLength(1);
      expect(screen.getByRole("button", { name: "Offer made" })).toHaveAttribute("data-emphasis", "secondary");
    });

    it("167: someone already told is not offered the same email again", async () => {
      vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("reject"), notice: null });
      vi.mocked(api.previewMessage).mockResolvedValue({ ...preview, already_told_at: "2026-12-24T05:00:00Z" });
      renderBar();
      await screen.findByRole("button", { name: /Not progressing/ });
      fireEvent.keyDown(window, { key: "n" });
      fireEvent.change(await screen.findByLabelText(/Why\?/), { target: { value: "Remote only" } });
      fireEvent.click(screen.getByRole("button", { name: /Confirm/ }));
      expect(await screen.findByRole("status")).toHaveTextContent(/Not progressing\. Asha was already told .*, so nothing more was sent\./);
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it.each([
      ["reviewer_question", "Reply to client"], ["interview_times", "Offer other times"], ["new_times", "Offer other times"],
    ])("165: when someone is waiting for an answer (%s), answering is the main button and not the offer", async (kind, label) => {
      vi.mocked(api.listDecisions).mockResolvedValue([decided("advance")]);
      const props = renderBar(kind);
      await screen.findByText("Shortlisted");
      fireEvent.click(await screen.findByRole("button", { name: label }));
      expect(props.onReview).toHaveBeenCalled();
      expect(primary()).toHaveLength(1);
      expect(screen.getByRole("button", { name: "Offer made" })).toHaveAttribute("data-emphasis", "secondary");
    });

    it("110: with a drafted question and no decision yet, the question leads; deciding stays one press", async () => {
      const props = renderBar("screening_approval");
      fireEvent.click(await screen.findByRole("button", { name: "Review question" }));
      expect(props.onReview).toHaveBeenCalled();
      expect(primary()).toHaveLength(1);
      expect(screen.getByRole("button", { name: /^Shortlist/ })).toHaveAttribute("data-emphasis", "secondary");
    });

    it("87: after a client's no, Not progressing is on the bar and an offer isn't", async () => {
      vi.mocked(api.listDecisions).mockResolvedValue([decided("advance")]);
      renderBar("client_no");
      await screen.findByText("Shortlisted");
      expect(await screen.findByRole("button", { name: /Not progressing/ })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Offer made" })).toBeNull();
    });

    it("99: on a closed role nothing is pushed as the next step", async () => {
      vi.mocked(api.listDecisions).mockResolvedValue([decided("advance")]);
      renderBar("role_closed", { roleClosed: true });
      await screen.findByText("Shortlisted");
      expect(primary()).toHaveLength(0);
      expect(screen.queryByRole("button", { name: "Offer made" })).toBeNull();
    });

    it("132: a second click can't land on the button that takes the first one's place", async () => {
      vi.mocked(api.listDecisions).mockResolvedValue([decided("advance")]);
      vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("offer_made"), notice: null });
      renderBar("decide_after_interviews");
      const offer = await screen.findByRole("button", { name: "Offer made" });
      vi.mocked(api.listDecisions).mockResolvedValue([decided("offer_made")]);
      fireEvent.click(offer);
      const declined = await screen.findByRole("button", { name: "Offer declined" });
      expect(declined).toBeDisabled();
      await waitFor(() => expect(screen.getByRole("button", { name: "Offer declined" })).toBeEnabled(), { timeout: 2500 });
    });
  });

  describe("B-02: what happened after the interviews", () => {
    const standing = (a: api.RecruiterAction) => vi.mocked(api.listDecisions).mockResolvedValue([decided(a)]);

    it("an offer from the bar is one press: no reason, nobody contacted, and Undo", async () => {
      standing("advance");
      vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("offer_made"), notice: null });
      renderBar("decide_after_interviews");
      fireEvent.click(await screen.findByRole("button", { name: "Offer made" }));
      await waitFor(() => expect(api.recordDecision).toHaveBeenCalledWith("a1", { action: "offer_made", reason: "", missed: [] }));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(await screen.findByRole("status")).toHaveTextContent("Offer made. Nothing was sent to Asha.");
      expect(api.previewMessage).not.toHaveBeenCalled();
    });

    it("Offer accepted and Hired are one press each from the bar", async () => {
      standing("offer_made");
      vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("offer_accepted"), notice: null });
      renderBar();
      fireEvent.click(await screen.findByRole("button", { name: "Offer accepted" }));
      await waitFor(() => expect(api.recordDecision).toHaveBeenCalledWith("a1", { action: "offer_accepted", reason: "", missed: [] }));
    });

    it("from the menu, an offer can carry a note: it needs no reason, contacts nobody and is recorded once confirmed", async () => {
      standing("advance");
      vi.mocked(api.recordDecision).mockResolvedValue({ ...decided("offer_made"), notice: null });
      renderBar();
      await screen.findByText("Shortlisted");
      fireEvent.click(screen.getByRole("button", { name: "More actions" }));
      fireEvent.click(screen.getByRole("menuitem", { name: "Offer made" }));
      fireEvent.click(await screen.findByRole("button", { name: /Confirm/ }));
      await waitFor(() => expect(api.recordDecision).toHaveBeenCalledWith("a1", { action: "offer_made", reason: "", missed: [] }));
      expect(await screen.findByRole("status")).toHaveTextContent("Nothing was sent to Asha");
      expect(api.previewMessage).not.toHaveBeenCalled();
    });

    it("asks for the answer to an offer, and for why it was declined", async () => {
      standing("offer_made");
      renderBar();
      expect(await screen.findByRole("button", { name: "Offer accepted" })).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Offer declined" }));
      fireEvent.click(await screen.findByRole("button", { name: /Confirm/ }));
      expect(await screen.findByRole("alert")).toHaveTextContent("short reason");
      expect(api.recordDecision).not.toHaveBeenCalled();
    });

    it("offers Hired once the offer is accepted, and never before an offer", async () => {
      standing("offer_accepted");
      renderBar();
      expect(await screen.findByRole("button", { name: "Hired" })).toBeInTheDocument();
    });

    it("does not offer an offer, or a hire, to someone not yet shortlisted", async () => {
      renderBar();
      await screen.findByRole("button", { name: /Shortlist/ });
      fireEvent.click(screen.getByRole("button", { name: "More actions" }));
      expect(screen.queryByRole("menuitem", { name: "Offer made" })).not.toBeInTheDocument();
      expect(screen.queryByRole("menuitem", { name: "Hired" })).not.toBeInTheDocument();
      expect(screen.getByRole("menuitem", { name: "Withdrew" })).toBeInTheDocument();
    });

    it("a hired person can only be undone or have withdrawn", async () => {
      standing("hired");
      renderBar();
      await screen.findByText("Hired");
      fireEvent.keyDown(window, { key: "n" });
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "More actions" }));
      expect(screen.queryByRole("menuitem", { name: /Not progressing/ })).not.toBeInTheDocument();
      expect(screen.getByRole("menuitem", { name: "Withdrew" })).toBeInTheDocument();
    });
  });
});
