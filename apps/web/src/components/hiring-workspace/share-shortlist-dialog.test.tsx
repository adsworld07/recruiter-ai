import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { ShareShortlistDialog } from "./share-shortlist-dialog";

const link = (over: Partial<api.RoleReview> = {}): api.RoleReview => ({
  id: "l1", name: "Mina", email: "mina@example.com", status: "open", expires_at: null, email_state: "sent", last_opened_at: null, responses: [], ...over });
const people = [{ id: "a1", name: "Asha" }, { id: "a2", name: "Ben" }];
const preview: api.ShortlistPreview = {
  email: { to: "mina@example.com", subject: "Your view on 2 people for Backend Engineer, 24 Dec", text: "Hi Mina,\n\nRina would like your view." },
  role: "Backend Engineer", organization: "Acme", reviewer: "Mina",
  people: [{ application_id: "a1", name: "Asha", read: "Shown: Kafka.", pay: null, answer: null, requirements: [
    { name: "Kafka", importance: "must_have", verdict: "shown", quotes: ["Ran Kafka in production"], ratings: [] }] }],
};
const fill = () => {
  fireEvent.change(screen.getByLabelText("Their name"), { target: { value: "Mina" } });
  fireEvent.change(screen.getByLabelText("Their email"), { target: { value: "mina@example.com" } });
};

describe("sharing a shortlist with the hiring manager (B-14)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    // What Chrome says in India. The server may only know the modern name (241).
    const real = Intl.DateTimeFormat.prototype.resolvedOptions;
    vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockImplementation(function (this: Intl.DateTimeFormat) {
      return { ...real.call(this), timeZone: "Asia/Calcutta" };
    });
  });

  it("simulation 6: shows the email and the page before anything goes, for the people chosen", async () => {
    vi.spyOn(api, "listRoleReviews").mockResolvedValueOnce([]).mockResolvedValue([link()]);
    const look = vi.spyOn(api, "previewShortlist").mockResolvedValue(preview);
    const share = vi.spyOn(api, "shareShortlist").mockResolvedValue(link());
    render(<ShareShortlistDialog hiringGoalId="g1" people={people} onClose={vi.fn()} onOpenCandidate={vi.fn()} />);
    await waitFor(() => expect(screen.getByLabelText("Their name")).toHaveFocus());
    fill();
    fireEvent.click(screen.getByRole("checkbox", { name: "Ben" }));
    expect(screen.getByRole("checkbox", { name: /Show pay and notice period/ })).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByText("Ran Kafka in production")).toBeInTheDocument();
    expect(screen.getByText("Your view on 2 people for Backend Engineer, 24 Dec")).toBeInTheDocument();
    const sent = { name: "Mina", email: "mina@example.com", application_ids: ["a1"], show_pay: false, timezone: "Asia/Kolkata" };
    expect(look).toHaveBeenCalledWith("g1", sent);
    expect(share).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Email the link to mina@example.com" }));
    await waitFor(() => expect(share).toHaveBeenCalledWith("g1", sent));
  });

  it("217, 220: the send button stays in sight, and says who was read before the role changed", async () => {
    vi.spyOn(api, "listRoleReviews").mockResolvedValue([]);
    vi.spyOn(api, "previewShortlist").mockResolvedValue({ ...preview, read_before_change: ["Asha"] });
    render(<ShareShortlistDialog hiringGoalId="g1" people={people} onClose={vi.fn()} onOpenCandidate={vi.fn()} />);
    fill();
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    const send = await screen.findByRole("button", { name: "Email the link to mina@example.com" });
    expect(send.closest("[data-modal-footer]")).not.toBeNull();
    expect(screen.getByRole("region", { name: "The page" }).style.maxHeight).toBe(""); // one scroll, not a box in a box
    expect(screen.getByText(/You changed what you look for after I read Asha/)).toBeInTheDocument();
  });

  it("simulation 6: nobody chosen, nothing to preview", () => {
    vi.spyOn(api, "listRoleReviews").mockResolvedValue([]);
    render(<ShareShortlistDialog hiringGoalId="g1" people={people} onClose={vi.fn()} onOpenCandidate={vi.fn()} />);
    fill();
    for (const p of people) fireEvent.click(screen.getByRole("checkbox", { name: p.name }));
    expect(screen.getByRole("button", { name: "Preview" })).toBeDisabled();
  });

  it("sends one link and says what the manager will and won't see", async () => {
    const list = vi.spyOn(api, "listRoleReviews").mockResolvedValueOnce([]).mockResolvedValue([link()]);
    vi.spyOn(api, "previewShortlist").mockResolvedValue(preview);
    const share = vi.spyOn(api, "shareShortlist").mockResolvedValue(link());
    render(<ShareShortlistDialog hiringGoalId="g1" people={people} onClose={vi.fn()} onOpenCandidate={vi.fn()} />);
    expect(screen.getByText(/never see contact details/)).toBeInTheDocument();
    fill();
    fireEvent.click(screen.getByRole("checkbox", { name: /Show pay and notice period/ }));
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    fireEvent.click(await screen.findByRole("button", { name: "Email the link to mina@example.com" }));
    expect(await screen.findByText(/Hasn't opened it yet/)).toBeInTheDocument();
    expect(share).toHaveBeenCalledWith("g1", { name: "Mina", email: "mina@example.com", application_ids: ["a1", "a2"], show_pay: true, timezone: "Asia/Kolkata" });
    expect(list).toHaveBeenCalledTimes(2);
  });

  it("says it was sent, and to whom, before offering the form again", async () => {
    vi.spyOn(api, "listRoleReviews").mockResolvedValueOnce([]).mockResolvedValue([link()]);
    vi.spyOn(api, "previewShortlist").mockResolvedValue(preview);
    vi.spyOn(api, "shareShortlist").mockResolvedValue(link());
    render(<ShareShortlistDialog hiringGoalId="g1" people={people} onClose={vi.fn()} onOpenCandidate={vi.fn()} />);
    fill();
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    fireEvent.click(await screen.findByRole("button", { name: "Email the link to mina@example.com" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Sent to Mina at mina@example.com.");
    expect(screen.queryByLabelText("Their name")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Send to someone else" }));
    expect(screen.getByLabelText("Their name")).toHaveValue("");
  });

  it("never says sent when the email didn't go", async () => {
    vi.spyOn(api, "listRoleReviews").mockResolvedValueOnce([]).mockResolvedValue([link({ email_state: "failed" })]);
    vi.spyOn(api, "previewShortlist").mockResolvedValue(preview);
    vi.spyOn(api, "shareShortlist").mockResolvedValue(link({ email_state: "failed" }));
    render(<ShareShortlistDialog hiringGoalId="g1" people={people} onClose={vi.fn()} onOpenCandidate={vi.fn()} />);
    fill();
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    fireEvent.click(await screen.findByRole("button", { name: "Email the link to mina@example.com" }));
    expect(await screen.findByText(/The email wasn't sent/)).toBeInTheDocument();
    expect(screen.queryByText(/^Sent to/)).toBeNull();
  });

  it("shows what they said per person, and can close the link", async () => {
    vi.spyOn(api, "listRoleReviews").mockResolvedValue([link({ last_opened_at: "2026-12-14T10:00:00Z", responses: [
      { application_id: "a1", candidate_name: "Asha", verdict: "question", note: "Can she start in January?", at: null },
      { application_id: "a2", candidate_name: "Ben", verdict: "yes", note: "", at: null }] })]);
    const revoke = vi.spyOn(api, "revokeRoleReview").mockResolvedValue(link({ status: "closed" }));
    const open = vi.fn();
    render(<ShareShortlistDialog hiringGoalId="g1" people={people} onClose={vi.fn()} onOpenCandidate={open} />);
    expect(await screen.findByText("Can she start in January?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Asha" }));
    expect(open).toHaveBeenCalledWith("a1");
    fireEvent.click(screen.getByRole("button", { name: "Close Mina's link" }));
    await waitFor(() => expect(revoke).toHaveBeenCalledWith("l1"));
  });

  it("an email that failed is not reported as sent", async () => {
    vi.spyOn(api, "listRoleReviews").mockResolvedValue([link({ email_state: "failed" })]);
    render(<ShareShortlistDialog hiringGoalId="g1" people={people} onClose={vi.fn()} onOpenCandidate={vi.fn()} />);
    expect(await screen.findByText(/The email wasn't sent/)).toBeInTheDocument();
  });
});
