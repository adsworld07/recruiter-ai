/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { RediscoveryPanel } from "./rediscovery-panel";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({
  previewRediscovery: vi.fn(),
  addRediscovered: vi.fn(),
  draftInvitations: vi.fn(),
  approveMessages: vi.fn(),
}));

const draft = (id: string, appId: string, name: string, email: string) =>
  ({
    id,
    application_id: appId,
    candidate_name: name,
    recipient_email: email,
    from_label: "Acme via Recruiter AI",
    subject: "Backend Engineer at Acme: would you be interested?",
    body: `Hi ${name},\n\nYou applied to a role with us before.`,
    fixed_block: "Why you're receiving this: you applied to Acme before, and they kept your details.",
    content_hash: `hash-${id}`,
    delivery_state: "draft",
  }) as unknown as api.CandidateMessageOut;

const person = (id: string, name: string) => ({
  candidate_id: id,
  name,
  resume_date: "2026-03-01T00:00:00Z",
  matches: [
    {
      requirement_id: "r1",
      requirement_name: "Production ownership",
      importance: "must_have",
      term: "on-call",
      quote: "Led the on-call rotation for payments.",
    },
  ],
  other_searches: [{ hiring_goal_id: "g0", title: "Old search", lane: "2" }],
});

const preview = (people = [person("c1", "Asha"), person("c2", "Ravi")]) => ({
  run_id: "run1",
  terms: [{ requirement_id: "r1", requirement_name: "Production ownership", importance: "must_have", terms: ["on-call"] }],
  people,
  unreadable_count: 2,
  max_add: 25,
});

describe("RediscoveryPanel", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows why each person surfaced, with no score", async () => {
    vi.mocked(api.previewRediscovery).mockResolvedValue(preview());
    const { container } = render(
      <RediscoveryPanel hiringGoalId="g1" onClose={vi.fn()} onAdded={vi.fn()} onOpenUpload={vi.fn()} />,
    );
    expect(await screen.findByText("Asha")).toBeInTheDocument();
    expect(screen.getAllByText("on-call", { selector: "mark" })).toHaveLength(2);
    expect(screen.getAllByText(/Also on: Old search/)).toHaveLength(2);
    expect(screen.getByText(/2 people in your workspace have no readable resume on file/)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/score|\d+\s*\/\s*\d+|%/i);
  });

  it("adds only the selected people, contacts nobody, and shows every invitation before it is sent", async () => {
    vi.mocked(api.previewRediscovery).mockResolvedValue(preview());
    vi.mocked(api.addRediscovered).mockResolvedValue({
      run_id: "run1",
      added: [
        { candidate_id: "c1", application_id: "a1" },
        { candidate_id: "c2", application_id: "a2" },
      ],
      skipped: [],
      replay: false,
    });
    vi.mocked(api.draftInvitations).mockResolvedValue({
      drafts: [draft("m1", "a1", "Asha", "asha@example.com")],
      skipped: [{ application_id: "a2", reason: "Add their email address first.", needs_email: true }],
    });
    vi.mocked(api.approveMessages).mockResolvedValue({ approved: 1, queued: 1, batch_id: null, messages: [] });
    const onAdded = vi.fn();
    render(<RediscoveryPanel hiringGoalId="g1" onClose={vi.fn()} onAdded={onAdded} onOpenUpload={vi.fn()} />);
    const add = await screen.findByRole("button", { name: /and invite/ });
    expect(add).toBeDisabled();
    fireEvent.click(screen.getByLabelText("Select Asha"));
    fireEvent.click(screen.getByLabelText("Select Ravi"));
    fireEvent.click(screen.getByRole("button", { name: "Add 2 and invite" }));
    await waitFor(() => expect(api.addRediscovered).toHaveBeenCalledWith("g1", "run1", ["c1", "c2"]));
    await waitFor(() => expect(api.draftInvitations).toHaveBeenCalledWith("g1", ["a1", "a2"]));

    // Held, not read; the recipient and the exact text are shown; nothing sent yet.
    expect(await screen.findByText(/Not yet applied/)).toBeInTheDocument();
    expect(screen.getByText("asha@example.com")).toBeInTheDocument();
    expect(screen.getByText(/Why you're receiving this/)).toBeInTheDocument();
    expect(screen.getByText(/No email on file for Ravi/)).toBeInTheDocument();
    expect(api.approveMessages).not.toHaveBeenCalled();
    expect(onAdded).toHaveBeenCalled();

    // Pressing Send approves exactly what was shown.
    fireEvent.click(screen.getByRole("button", { name: "Send 1 invitation" }));
    await waitFor(() =>
      expect(api.approveMessages).toHaveBeenCalledWith([
        { message_id: "m1", recipient_email: "asha@example.com", content_hash: "hash-m1" },
      ]),
    );
    expect(await screen.findByText(/1 invitation approved and on the way/)).toBeInTheDocument();
    expect(screen.getByText(/Still to invite: Ravi/)).toBeInTheDocument();
  });

  it("can leave the invitations for later without sending anything", async () => {
    vi.mocked(api.previewRediscovery).mockResolvedValue(preview());
    vi.mocked(api.addRediscovered).mockResolvedValue({
      run_id: "run1",
      added: [{ candidate_id: "c1", application_id: "a1" }],
      skipped: [],
      replay: false,
    });
    vi.mocked(api.draftInvitations).mockResolvedValue({ drafts: [draft("m1", "a1", "Asha", "asha@example.com")], skipped: [] });
    const onClose = vi.fn();
    render(<RediscoveryPanel hiringGoalId="g1" onClose={onClose} onAdded={vi.fn()} onOpenUpload={vi.fn()} />);
    fireEvent.click(await screen.findByLabelText("Select Asha"));
    fireEvent.click(screen.getByRole("button", { name: "Add 1 and invite" }));
    fireEvent.click(await screen.findByRole("button", { name: "Not now" }));
    expect(onClose).toHaveBeenCalled();
    expect(api.approveMessages).not.toHaveBeenCalled();
  });

  it("says why nobody can be invited while the job page is unpublished", async () => {
    vi.mocked(api.previewRediscovery).mockResolvedValue(preview());
    vi.mocked(api.addRediscovered).mockResolvedValue({
      run_id: "run1",
      added: [{ candidate_id: "c1", application_id: "a1" }],
      skipped: [],
      replay: false,
    });
    vi.mocked(api.draftInvitations).mockResolvedValue({
      drafts: [],
      skipped: [{ application_id: "a1", reason: "The job page isn't published, so there's nowhere to apply. Publish the job first.", needs_email: false }],
    });
    render(<RediscoveryPanel hiringGoalId="g1" onClose={vi.fn()} onAdded={vi.fn()} onOpenUpload={vi.fn()} />);
    fireEvent.click(await screen.findByLabelText("Select Asha"));
    fireEvent.click(screen.getByRole("button", { name: "Add 1 and invite" }));
    expect(await screen.findByText(/Asha can't be invited yet: .*Publish the job first/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Send/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Done" })).toBeInTheDocument();
  });

  it("hands the recruiter somewhere to go when nobody matches", async () => {
    vi.mocked(api.previewRediscovery).mockResolvedValue(preview([]));
    const onOpenUpload = vi.fn();
    render(<RediscoveryPanel hiringGoalId="g1" onClose={vi.fn()} onAdded={vi.fn()} onOpenUpload={onOpenUpload} />);
    fireEvent.click(await screen.findByRole("button", { name: "Add resumes" }));
    expect(onOpenUpload).toHaveBeenCalled();
  });
});
