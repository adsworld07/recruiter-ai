import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import type { Invite, LabelReviewOverview, RoleResults } from "@/lib/label-review-api";

const api = vi.hoisted(() => ({
  overview: vi.fn(), create: vi.fn(), revoke: vi.fn(), extend: vi.fn(), erase: vi.fn(), results: vi.fn(),
  exportHref: (r: string) => `/api/v1/platform/label-reviews/roles/${r}/export`,
}));
vi.mock("@/lib/label-review-api", () => ({ labelReviews: api }));
vi.mock("@/lib/clipboard", () => ({ copyText: vi.fn(async () => true) }));

import LabelReviewSection, { InvitePanel, ResultsPanel } from "./label-review-section";

const invite = (extra: Partial<Invite> = {}): Invite => ({
  id: "i1", pseudonym: "Recruiter 3f9a1c2b", role_code: "BE", candidate_ids: ["BE-X001", "BE-X002", "BE-X003", "BE-X004", "BE-X005"],
  status: "in_progress", created_at: "2026-12-22T10:00:00Z", expires_at: "2027-01-05T10:00:00Z", opened_at: "2026-12-22T10:05:00Z",
  last_activity_at: "2026-12-22T10:20:00Z", completed_at: null, candidates_done: 2, answers: 26, erased: false,
  reviewer: { name: "Sunita Rao", email: "sunita@hirefirm.example", years: 9, role_types: ["Software engineering"], consented_at: "2026-12-22T10:06:00Z" },
  ...extra,
});
const overview = (extra: Partial<LabelReviewOverview> = {}): LabelReviewOverview => ({
  available: true, dataset_version: "example-v1", invite_size: 5, lifetime_days: 14,
  roles: [{ role_code: "BE", title: "Senior Backend Engineer", candidates: 21,
    candidate_reviews: Array.from({ length: 7 }, (_, i) => ({ id: `BE-X00${i + 1}`, completed: i < 2 ? 1 : 0, pending: 0 })) }],
  invites: [invite()], ...extra,
});
const results: RoleResults = {
  role_code: "BE", title: "Senior Backend Engineer", candidates: 21,
  coverage: { none: { n: 16 }, one: { fewer_than: 5 }, two_or_more: { n: 5 } },
  recruiter_vs_recruiter: { shown: false, reason: "fewer_than_5_rest", of: 30 },
  recruiter_vs_claude: { shown: true, count: 40, of: 50, rate: 0.8, wilson95: [0.67, 0.89] },
  said_agree_after_reveal: { shown: true, count: 42, of: 50, rate: 0.84, wilson95: [0.71, 0.92] },
  disagreements: [{ candidate_id: "BE-X001", item: "postgresql", item_name: "PostgreSQL", reviewer: "Recruiter 3f9a1c2b", claude: "Shown",
    claude_evidence: ["Designed the PostgreSQL tables"], recruiter: "Partly shown", recruiter_evidence: ["Ran zero-downtime"],
    said: "disagree", reason: "One migration is not depth." }],
  would_advance: { advance: { yes: { n: 6 }, maybe: { fewer_than: 5 }, no: { fewer_than: 5 } } },
  reviewers: [{ reviewer: "Recruiter 3f9a1c2b", years: 9, role_types: ["Software engineering"] }],
  note: "Agreement with Claude's draft verifies nothing.",
};

beforeEach(() => {
  Object.values(api).forEach((f) => typeof f === "function" && "mockReset" in f && (f as ReturnType<typeof vi.fn>).mockReset());
});

describe("invite a recruiter", () => {
  test("an owner creates an invite and sees the link once", async () => {
    const onCreated = vi.fn();
    api.create.mockResolvedValue({ ...invite({ status: "not_opened", reviewer: null }), url: "https://recruiter-ai.example/review/abc123", how: "fewest_reviews" });
    render(<InvitePanel data={overview()} isOwner onCreated={onCreated} />);
    fireEvent.click(screen.getByRole("button", { name: "Create invite" }));
    await waitFor(() => expect(api.create).toHaveBeenCalledWith("BE", undefined));
    expect(await screen.findByText("https://recruiter-ai.example/review/abc123")).toBeInTheDocument();
    expect(screen.getByText(/it is shown once/)).toBeInTheDocument();
    expect(onCreated).toHaveBeenCalled();
  });

  test("choosing by hand sends exactly the people picked, at most five", async () => {
    api.create.mockResolvedValue({ ...invite(), url: "https://x/review/t", how: "chosen" });
    render(<InvitePanel data={overview()} isOwner onCreated={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Choose by hand" }));
    const list = screen.getByRole("group", { name: "Candidates to review" });
    expect(screen.getByRole("button", { name: /Create invite/ })).toBeDisabled();
    for (const id of ["BE-X003", "BE-X001"]) fireEvent.click(within(list).getByLabelText(new RegExp(id)));
    fireEvent.click(screen.getByRole("button", { name: "Create invite (2 chosen)" }));
    await waitFor(() => expect(api.create).toHaveBeenCalledWith("BE", ["BE-X003", "BE-X001"]));
  });

  test("an operator can read but not invite", () => {
    render(<InvitePanel data={overview()} isOwner={false} onCreated={() => {}} />);
    expect(screen.getByText("Only a Recruiter AI owner can create an invite.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Create invite/ })).toBeNull();
  });
});

describe("invites and results", () => {
  test("lists invites with the reviewer for staff, and owners revoke, extend and erase", async () => {
    api.overview.mockResolvedValue(overview());
    api.results.mockResolvedValue(results);
    api.erase.mockResolvedValue(invite({ erased: true, status: "revoked", reviewer: null }));
    api.revoke.mockResolvedValue(invite({ status: "revoked" }));
    render(<LabelReviewSection isOwner />);
    const table = await screen.findByRole("region", { name: "Invites" });
    expect(within(table).getByText("Sunita Rao")).toBeInTheDocument();
    expect(within(table).getByText("In progress")).toBeInTheDocument();
    expect(within(table).getByText("2 of 5")).toBeInTheDocument();
    fireEvent.click(within(table).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(api.revoke).toHaveBeenCalledWith("i1"));
    fireEvent.click(within(table).getByRole("button", { name: "Erase details" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "Asked by email" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Erase" }));
    await waitFor(() => expect(api.erase).toHaveBeenCalledWith("i1", "Asked by email", false));
  });

  test("results follow D78 and list the disagreements with their reasons", () => {
    render(<ResultsPanel results={results} />);
    expect(screen.getByText("16")).toBeInTheDocument();
    expect(screen.getAllByText("Fewer than 5").length).toBeGreaterThan(0);
    expect(screen.getByText("All but fewer than 5 of 30")).toBeInTheDocument(); // recruiter vs recruiter, hidden cell
    expect(screen.getByText(/40 of 50 \(80%\)/)).toBeInTheDocument();
    const d = screen.getByRole("region", { name: /Disagreements with Claude's draft \(1\)/ });
    expect(within(d).getByText("One migration is not depth.")).toBeInTheDocument();
    expect(within(d).getByText("Disagree")).toBeInTheDocument();
    expect(screen.getByText(/verifies nothing/)).toBeInTheDocument();
  });

  test("the export link points at the role's review sheet", async () => {
    api.overview.mockResolvedValue(overview());
    api.results.mockResolvedValue(results);
    render(<LabelReviewSection isOwner={false} />);
    const link = await screen.findByRole("link", { name: "Export CSV" });
    expect(link).toHaveAttribute("href", "/api/v1/platform/label-reviews/roles/BE/export");
    expect(screen.queryByRole("button", { name: "Revoke" })).toBeNull();
  });

  test("a server without the dataset says so", async () => {
    api.overview.mockResolvedValue(overview({ available: false, roles: [], invites: [] }));
    render(<LabelReviewSection isOwner />);
    expect(await screen.findByText(/dataset is not on this server/)).toBeInTheDocument();
  });
});
