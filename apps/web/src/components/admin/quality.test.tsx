import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { formatCount, formatDuration, formatShare } from "@/lib/quality-api";

vi.mock("next/navigation", () => ({
  usePathname: () => "/admin",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => ({ get: () => "quality" }),
}));
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({ user: { user_id: "u1", name: "Ops", email: "ops@recruiter-ai.example", platform_role: "operator" }, loading: false }),
}));

const few = { fewer_than: 5 };
const share = (count: number, of: number) => ({ shown: true, count, of, rate: count / of, wilson95: [0.4, 0.8] });
const row = {
  candidates_added: { n: 40 }, candidates_read: { n: 38 }, lane_mix: { "1": { n: 12 }, "2": { n: 9 }, "3": { n: 11 }, "4": few, "5": few },
  recruiter_acted: { n: 30 }, agreement: share(18, 25), twin_advanced_recruiter_rejected: share(5, 12),
  twin_not_advanced_recruiter_advanced: { shown: false, reason: "fewer_than_5_count", of: 18 },
  not_a_match_recruiter_advanced: { shown: false, reason: "fewer_than_5_count", of: 13 },
  needs_you_resolutions: { "2": { advanced: { n: 6 }, held: few, rejected: few, undecided: few }, "4": { advanced: few, held: few, rejected: few, undecided: few }, "5": { advanced: few, held: few, rejected: few, undecided: few } },
  hires_by_first_lane: { "1": few, "2": few, "3": few, "4": few, "5": few, not_read: few },
  recruiter_undo_rate: { shown: false, reason: "fewer_than_5_count", of: 34 }, interview_rejudgments: { n: 7 },
  interview_rejudgments_changed_lane: { shown: false, reason: "fewer_than_5_count", of: 7 }, interview_feedback_submitted: { n: 9 },
  failed_reads: { shown: false, reason: "fewer_than_5_count", of: 40 }, median_time_to_first_read: { shown: true, seconds: 240, of: 38 },
};
const small = { ...row, candidates_added: few, candidates_read: few, recruiter_acted: few, agreement: { shown: false, reason: "fewer_than_5_cases" },
  median_time_to_first_read: { shown: false, reason: "fewer_than_5_cases" } };
const quality = {
  as_of: "2026-12-21T00:00:00Z", period: "30d", min_cell: 5, excluded: { account_statuses: ["internal"], workspaces: 2 },
  lane_names: { "1": "Strong match", "2": "Possible match", "3": "Not a match", "4": "Your call", "5": "Still open" },
  taxonomy_version: "j2-v3", functions_not_benchmarked: ["People & Talent"],
  overall: row,
  by_function: [{ ...row, function: "Software Engineering" }, { ...small, function: "Sales" }],
  by_workspace: [{ ...row, organization_id: "o1", name: "Northwind Pilot" }, { ...small, organization_id: "o2", name: "Tiny Pilot" }],
  side_by_side: [
    { family: "engineering", family_name: "Engineering", functions: ["Software Engineering"], roles: ["BE", "FE"],
      benchmark: { run_id: "bl-x", commit: "abc1234", created_at: null, mode: "resume", labels: "draft", outcome_agreement: { count: 60, of: 105, rate: 0.571, wilson95: [0.476, 0.662] } },
      pilot_agreement: share(18, 25) },
    { family: "startup", family_name: "Startup generalist", functions: ["Operations"], roles: ["SG"], benchmark: null, pilot_agreement: { shown: false, reason: "no_cases" } },
  ],
};

const fetchMock = vi.fn(async (url: string) => {
  const body = url.includes("/quality") ? quality : url.includes("/issues") ? { items: [], counts: { open: 0, in_progress: 0, resolved: 0 } } : {};
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
});

describe("Pilot quality (D78)", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockClear();
  });

  test("cells under 5 and absent data have words, never a small number or a 0", () => {
    expect(formatCount({ n: 12 })).toBe("12");
    expect(formatCount({ fewer_than: 5 })).toBe("Fewer than 5");
    expect(formatShare({ shown: true, count: 18, of: 25, rate: 0.72, wilson95: [0.524, 0.857] })).toBe("18 of 25 (72%) · 95% CI 52–86%");
    expect(formatShare({ shown: false, reason: "no_cases" })).toBe("No cases yet");
    expect(formatShare({ shown: false, reason: "fewer_than_5_cases" })).toBe("Fewer than 5 cases");
    expect(formatShare({ shown: false, reason: "fewer_than_5_count", of: 13 })).toBe("Fewer than 5 of 13");
    expect(formatShare({ shown: false, reason: "fewer_than_5_rest", of: 40 })).toBe("All but fewer than 5 of 40");
    expect(formatDuration({ shown: true, seconds: 240, of: 9 })).toBe("4 min");
    expect(formatDuration({ shown: false, reason: "no_cases" })).toBe("No reads yet");
  });

  test("the Quality tab says agreement not accuracy, states the exclusion, and shows the families side by side", async () => {
    const { default: AdminView } = await import("./admin-view");
    render(<AdminView />);
    expect(await screen.findByText(/Agreement with recruiters, not accuracy\./)).toBeTruthy();
    expect(screen.getByText(/Left out: 2 workspaces marked Internal/)).toBeTruthy();
    expect(screen.queryByText(/accuracy/i, { selector: "th, h2, h3, span" })).toBeNull();
    const side = screen.getByRole("region", { name: "Side by side with the benchmark" });
    expect(within(side).getByText(/60 of 105 \(57%\) · 95% CI 47–67%/)).toBeTruthy();
    expect(within(side).getByText(/abc1234 · draft labels/)).toBeTruthy();
    expect(within(side).getByText("No live run uploaded")).toBeTruthy();
    expect(within(side).getByText("No cases yet")).toBeTruthy();
    const ws = screen.getByRole("region", { name: "By workspace" });
    const tiny = within(ws).getByText("Tiny Pilot").closest("tr") as HTMLElement;
    expect(within(tiny).getAllByText("Fewer than 5").length).toBeGreaterThan(1);
    expect(within(tiny).getByText("Fewer than 5 cases")).toBeTruthy();
    expect(screen.getByText(/Real-world false rejection · Fewer than 5 of 13/)).toBeTruthy();
  });

  test("changing the period asks the server again", async () => {
    const { default: AdminView } = await import("./admin-view");
    render(<AdminView />);
    await screen.findByText(/Agreement with recruiters, not accuracy\./);
    fireEvent.click(screen.getByRole("button", { name: "All time" }));
    await screen.findByText(/Agreement with recruiters, not accuracy\./);
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/v1/platform/quality?period=all"))).toBe(true);
  });
});
