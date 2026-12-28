import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { RejectionsPanel } from "./rejections-panel";
import { announceMessagesChanged } from "@/lib/messages-events";

const who = (name: string, over: Partial<api.RejectionPerson> = {}): api.RejectionPerson => ({
  application_id: name, candidate_name: name, email: `${name}@example.com`, decided_at: null, reason: "", message: null, ...over,
});

const show = (people: api.RejectionPerson[]) => {
  vi.spyOn(api, "rejectionOverview").mockResolvedValue({ hiring_goal_id: "g1", people });
  render(<RejectionsPanel hiringGoalId="g1" />);
};

describe("RejectionsPanel after a role closes (problem 9)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("counts and lists the people nobody decided on, and doesn't call them rejected", async () => {
    const draft = vi.spyOn(api, "draftRejections").mockResolvedValue({} as never);
    show([who("Bala", { role_closed: true }), who("Chitra", { role_closed: true })]);
    const head = await screen.findByRole("button", { name: /Open when the role closed\s*2 · 2 not told yet/ });
    expect(screen.queryByText("Not progressing")).not.toBeInTheDocument();
    fireEvent.click(head);
    expect(screen.getAllByText(/No decision was made before the role closed/)).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /Select all/ }));
    fireEvent.click(screen.getByRole("button", { name: "Draft 2 emails" }));
    await waitFor(() => expect(draft).toHaveBeenCalledWith("g1", ["Bala", "Chitra"]));
  });

  it("reads as before while nobody was left open", async () => {
    show([who("Esha", { reason: "Needs more Go." })]);
    fireEvent.click(await screen.findByRole("button", { name: /^Not progressing\s*1 · 1 not told yet/ }));
    expect(screen.getByText(/Your reason \(internal\): Needs more Go\./)).toBeInTheDocument();
  });

  it("shows emails drafted elsewhere on the page without a reload", async () => {
    const overview = vi.spyOn(api, "rejectionOverview").mockResolvedValueOnce({ hiring_goal_id: "g1", people: [] });
    render(<RejectionsPanel hiringGoalId="g1" />);
    await waitFor(() => expect(overview).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("button", { name: /Not progressing/ })).not.toBeInTheDocument();
    overview.mockResolvedValueOnce({ hiring_goal_id: "g1", people: [who("Dev", { reason: "QA background" })] });
    announceMessagesChanged();
    expect(await screen.findByRole("button", { name: /^Not progressing\s*1 · 1 not told yet/ })).toBeInTheDocument();
  });

  const mail = (id: string, state: api.MessageDeliveryState, over: Partial<api.CandidateMessageOut> = {}) => ({
    id, application_id: id, hiring_goal_id: "g1", interview_id: null, kind: "rejection", status: state, delivery_state: state,
    candidate_name: id, recipient_email: `${id}@example.com`, reply_to: null, subject: "Your application", body: "Hi", fixed_block: "",
    content_hash: "h", approved_by: null, approved_at: null, sent_at: null, error_detail: null, created_at: null,
    can_edit: state === "draft", can_approve: state === "draft", can_cancel: false, can_retry: state === "not_sent", can_confirm_delivery: false, ...over,
  }) as api.CandidateMessageOut;

  it("107: someone whose email is only drafted has not been told", async () => {
    show([who("Asha", { message: mail("Asha", "draft") }), who("Ben", { message: mail("Ben", "not_sent") }), who("Chitra", { message: mail("Chitra", "sent") })]);
    expect(await screen.findByRole("button", { name: /^Not progressing\s*3 · 2 not told yet · 1 draft to review/ })).toBeInTheDocument();
  });

  it("100: someone without a name is shown by their address, sent or not", async () => {
    show([who("scan", { candidate_name: null, message: mail("scan", "sent") }), who("other", { candidate_name: null })]);
    fireEvent.click(await screen.findByRole("button", { name: /^Not progressing/ }));
    expect(screen.getByText("scan@example.com")).toBeInTheDocument();
    expect(screen.getAllByText("other@example.com").length).toBeGreaterThan(0);
  });

  it("226: an edit nobody saved holds back the whole batch, by name", async () => {
    const people = [who("Asha", { message: mail("Asha", "draft") }), who("Ben", { message: mail("Ben", "draft") })];
    vi.spyOn(api, "rejectionOverview").mockResolvedValue({ hiring_goal_id: "g1", people });
    const send = vi.spyOn(api, "approveMessages").mockResolvedValue({ approved: 2, queued: 2, batch_id: null, messages: [] });
    render(<RejectionsPanel hiringGoalId="g1" />);
    fireEvent.click(await screen.findByRole("button", { name: /^Not progressing/ }));
    fireEvent.click(screen.getByRole("button", { name: "Review and approve all 2" }));
    fireEvent.change(screen.getAllByLabelText("Message")[1], { target: { value: "Hello Ben" } });
    expect(screen.getByText("Save your changes to Ben's email first.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send these 2 emails" }));
    expect(send).not.toHaveBeenCalled();
    fireEvent.change(screen.getAllByLabelText("Message")[1], { target: { value: "Hi" } });
    expect(screen.queryByText(/Save your changes/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Send these 2 emails" }));
    await waitFor(() => expect(send).toHaveBeenCalled());
  });

  it("142: the sending line gives way to what happened once every email has settled", async () => {
    const people = (state: api.MessageDeliveryState, last = state) => [
      who("Asha", { message: mail("Asha", state) }), who("Ben", { message: mail("Ben", last) })];
    const overview = vi.spyOn(api, "rejectionOverview").mockResolvedValue({ hiring_goal_id: "g1", people: people("draft") });
    vi.spyOn(api, "approveMessages").mockResolvedValue({ approved: 2, queued: 2, batch_id: null, messages: [] });
    render(<RejectionsPanel hiringGoalId="g1" />);
    fireEvent.click(await screen.findByRole("button", { name: /^Not progressing/ }));
    fireEvent.click(screen.getByRole("button", { name: "Review and approve all 2" }));
    overview.mockResolvedValue({ hiring_goal_id: "g1", people: people("queued") });
    fireEvent.click(screen.getByRole("button", { name: "Send these 2 emails" }));
    expect(await screen.findByText("Approved 2. Sending now.")).toBeInTheDocument();
    overview.mockResolvedValue({ hiring_goal_id: "g1", people: people("sent", "not_sent") });
    announceMessagesChanged();
    expect(await screen.findByText("1 sent. 1 didn't go out; try again below.")).toBeInTheDocument();
    expect(screen.queryByText("Approved 2. Sending now.")).toBeNull();
  });
});
