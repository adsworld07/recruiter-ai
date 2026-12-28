import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { ClientReplies } from "./client-replies";

const said = (over: Partial<api.ClientReply> = {}): api.ClientReply => ({
  id: "r1", from: "Mina", email: "mina@example.com", verdict: "question", note: "Can they start in March?", at: "2026-12-16T10:00:00Z",
  reply: null, reply_state: null, replied_at: null, kept: false, ...over });

describe("what the client said, on the candidate (simulation 5)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("a question can be answered here", async () => {
    vi.spyOn(api, "listClientReplies").mockResolvedValue([said()]);
    const reply = vi.spyOn(api, "replyToClient").mockResolvedValue(said({ reply: "Yes.", reply_state: "sent" }));
    const changed = vi.fn();
    render(<ClientReplies applicationId="a1" refresh={0} onChanged={changed} />);
    expect(await screen.findByText(/Can they start in March/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Email reply to Mina" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Reply to Mina"), { target: { value: "Yes." } });
    fireEvent.click(screen.getByRole("button", { name: "Email reply to Mina" }));
    await waitFor(() => expect(reply).toHaveBeenCalledWith("r1", "Yes."));
    expect(await screen.findByText(/You replied/)).toBeInTheDocument();
    expect(changed).toHaveBeenCalled();
  });

  it("165: the bar's Reply to client lands in the box for an unanswered question, and nowhere else", async () => {
    vi.spyOn(api, "listClientReplies").mockResolvedValue([said({ id: "r0", from: "Omar", verdict: "yes", note: null }), said()]);
    const { container } = render(<ClientReplies applicationId="a1" refresh={0} onChanged={vi.fn()} />);
    const box = await screen.findByLabelText("Reply to Mina");
    expect([...container.querySelectorAll("[data-approve]")]).toEqual([box]);
  });

  it("a reply that didn't go is not shown as sent", async () => {
    vi.spyOn(api, "listClientReplies").mockResolvedValue([said({ reply: "Yes.", reply_state: "failed" })]);
    render(<ClientReplies applicationId="a1" refresh={0} onChanged={vi.fn()} />);
    expect(await screen.findByText(/wasn't sent/)).toBeInTheDocument();
    expect(screen.getByLabelText("Reply to Mina")).toHaveValue("Yes.");
  });

  it("a No leaves the decision with the recruiter", async () => {
    vi.spyOn(api, "listClientReplies").mockResolvedValue([said({ verdict: "no", note: "Too junior" })]);
    const keep = vi.spyOn(api, "keepAnyway").mockResolvedValue(said({ verdict: "no", kept: true }));
    render(<ClientReplies applicationId="a1" refresh={0} onChanged={vi.fn()} />);
    expect(await screen.findByText(/Nothing has changed yet/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Go ahead anyway" }));
    await waitFor(() => expect(keep).toHaveBeenCalledWith("r1"));
  });

  it("shows nothing when nobody has answered", async () => {
    const list = vi.spyOn(api, "listClientReplies").mockResolvedValue([]);
    const { container } = render(<ClientReplies applicationId="a1" refresh={0} onChanged={vi.fn()} />);
    await waitFor(() => expect(list).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});

describe("a No the recruiter has already answered with a decision (finding 88)", () => {
  const no = () => vi.spyOn(api, "listClientReplies").mockResolvedValue([said({ verdict: "no", note: "Too junior" })]);

  it("says what was decided instead of asking for a decision", async () => {
    no();
    render(<ClientReplies applicationId="a1" refresh={0} onChanged={vi.fn()} decision={{ label: "Not progressing", at: "2026-12-16T11:00:00Z" }} />);
    expect(await screen.findByText(/After this you decided: Not progressing\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Go ahead anyway" })).not.toBeInTheDocument();
  });

  it("a decision made before the No doesn't answer it", async () => {
    no();
    render(<ClientReplies applicationId="a1" refresh={0} onChanged={vi.fn()} decision={{ label: "Shortlisted", at: "2026-12-16T09:00:00Z" }} />);
    expect(await screen.findByText(/Nothing has changed yet/)).toBeInTheDocument();
  });
});

describe("a Yes when an interview is already booked (finding 253)", () => {
  const yes = (over = {}) => vi.spyOn(api, "listClientReplies").mockResolvedValue([said({ verdict: "yes", note: "Please make the offer", ...over })]);

  it("can be answered by keeping the interview", async () => {
    yes();
    const keep = vi.spyOn(api, "keepAnyway").mockResolvedValue(said({ verdict: "yes", kept: true }));
    render(<ClientReplies applicationId="a1" refresh={0} onChanged={vi.fn()} nextKind="client_yes" />);
    fireEvent.click(await screen.findByRole("button", { name: "Keep the interview" }));
    await waitFor(() => expect(keep).toHaveBeenCalledWith("r1"));
    expect(await screen.findByText(/You kept the interview/)).toBeInTheDocument();
  });

  it("asks nothing when there is no interview to keep", async () => {
    yes();
    render(<ClientReplies applicationId="a1" refresh={0} onChanged={vi.fn()} nextKind="schedule" />);
    expect(await screen.findByText("Please make the offer")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Keep the interview" })).not.toBeInTheDocument();
  });
});
