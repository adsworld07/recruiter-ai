import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { formatRate } from "@/lib/benchmark-api";

let role: "owner" | "operator" | null = "owner";
vi.mock("next/navigation", () => ({
  usePathname: () => "/admin/benchmark",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => ({ get: () => null }),
}));
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({ user: { user_id: "u1", name: "Founder", email: "f@recruiter-ai.example", platform_role: role }, loading: false }),
}));

const rate = (count: number, of: number, extra = {}) => ({ count, of, rate: count / of, wilson95: [0.5, 0.9], measured_against: { draft: of }, n_failed_excluded: 0, ...extra });
const group = { n: 21, failed: 0, outcome_agreement: rate(12, 21), no_false_rejection: rate(15, 16), false_acceptance: rate(2, 18), must_have_state_agreement: rate(40, 63), lanes: { "2": 21 } };
const overview = {
  available: true,
  dataset: { version: "example-v1", seed: 20261221, generator_sha256: "abc", synthetic: true, candidates: 300, variants: 15,
    scenarios: Array.from({ length: 13 }, (_, i) => ({ name: `s${i}`, per_role: 1 })),
    roles: [{ role_code: "BE", role_key: "backend_engineer", family: "Engineering", candidates: 20, variants: 1 }],
    labels: "draft" },
  can_start: false,
  start_refusal: "This server has no eval database (RECRUITER_AI_EVAL_DATABASE_URL is not set), so runs start from the command line.",
  runs: [{ run_id: "bl-1-resume-aaaaaa", mode: "resume", model: "fake-lexical", status: "complete", done: 315, total: 315, failed: 0, roles: ["BE"], outcome_agreement: rate(150, 315) }],
};
const run = {
  run_id: "bl-1-resume-aaaaaa", mode: "resume", model: "fake-lexical", caveat: "Fake model: checks the mechanics only.", mechanics_only: true, created_at: null,
  dataset: { version: "example-v1", candidates: 315, roles: ["BE"], includes_pairs: true },
  provenance: { git_commit: "abc123" }, label_leak_check: { leaked: false, checked_strings: 400, model_input_chars: 1000, found: [] },
  identity_check: { identity_in_judge_input: false, finding_g11_phone_in_judge_input: 315 },
  summary: { candidates: 315, failed_candidates: { count: 0, ids: [], errors: {} }, label_status: { draft: 315 },
    metrics: { no_false_rejection: rate(250, 260, { proposed_internal_target: 0.95 }), fairness_pair_consistency: rate(15, 15, { proposed_internal_target: 0.95 }) },
    also_reported: {}, fairness_pairs: [], by_role: { BE: group }, by_family: { Engineering: group }, by_scenario: { ideal: group },
    misses: [{ id: "BE-X004", role_code: "BE", scenario: "transferable", expected: "investigate", lane: "3", kind: "false_rejection", state_mismatches: {}, evidence: [] }] },
  failed_records: [], records: [],
};

// The recruiter review section on the same page (tested in label-review.test.tsx).
const labelReviewBody = { available: false, dataset_version: null, invite_size: 5, lifetime_days: 14, roles: [], invites: [] };
let overviewBody: unknown = overview;
let overviewQueue: unknown[] = [];
const estimateBody = {
  mode: "resume", candidates: 21, candidate_runs: 21, roles: ["BE"], pairs: true,
  per_candidate: { resume: { input_tokens: 2000, output_tokens: 800, basis: "last_live_report", run_id: "bl-0-resume-live01", measured_candidates: 20 } },
  input_tokens: 42000, output_tokens: 16800, cost_usd: 0.0109, cost_usd_with_retries: 0.0131, priced_at: "gemini-3.5-flash-lite",
  unpriced_models: [], basis: "last_live_report", runs_today: 1, per_day: 3, refusal: null,
};
const point = (run_id: string, commit: string, created_at: string, c: number) => ({
  run_id, commit, created_at, n: 105, labels: "draft",
  outcome_agreement: rate(c, 105), false_acceptance: rate(9, 60), no_false_rejection: rate(80, 85),
});
let trendBody: unknown = { modes: {}, live_runs: 0, fake_runs_left_out: 2, labels_note: "draft" };
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const post = init?.method === "POST";
  const body = url.includes("/label-reviews") ? (url.includes("/results") ? null : labelReviewBody)
    : url.endsWith("/reports") && post
    ? { run_id: "bl-9-resume-zzzzzz", stored: true, candidates: 315 }
    : url.endsWith("/trend") ? trendBody
    : url.includes("/estimate") ? estimateBody
    : url.endsWith("/runs/stop") ? { stopping: true, launch_id: "l1" }
    : url.endsWith("/runs") && post ? { started: true, launch_id: "l1", live: true, estimate: estimateBody }
    : url.includes("/runs/") ? run : (overviewQueue.length ? overviewQueue.shift() : overviewBody);
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
});

describe("Hire Benchmark Lab", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockClear();
    role = "owner";
    overviewBody = overview;
    overviewQueue = [];
    trendBody = { modes: {}, live_runs: 0, fake_runs_left_out: 2, labels_note: "draft" };
  });

  test("the trend shows live runs per family, labelled by commit, with draft labels said out loud", async () => {
    trendBody = {
      modes: { resume: { engineering: [point("bl-a", "aaaaaaa", "2026-12-18T00:00:00Z", 50), point("bl-b", "bbbbbbb", "2026-12-20T00:00:00Z", 60)] } },
      live_runs: 2, fake_runs_left_out: 3, labels_note: "draft",
    };
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    expect(await screen.findByRole("region", { name: "Trend" })).toBeTruthy();
    expect(screen.getByText(/3 fake runs left out/)).toBeTruthy();
    expect(screen.getByText(/draft labels/, { selector: "strong" })).toBeTruthy();
    expect(screen.getByText("2 live runs")).toBeTruthy();
    expect(screen.getAllByText("aaaaaaa").length).toBe(3); // one per metric chart
    expect(screen.getByRole("img", { name: /Engineering Outcome agreement: aaaaaaa 48%, bbbbbbb 57%/ })).toBeTruthy();
  });

  test("with no live run stored the trend says how to get one, not a zero", async () => {
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    expect(await screen.findByText(/No live runs stored yet. Start a live run below/)).toBeTruthy();
  });

  test("one role reads '1 role' (guide issue 5)", async () => {
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    fireEvent.click(await screen.findByRole("button", { name: /BE · backend engineer/ }));
    expect(screen.getByRole("button", { name: "Start fake run (1 role)" })).toBeTruthy();
  });

  test("after Start the page polls until the run appears, then follows it (guide issue 1)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      overviewBody = { ...overview, can_start: true, start_refusal: null };
      const { default: BenchmarkView } = await import("./benchmark-view");
      render(<BenchmarkView />);
      const start = await screen.findByRole("button", { name: /Start fake run/ });
      // The progress file is not written yet when the page first reloads.
      fireEvent.click(start);
      expect(await screen.findByText(/updates by itself/)).toBeTruthy();
      overviewBody = { ...overview, can_start: false, start_refusal: "A run is already in progress.",
        runs: [{ run_id: "bl-2-resume-bbbbbb", mode: "resume", model: "fake-lexical", status: "running", done: 4, total: 315, failed: 0, roles: null }, ...overview.runs] };
      await vi.advanceTimersByTimeAsync(2000);
      expect(await screen.findByText("bl-2-resume-bbbbbb")).toBeTruthy();
      expect(screen.getByText("4/315")).toBeTruthy();
      overviewBody = { ...overview, can_start: true, start_refusal: null,
        runs: [{ ...overview.runs[0], run_id: "bl-2-resume-bbbbbb" }, ...overview.runs] };
      await vi.advanceTimersByTimeAsync(4500);
      await waitFor(() => expect(screen.queryByText("A run is already in progress.")).toBeNull());
      expect((screen.getByRole("button", { name: /Start fake run/ }) as HTMLButtonElement).disabled).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  test("an owner uploads a run's report, sent as-is to the staff API", async () => {
    overviewBody = { available: false, runs: [], dataset: null, can_start: false, can_upload: true, start_refusal: "Runs start on a checkout of the code, then their reports are uploaded here." };
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    expect(await screen.findByText(/No benchmark reports on this server yet/)).toBeTruthy();
    const input = screen.getByLabelText(/Report file/) as HTMLInputElement;
    const file = new File(['{"harness":"hire-benchmark-lab"}'], "bl-9.json", { type: "application/json" });
    Object.defineProperty(file, "text", { value: () => Promise.resolve('{"harness":"hire-benchmark-lab"}') });
    fireEvent.change(input, { target: { files: [file] } });
    expect(await screen.findByText(/Stored bl-9-resume-zzzzzz \(315 candidates\)/)).toBeTruthy();
    const post = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith("/v1/platform/benchmark/reports") && i?.method === "POST");
    expect(post?.[1]?.body).toBe('{"harness":"hire-benchmark-lab"}');
  });

  test("an operator can read but not upload", async () => {
    role = "operator";
    overviewBody = { available: false, runs: [], dataset: null, can_start: false, can_upload: true, start_refusal: null };
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    expect(await screen.findByText("Only a Recruiter AI owner can upload a report.")).toBeTruthy();
    expect(screen.queryByLabelText(/Report file/)).toBeNull();
  });

  test("a rate is never shown without its count and interval", () => {
    expect(formatRate({ count: 3, of: 4, rate: 0.75, wilson95: [0.301, 0.954] })).toBe("3/4 (75%) · 95% CI 30%–96%");
    expect(formatRate({ count: 0, of: 0, rate: null, wilson95: null })).toBe("no cases");
  });

  test("staff see draft-label results with counts, intervals and proposed targets", async () => {
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    expect(await screen.findByText("Hire Benchmark Lab")).toBeTruthy();
    await waitFor(() => expect(screen.getByRole("cell", { name: "No false rejection" })).toBeTruthy());
    expect(screen.getByText(/250\/260 \(96%\) · 95% CI 50%–90%/)).toBeTruthy();
    expect(screen.getByText("Proposed internal target")).toBeTruthy();
    expect(screen.getByText(/315 draft labels/)).toBeTruthy();
    expect(screen.getByText("BE-X004")).toBeTruthy();
    expect(screen.getByText(/Phone in judge input: 315/)).toBeTruthy();
    // No eval database on this server: the start button is off and says why.
    expect((screen.getByRole("button", { name: /Start fake run/ }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/no eval database/)).toBeTruthy();
  });

  test("an operator reads but cannot start a run", async () => {
    role = "operator";
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    expect(await screen.findByText("Only a Recruiter AI owner can start a run.")).toBeTruthy();
  });

  test("anyone who is not staff gets a plain not-found and no benchmark request", async () => {
    role = null;
    const { AdminGate } = await import("@/app/admin/admin-gate");
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<AdminGate><BenchmarkView /></AdminGate>);
    expect(screen.getByText("Page not found")).toBeTruthy();
    expect(screen.queryByText("Hire Benchmark Lab")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

// D65, amended by the operator (2026-12-21): an owner starts a live run from the page.
const liveOpen = { can_start: true, refusal: null, runs_today: 1, per_day: 3 };
const launch = (over: Record<string, unknown> = {}) => ({
  launch_id: "l1", live: true, mode: "resume", roles: ["BE"], pairs: true, fake: null, candidates: 21,
  estimate: estimateBody, started_at: new Date(Date.now() - 65_000).toISOString(), status: "running",
  parts: [{ run_id: "bl-2-resume-l1l1l1", mode: "resume", status: "running", done: 7, total: 21, failed: 1, last: "BE-X007" }],
  done: 7, total: 21, failed_so_far: 1, ...over,
});

describe("Hire Benchmark Lab: live runs", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockClear();
    role = "owner";
    overviewQueue = [];
    overviewBody = { ...overview, can_start: true, start_refusal: null, live: liveOpen, launch: null };
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  const posts = (suffix: string) => fetchMock.mock.calls.filter(([u, i]) => String(u).endsWith(suffix) && i?.method === "POST");

  test("a live run starts only after the owner has seen the roles, mode, candidates and estimated cost", async () => {
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    fireEvent.click(await screen.findByRole("button", { name: "BE · backend engineer" }));
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "live" } });
    fireEvent.change(screen.getByLabelText("Mode"), { target: { value: "resume" } });
    expect(screen.getByText("Live runs today: 1 of 3 (UTC day).")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Review live run (1 role)" }));

    const confirm = await screen.findByRole("region", { name: "Confirm live run" });
    const est = fetchMock.mock.calls.find(([u]) => String(u).includes("/estimate"));
    expect(String(est?.[0])).toContain("mode=resume&roles=BE&pairs=true");
    expect(within(confirm).getByText("BE · backend engineer")).toBeTruthy();
    expect(within(confirm).getByText("Resume only")).toBeTruthy();
    expect(within(confirm).getByText(/^21 \(including fairness assistants\)/)).toBeTruthy();
    expect(within(confirm).getByText("about $0.011")).toBeTruthy();
    expect(within(confirm).getByText(/measured on the last live report, bl-0-resume-live01 \(20 candidates\)/)).toBeTruthy();
    expect(within(confirm).getByText("1 of 3 (UTC day)")).toBeTruthy();
    expect(posts("/v1/platform/benchmark/runs")).toHaveLength(0); // nothing has started yet

    fireEvent.click(within(confirm).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("region", { name: "Confirm live run" })).toBeNull();
    expect(posts("/v1/platform/benchmark/runs")).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Review live run (1 role)" }));
    overviewBody = { ...overviewBody as object, launch: launch() };
    fireEvent.click(within(await screen.findByRole("region", { name: "Confirm live run" })).getByRole("button", { name: "Start live run, about $0.011" }));
    await waitFor(() => expect(posts("/v1/platform/benchmark/runs")).toHaveLength(1));
    const body = JSON.parse(String(posts("/v1/platform/benchmark/runs")[0][1]?.body));
    expect(body).toEqual({ mode: "resume", roles: ["BE"], fake: "lexical", pairs: true, live: true, confirm: true });
    expect(JSON.stringify(body)).not.toMatch(/key/i); // the key is the server's; the browser never sends one
    // Progress appears at once, without pressing Refresh (issue 1 in the guide).
    expect(await screen.findByRole("region", { name: "Live run in progress" })).toBeTruthy();
  });

  test("over the daily cap the page says why and offers no live start", async () => {
    overviewBody = { ...overviewBody as object, live: { can_start: false, runs_today: 3, per_day: 3,
      refusal: "Today's limit of 3 live runs is used (3 started since 00:00 UTC). It resets at 00:00 UTC; BENCHMARK_LIVE_RUNS_PER_DAY sets the limit." } };
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    fireEvent.change(await screen.findByLabelText("Model"), { target: { value: "live" } });
    expect(screen.getByText(/Today's limit of 3 live runs is used/)).toBeTruthy();
    expect((screen.getByRole("button", { name: /Review live run/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  test("progress updates by itself while the run goes, Stop ends it, and the finished run opens", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    overviewBody = { ...overviewBody as object, launch: launch() };
    const { default: BenchmarkView, POLL_MS } = await import("./benchmark-view");
    render(<BenchmarkView />);
    const panel = await screen.findByRole("region", { name: "Live run in progress" });
    expect(within(panel).getByText(/7 of 21 candidate runs, 1 failed \(recorded, never skipped\) · last read BE-X007/)).toBeTruthy();
    expect(within(panel).getByRole("progressbar").getAttribute("aria-valuenow")).toBe("7");
    expect(within(panel).getByText(/started 1m \d+s ago/)).toBeTruthy();
    const overviewCalls = () => fetchMock.mock.calls.filter(([u]) => String(u).endsWith("/v1/platform/benchmark")).length;
    const before = overviewCalls();

    overviewQueue = [{ ...overviewBody as object, launch: launch({ done: 15, failed_so_far: 1, parts: [{ run_id: "bl-2-resume-l1l1l1", mode: "resume", status: "running", done: 15, total: 21, failed: 1, last: "BE-X015" }] }) }];
    await act(async () => { vi.advanceTimersByTime(POLL_MS); });
    await waitFor(() => expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("15"));
    expect(overviewCalls()).toBe(before + 1);

    fireEvent.click(within(screen.getByRole("region", { name: "Live run in progress" })).getByRole("button", { name: "Stop run" }));
    await waitFor(() => expect(posts("/v1/platform/benchmark/runs/stop")).toHaveLength(1));

    overviewBody = { ...overviewBody as object, launch: launch({ status: "stopped", finished_at: new Date().toISOString(), done: 15,
      run_ids: [], stored_run_ids: [], input_tokens: 30000, output_tokens: 12000, cost_usd: 0.0078 }) };
    await act(async () => { vi.advanceTimersByTime(POLL_MS); });
    const done = await screen.findByRole("region", { name: "Last run started here" });
    expect(within(done).getByText("Stopped")).toBeTruthy();
    expect(within(done).getByText(/used 30,000 input and 12,000 output tokens, about \$0.008/)).toBeTruthy();
    expect(within(done).queryByRole("button", { name: "Stop run" })).toBeNull();

    // Polling stops once nothing is running.
    const settled = overviewCalls();
    await act(async () => { vi.advanceTimersByTime(POLL_MS * 3); });
    expect(overviewCalls()).toBe(settled);
  });

  test("a finished live run says it was stored and opens from the panel; operators see no Stop", async () => {
    role = "operator";
    overviewBody = { ...overviewBody as object, launch: launch({ status: "complete_with_failures", finished_at: new Date().toISOString(),
      done: 21, failed: 1, run_ids: ["bl-1-resume-aaaaaa"], stored_run_ids: ["bl-1-resume-aaaaaa"], input_tokens: 42000, output_tokens: 16000, cost_usd: 0.0106 }) };
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    const done = await screen.findByRole("region", { name: "Last run started here" });
    expect(within(done).getByText("Finished, with failed candidates")).toBeTruthy();
    expect(within(done).getByText(/Stored on this server, so it is in Runs and Compare/)).toBeTruthy();
    fireEvent.click(within(done).getByRole("button", { name: "bl-1-resume-aaaaaa" }));
    expect(screen.queryByRole("button", { name: "Stop run" })).toBeNull();
  });

  test("an operator sees a run in progress but cannot stop it", async () => {
    role = "operator";
    overviewBody = { ...overviewBody as object, launch: launch() };
    const { default: BenchmarkView } = await import("./benchmark-view");
    render(<BenchmarkView />);
    expect(await screen.findByRole("region", { name: "Live run in progress" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Stop run" })).toBeNull();
  });
});
