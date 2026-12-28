import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { BulkDecide } from "./bulk-decide";
import * as api from "@/lib/api";

vi.mock("@/lib/api", async (o) => ({
  ...(await o<typeof import("@/lib/api")>()), decideSeveral: vi.fn(), draftRejections: vi.fn(), approveMessages: vi.fn(),
}));

const people = [{ id: "a", name: "Asha" }, { id: "b", name: "Ben" }, { id: "c", name: "Chitra" }];
const show = (onDone = vi.fn()) => {
  render(<BulkDecide hiringGoalId="g" people={people} onDone={onDone} />);
  return onDone;
};

describe("deciding several people at once", () => {
  beforeEach(() => vi.clearAllMocks());

  it("makes Shortlist the only primary; Put on hold and Not progressing stay one press", () => {
    show();
    expect(screen.getByRole("button", { name: "Shortlist" })).toHaveAttribute("data-emphasis", "primary");
    expect(screen.getByRole("button", { name: "Put on hold" })).toHaveAttribute("data-emphasis", "secondary");
    expect(screen.getByRole("button", { name: "Not progressing" })).toHaveAttribute("data-emphasis", "secondary");
    expect(document.querySelectorAll('[data-emphasis="primary"]')).toHaveLength(1);
  });

  it("asks for one reason and names everyone before anything is saved", async () => {
    vi.mocked(api.decideSeveral).mockResolvedValue({ decided: people.map((p) => ({ application_id: p.id, candidate_name: p.name, decision_id: "d" })), skipped: [] });
    const onDone = show();
    fireEvent.click(screen.getByRole("button", { name: "Shortlist" }));
    expect(screen.getByText(/Asha, Ben and Chitra/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Shortlist 3 people" })).toBeDisabled();
    expect(api.decideSeveral).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByLabelText(/Reason/)).toHaveFocus());
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "Strong on payments" } });
    fireEvent.click(screen.getByRole("button", { name: "Shortlist 3 people" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(api.decideSeveral).toHaveBeenCalledWith("g", { application_ids: ["a", "b", "c"], action: "advance", reason: "Strong on payments" });
  });

  it("says who was left out and why", async () => {
    vi.mocked(api.decideSeveral).mockResolvedValue({
      decided: [{ application_id: "a", candidate_name: "Asha", decision_id: "d" }],
      skipped: [{ application_id: "b", candidate_name: "Ben", reason: "They haven't applied yet." }] });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Put on hold" }));
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "Waiting on budget" } });
    fireEvent.click(screen.getByRole("button", { name: /Put 3 people on hold/ }));
    expect(await screen.findByText(/Ben: They haven't applied yet/)).toBeInTheDocument();
  });

  it("with drafting left off, says nothing was sent and still offers to draft the emails", async () => {
    vi.mocked(api.decideSeveral).mockResolvedValue({ decided: people.slice(0, 2).map((p) => ({ application_id: p.id, candidate_name: p.name, decision_id: "d" })), skipped: [] });
    vi.mocked(api.draftRejections).mockResolvedValue({ drafts: [], skipped: [] });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Not progressing" }));
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "No backend work" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Draft their emails to review" }));
    expect(screen.getByText("Nobody is emailed. You can undo it for anyone on their page.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Mark 3 people not progressing/ }));
    expect(await screen.findByText(/They haven't been told/)).toBeInTheDocument();
    expect(api.draftRejections).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /Draft 2 emails/ }));
    await waitFor(() => expect(api.draftRejections).toHaveBeenCalledWith("g", ["a", "b"]));
  });

  it("marks and drafts in one press, and nothing is sent until the named button", async () => {
    vi.mocked(api.decideSeveral).mockResolvedValue({ decided: people.slice(0, 2).map((p) => ({ application_id: p.id, candidate_name: p.name, decision_id: "d" })), skipped: [] });
    vi.mocked(api.draftRejections).mockResolvedValue({ drafts: [], skipped: [] });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Not progressing" }));
    expect(screen.getByRole("checkbox", { name: "Draft their emails to review" })).toBeChecked();
    expect(screen.getByText(/Nobody is emailed until you approve the drafts/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "No backend work" } });
    fireEvent.click(screen.getByRole("button", { name: /Mark 3 people not progressing/ }));
    await waitFor(() => expect(api.draftRejections).toHaveBeenCalledWith("g", ["a", "b"]));
    expect(api.approveMessages).not.toHaveBeenCalled();
  });

  it("a shortlist drafts no emails", async () => {
    vi.mocked(api.decideSeveral).mockResolvedValue({ decided: [{ application_id: "a", candidate_name: "Asha", decision_id: "d" }], skipped: [] });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Shortlist" }));
    expect(screen.queryByRole("checkbox", { name: "Draft their emails to review" })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "Strong" } });
    fireEvent.click(screen.getByRole("button", { name: "Shortlist 3 people" }));
    expect(await screen.findByText(/shortlisted/)).toBeInTheDocument();
    expect(api.draftRejections).not.toHaveBeenCalled();
  });

  it("shows every drafted email with its recipient and sends them only on the named button", async () => {
    vi.mocked(api.decideSeveral).mockResolvedValue({ decided: people.slice(0, 2).map((p) => ({ application_id: p.id, candidate_name: p.name, decision_id: "d" })), skipped: [] });
    const draft = (id: string, name: string) => ({ id, candidate_name: name, recipient_email: `${name.toLowerCase()}@example.com`, subject: "Your application", body: `Dear ${name}, thank you.`, fixed_block: "", content_hash: `h-${id}`, can_approve: true } as unknown as api.CandidateMessageOut);
    vi.mocked(api.draftRejections).mockResolvedValue({ drafts: [draft("m1", "Asha"), draft("m2", "Ben")], skipped: [] });
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 2, queued: 2, batch_id: "b", messages: [] });
    const changed = vi.fn();
    window.addEventListener("recruiter-ai:messages-changed", changed);
    show();
    fireEvent.click(screen.getByRole("button", { name: "Not progressing" }));
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "No backend work" } });
    fireEvent.click(screen.getByRole("button", { name: /Mark 3 people not progressing/ }));
    const list = await screen.findByRole("region", { name: "Approve these emails" });
    expect(list).toHaveTextContent("asha@example.com");
    expect(list).toHaveTextContent("ben@example.com");
    expect(list).toHaveTextContent("Dear Ben, thank you.");
    expect(api.approveMessages).not.toHaveBeenCalled();
    expect(changed).toHaveBeenCalledTimes(1); // the "Not progressing" panel reloads
    fireEvent.click(screen.getByRole("button", { name: "Send these 2 emails" }));
    await waitFor(() => expect(api.approveMessages).toHaveBeenCalledWith([
      { message_id: "m1", recipient_email: "asha@example.com", content_hash: "h-m1" },
      { message_id: "m2", recipient_email: "ben@example.com", content_hash: "h-m2" },
    ]));
    expect(await screen.findByText(/Approved 2. Sending now/)).toBeInTheDocument();
    window.removeEventListener("recruiter-ai:messages-changed", changed);
  });

  it("names the one recipient when there is a single email, and Not yet sends nothing", async () => {
    vi.mocked(api.decideSeveral).mockResolvedValue({ decided: [{ application_id: "a", candidate_name: "Asha", decision_id: "d" }], skipped: [] });
    vi.mocked(api.draftRejections).mockResolvedValue({ drafts: [{ id: "m1", candidate_name: "Asha", recipient_email: "asha@example.com", subject: "s", body: "b", fixed_block: "", content_hash: "h", can_approve: true } as unknown as api.CandidateMessageOut], skipped: [] });
    show();
    fireEvent.click(screen.getByRole("button", { name: "Not progressing" }));
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "No backend work" } });
    fireEvent.click(screen.getByRole("button", { name: /Mark 3 people not progressing/ }));
    expect(await screen.findByRole("button", { name: "Send to asha@example.com" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Not yet" }));
    expect(api.approveMessages).not.toHaveBeenCalled();
  });

  it("35: finishing a decision clears who was ticked; cancelling keeps them", async () => {
    vi.mocked(api.decideSeveral).mockResolvedValue({ decided: people.map((p) => ({ application_id: p.id, candidate_name: p.name, decision_id: "d" })), skipped: [] });
    const onFinished = vi.fn();
    render(<BulkDecide hiringGoalId="g" people={people} onDone={vi.fn()} onFinished={onFinished} />);
    fireEvent.click(screen.getByRole("button", { name: "Put on hold" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onFinished).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Put on hold" }));
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "Waiting on budget" } });
    fireEvent.click(screen.getByRole("button", { name: /Put 3 people on hold/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Done" }));
    expect(onFinished).toHaveBeenCalledTimes(1);
  });
});
