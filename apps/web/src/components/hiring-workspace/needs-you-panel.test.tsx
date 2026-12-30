/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { NeedsYouPanel } from "./needs-you-panel";
import type { CanonicalCandidate } from "@/lib/canonical-state";
import * as api from "@/lib/api";
import { strongestFirst } from "@/lib/candidate-order";

vi.mock("@/lib/api", () => ({ listAttention: vi.fn(), resolveAttention: vi.fn() }));

const item = (over: Partial<api.AttentionOut>): api.AttentionOut => ({
  id: "att1", kind: "possible_duplicate", title: "x", description: null, application_id: "a",
  hiring_goal_id: "g1", role_title: "Engineer", candidate_name: "Asha", created_at: null, resolvable_here: true, ...over,
});
const cand = (id: string, name: string, step: Partial<api.NextStep>): CanonicalCandidate => ({
  id, displayName: name, needsAttention: (step.who ?? "you") === "you", lastActivityText: step.label ?? "", createdAt: "2026-12-01T00:00:00Z",
  nextStep: { phase: "new", phase_label: "New", who: "you", kind: "decide", label: "Your call.", action: "Decide", since: null, ...step },
}) as CanonicalCandidate;

describe("NeedsYouPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listAttention).mockResolvedValue([]);
  });

  it("shows nothing when nobody waits on the recruiter", () => {
    const { container } = render(
      <NeedsYouPanel hiringGoalId="g1" candidates={[cand("a", "Asha", { who: "candidate" })]} onOpen={vi.fn()} onChanged={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("F-06: lists everyone the rest of the page says needs you, longest waiting first", () => {
    const onOpen = vi.fn();
    render(<NeedsYouPanel hiringGoalId="g1" onOpen={onOpen} onChanged={vi.fn()} candidates={[
      cand("b", "Bala", { since: "2026-12-12T00:00:00Z", kind: "schedule", label: "Shortlisted. No interview arranged yet.", action: "Schedule interview" }),
      cand("a", "Asha", { since: "2026-12-10T00:00:00Z", label: "Meets every must-have. Shortlist?" }),
    ]} />);
    expect(screen.getByRole("heading", { name: "Needs you 2 people" })).toBeInTheDocument();
    const rows = screen.getAllByTestId("needs-you-item").map((r) => r.textContent);
    expect(rows[0]).toContain("Asha");
    // In the assistant's voice, the same words as Home (lib/needs-you-words.ts).
    expect(rows[0]).toContain("I read their resume. They meet every must-have.");
    expect(rows[0]).toContain("Shortlist Asha, or decide otherwise.");
    expect(rows[1]).toContain("Shortlisted. Pick a time and I'll draft the invitation to Bala.");
    // What the assistant did is led by the assistant glyph (assistant-line); the one action is ink.
    expect(screen.getAllByTestId("needs-you-item")[0].querySelector(".assistant-line")!.textContent).toBe("I read their resume. They meet every must-have.");
    expect(screen.getAllByTestId("needs-you-item")[0].querySelector(".assistant-line > .assistant-glyph")).not.toBeNull();
    expect(screen.getAllByTestId("needs-you-item")[1].querySelector(".assistant-line, .assistant-glyph")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Decide: Asha" }));
    expect(onOpen).toHaveBeenCalledWith("a");
  });

  it("D42: people waiting for the same thing are in the list's order, strongest first", () => {
    const must = (shown: boolean) => [{ is_core: true, assessment: shown ? "Strong evidence" : "Not shown" }] as CanonicalCandidate["criteria"];
    const weak = { ...cand("w", "Early Weak", { since: "2026-12-10T00:00:00Z" }), lane: "4", criteria: must(false) } as CanonicalCandidate;
    const strong = { ...cand("s", "Late Strong", { since: "2026-12-12T00:00:00Z" }), lane: "1", criteria: must(true) } as CanonicalCandidate;
    const other = cand("o", "Oldest Schedule", { since: "2026-12-01T00:00:00Z", kind: "schedule" });
    render(<NeedsYouPanel hiringGoalId="g1" onOpen={vi.fn()} onChanged={vi.fn()} candidates={[weak, strong, other]} />);
    const rows = screen.getAllByTestId("needs-you-item").map((r) => r.textContent);
    // The group that has waited longest leads; inside the "decide" group, the order of the list.
    expect(rows.map((r) => r?.match(/Oldest Schedule|Late Strong|Early Weak/)?.[0])).toEqual(["Oldest Schedule", "Late Strong", "Early Weak"]);
    expect(strongestFirst([weak, strong]).map((c) => c.id)).toEqual(["s", "w"]);
  });

  it("simulation 5: what a client answered comes first, and none of it is behind Show all", () => {
    const old = ["a", "b", "c"].map((id) => cand(id, `Old ${id}`, { since: "2026-12-01T00:00:00Z" }));
    const said = ["w", "x", "y", "z"].map((id) =>
      cand(id, `Asked ${id}`, { since: "2026-12-16T00:00:00Z", kind: "client_no", label: "Priya said no.", client_replied: true }));
    render(<NeedsYouPanel hiringGoalId="g1" onOpen={vi.fn()} onChanged={vi.fn()} candidates={[...old, ...said]} />);
    const rows = screen.getAllByTestId("needs-you-item").map((r) => r.textContent);
    expect(rows).toHaveLength(4);
    expect(rows.every((r) => r?.includes("Priya said no."))).toBe(true);
  });

  it("can mark reviewed only what the server says can be settled here", async () => {
    vi.mocked(api.listAttention).mockResolvedValue([
      item({}), item({ id: "att2", kind: "screening_approval", application_id: "b", resolvable_here: false }),
    ]);
    vi.mocked(api.resolveAttention).mockResolvedValue({ id: "att1", status: "resolved" });
    const onChanged = vi.fn();
    render(<NeedsYouPanel hiringGoalId="g1" onOpen={vi.fn()} onChanged={onChanged} candidates={[
      cand("a", "Asha", { kind: "possible_duplicate" }), cand("b", "Bala", { kind: "screening_approval" }), cand("c", "Chen", {}),
    ]} />);
    fireEvent.click(await screen.findByRole("button", { name: "Mark reviewed" }));
    await waitFor(() => expect(api.resolveAttention).toHaveBeenCalledWith("att1", "Reviewed by recruiter"));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });
});
