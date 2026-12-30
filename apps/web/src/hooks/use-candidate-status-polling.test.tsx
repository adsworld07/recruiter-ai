import { renderHook, act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import {
  useCandidateStatusPolling,
  mergeCandidateLists,
  isCandidateActiveProcessing,
  hasNonterminalCandidates,
} from "./use-candidate-status-polling";
import { CandidatesTab } from "@/components/hiring-workspace/candidates-tab";
import { SourcingRunSummaryBlock } from "@/components/search-room-assistant/blocks/sourcing-run-summary-block";
import type { SourcingRunSummaryBlock as SourcingRunSummaryBlockType } from "@/components/search-room-assistant/types";
import { toCanonical, CanonicalCandidate } from "@/lib/canonical-state";
import * as api from "@/lib/api";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof api>();
  return {
    ...actual,
    listApplications: vi.fn(),
    getSourcingRun: vi.fn(),
    retryApplicationProcessing: vi.fn(),
  };
});

function makeCanonicalCandidate(overrides: Partial<CanonicalCandidate> = {}): CanonicalCandidate {
  const id = overrides.id || "app-1";
  const raw: api.ApplicationListOut = {
    application_id: id,
    hiring_goal_id: "goal-1",
    candidate: {
      name: overrides.displayName || "Alan Sample",
      email: overrides.email || "alan@example.com",
      source: "sourcing:github",
      pii_cleared: true,
    },
    criteria: overrides.criteria || [],
    judgment: overrides.judgment === "Processing" ? null : (overrides.judgment || null),
    lane: overrides.lane || null,
    stage: overrides.stage || "applied",
    stage_label: overrides.stageLabel || "Evaluating Candidate",
    shortlisting_status: overrides.shortlistingStatus || "not_evaluated",
    shortlisting_label: overrides.shortlistingLabel || "Not Yet Evaluated",
    waiting_for: "none",
    source: "sourcing:github",
    source_platform: "github",
    pii_cleared: true,
    created_at: overrides.createdAt || "2026-10-30T10:00:00Z",
    updated_at: overrides.updatedAt || "2026-10-30T10:00:00Z",
    processing_status: overrides.processingStatus !== undefined ? overrides.processingStatus : "queued",
    processing_error: overrides.processingError || null,
    ...(overrides.raw || {}),
  };
  const canonical = toCanonical(raw);
  return {
    ...canonical,
    ...overrides,
    raw,
  };
}

describe("useCandidateStatusPolling and State Synchronization", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.clearAllTimers();
    vi.useRealTimers();
  });

  // ── 1. Polling starts when a candidate is queued ──────────────────────────
  it("starts polling when a candidate is queued", () => {
    const queuedCandidate = makeCanonicalCandidate({ processingStatus: "queued" });
    const onUpdate = vi.fn();

    const { result } = renderHook(() =>
      useCandidateStatusPolling({
        goalId: "goal-1",
        candidates: [queuedCandidate],
        onUpdateCandidates: onUpdate,
        initialIntervalMs: 4000,
      })
    );

    expect(result.current.isPolling).toBe(true);
    expect(result.current.nonterminalCount).toBe(1);
    expect(result.current.currentIntervalMs).toBe(4000);
  });

  // ── 2. Polling continues while processing remains active ──────────────────
  it("continues polling while processing remains active (running)", async () => {
    const runningCandidate = makeCanonicalCandidate({ processingStatus: "running", stage: "understanding" });
    const onUpdate = vi.fn();

    vi.mocked(api.listApplications).mockResolvedValue([
      {
        ...runningCandidate.raw,
        stage: "verifying",
        processing_status: "running",
      },
    ]);

    const { result } = renderHook(() =>
      useCandidateStatusPolling({
        goalId: "goal-1",
        candidates: [runningCandidate],
        onUpdateCandidates: onUpdate,
        initialIntervalMs: 4000,
      })
    );

    expect(result.current.isPolling).toBe(true);

    // Fast-forward 4 seconds
    await act(async () => {
      vi.advanceTimersByTime(4000);
    });

    expect(api.listApplications).toHaveBeenCalledTimes(1);
    expect(result.current.isPolling).toBe(true);
  });

  // ── 3. Polling stops when all relevant candidates reach terminal states ───
  it("stops polling when all relevant candidates reach terminal states", () => {
    const completedCandidate = makeCanonicalCandidate({
      processingStatus: "completed",
      judgment: "Strongly Recommended",
      lane: "1",
      stage: "completed",
    });
    const failedCandidate = makeCanonicalCandidate({
      id: "app-2",
      processingStatus: "failed",
      processingError: "Corrupted PDF",
    });

    const onUpdate = vi.fn();

    const { result } = renderHook(() =>
      useCandidateStatusPolling({
        goalId: "goal-1",
        candidates: [completedCandidate, failedCandidate],
        onUpdateCandidates: onUpdate,
      })
    );

    expect(result.current.isPolling).toBe(false);
    expect(result.current.nonterminalCount).toBe(0);
  });

  // ── 4. Polling pauses when browser tab becomes hidden ─────────────────────
  it("pauses polling when the browser tab becomes hidden", async () => {
    const queuedCandidate = makeCanonicalCandidate({ processingStatus: "queued" });
    const onUpdate = vi.fn();

    const { result } = renderHook(() =>
      useCandidateStatusPolling({
        goalId: "goal-1",
        candidates: [queuedCandidate],
        onUpdateCandidates: onUpdate,
        initialIntervalMs: 4000,
      })
    );

    expect(result.current.isPolling).toBe(true);

    // Simulate tab hiding
    act(() => {
      Object.defineProperty(document, "visibilityState", {
        configurable: true,
        get: () => "hidden",
      });
      document.dispatchEvent(new Event("visibilitychange"));
    });

    expect(result.current.isPaused).toBe(true);
    expect(result.current.isPolling).toBe(false);

    // Advancing timers should not execute any fetch while hidden
    await act(async () => {
      vi.advanceTimersByTime(10000);
    });
    expect(api.listApplications).not.toHaveBeenCalled();

    // Reset visibility
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      get: () => "visible",
    });
  });

  // ── 5. Polling resumes when tab becomes visible ───────────────────────────
  it("resumes polling when the browser tab becomes visible again", async () => {
    const queuedCandidate = makeCanonicalCandidate({ processingStatus: "queued" });
    const onUpdate = vi.fn();

    vi.mocked(api.listApplications).mockResolvedValue([queuedCandidate.raw]);

    const { result } = renderHook(() =>
      useCandidateStatusPolling({
        goalId: "goal-1",
        candidates: [queuedCandidate],
        onUpdateCandidates: onUpdate,
        initialIntervalMs: 4000,
      })
    );

    // Hide tab
    act(() => {
      Object.defineProperty(document, "visibilityState", {
        configurable: true,
        get: () => "hidden",
      });
      document.dispatchEvent(new Event("visibilitychange"));
    });

    expect(result.current.isPaused).toBe(true);

    // Show tab
    await act(async () => {
      Object.defineProperty(document, "visibilityState", {
        configurable: true,
        get: () => "visible",
      });
      document.dispatchEvent(new Event("visibilitychange"));
    });

    expect(result.current.isPaused).toBe(false);
    expect(result.current.isPolling).toBe(true);
    expect(api.listApplications).toHaveBeenCalledTimes(1);
  });

  // ── 6. Backoff intervals behave as configured ─────────────────────────────
  it("progresses through backoff intervals (4s -> 8s -> 12s) when unchanged, and resets on progress", async () => {
    const candidate = makeCanonicalCandidate({ processingStatus: "queued" });
    const onUpdate = vi.fn();

    // Return identical candidate initially (no changes)
    vi.mocked(api.listApplications).mockResolvedValue([candidate.raw]);

    const { result } = renderHook(() =>
      useCandidateStatusPolling({
        goalId: "goal-1",
        candidates: [candidate],
        onUpdateCandidates: onUpdate,
        initialIntervalMs: 4000,
        backoffIntervalsMs: [4000, 8000, 12000],
      })
    );

    expect(result.current.currentIntervalMs).toBe(4000);

    // 1st tick at 4s: no changes detected -> backs off to 8s
    await act(async () => {
      vi.advanceTimersByTime(4000);
    });
    expect(api.listApplications).toHaveBeenCalledTimes(1);
    expect(result.current.currentIntervalMs).toBe(8000);

    // 2nd tick at 8s: no changes detected -> backs off to 12s
    await act(async () => {
      vi.advanceTimersByTime(8000);
    });
    expect(api.listApplications).toHaveBeenCalledTimes(2);
    expect(result.current.currentIntervalMs).toBe(12000);

    // 3rd tick: progress occurs (e.g. status changes to running)
    vi.mocked(api.listApplications).mockResolvedValueOnce([
      {
        ...candidate.raw,
        processing_status: "running",
        stage: "understanding",
      },
    ]);

    await act(async () => {
      vi.advanceTimersByTime(12000);
    });
    expect(api.listApplications).toHaveBeenCalledTimes(3);
    // On progress, backoff resets back to initialIntervalMs (4000)
    expect(result.current.currentIntervalMs).toBe(4000);
  });

  // ── 7. Overlapping requests are prevented ─────────────────────────────────
  it("prevents overlapping fetch requests while a previous request is in-flight", async () => {
    const candidate = makeCanonicalCandidate({ processingStatus: "running" });
    const onUpdate = vi.fn();

    let resolveFetch: (val: any) => void;
    const slowPromise = new Promise((resolve) => {
      resolveFetch = resolve;
    });
    vi.mocked(api.listApplications).mockReturnValue(slowPromise as any);

    const { result } = renderHook(() =>
      useCandidateStatusPolling({
        goalId: "goal-1",
        candidates: [candidate],
        onUpdateCandidates: onUpdate,
        initialIntervalMs: 4000,
      })
    );

    // Trigger first fetch
    act(() => {
      vi.advanceTimersByTime(4000);
    });
    expect(api.listApplications).toHaveBeenCalledTimes(1);

    // Trigger manual refresh while fetch is still in flight
    act(() => {
      result.current.refresh();
    });
    // Overlapping request was prevented
    expect(api.listApplications).toHaveBeenCalledTimes(1);

    // Clean up promise
    await act(async () => {
      resolveFetch!([candidate.raw]);
    });
  });

  // ── 8. Component unmounting clears timers and prevents stale updates ──────
  it("clears timers and aborts in-flight request on unmount", async () => {
    const candidate = makeCanonicalCandidate({ processingStatus: "queued" });
    const onUpdate = vi.fn();

    vi.mocked(api.listApplications).mockImplementation(
      () => new Promise((resolve) => setTimeout(() => resolve([candidate.raw]), 5000))
    );

    const { unmount } = renderHook(() =>
      useCandidateStatusPolling({
        goalId: "goal-1",
        candidates: [candidate],
        onUpdateCandidates: onUpdate,
        initialIntervalMs: 4000,
      })
    );

    // Unmount before timer fires
    unmount();

    await act(async () => {
      vi.advanceTimersByTime(10000);
    });

    expect(onUpdate).not.toHaveBeenCalled();
  });

  // ── 9. Transient network failures do not create aggressive request loops ──
  it("safely backs off on transient network failure without rapid loops", async () => {
    const candidate = makeCanonicalCandidate({ processingStatus: "running" });
    const onUpdate = vi.fn();
    const onError = vi.fn();

    vi.mocked(api.listApplications).mockRejectedValue(new Error("503 Service Unavailable"));

    const { result } = renderHook(() =>
      useCandidateStatusPolling({
        goalId: "goal-1",
        candidates: [candidate],
        onUpdateCandidates: onUpdate,
        onPollError: onError,
        initialIntervalMs: 4000,
        backoffIntervalsMs: [4000, 8000, 12000],
      })
    );

    await act(async () => {
      vi.advanceTimersByTime(4000);
    });

    expect(onError).toHaveBeenCalledTimes(1);
    // Interval backed off to 8000ms instead of aggressively looping at 0s
    expect(result.current.currentIntervalMs).toBe(8000);
  });

  // ── 10. Candidate rows update without losing filters or selection ─────────
  it("merges candidate rows without mutating unchanged object references", () => {
    const cand1 = makeCanonicalCandidate({ id: "cand-1", processingStatus: "running" });
    const cand2 = makeCanonicalCandidate({ id: "cand-2", processingStatus: "completed" });
    const currentList = [cand1, cand2];

    // Simulate API update where only cand-1 transitioned to completed
    const updatedCand1Raw = {
      ...cand1.raw,
      processing_status: "completed",
      judgment: "Strongly Recommended",
      lane: "1",
    };
    const freshApps = [
      toCanonical(updatedCand1Raw as any),
      toCanonical(cand2.raw as any),
    ];

    const { updated, hasChanges } = mergeCandidateLists(currentList, freshApps);

    expect(hasChanges).toBe(true);
    expect(updated).toHaveLength(2);
    // cand-1 was updated
    expect(updated[0].processingStatus).toBe("completed");
    // cand-2 was unchanged and retains exact reference identity
    expect(updated[1]).toBe(cand2);
  });

  // ── 11. Evaluation badges only appear when persisted evaluation exists ───
  it("displays pending status when evaluation is in-flight and criteria chips once persisted", () => {
    const inFlightCandidate = makeCanonicalCandidate({
      processingStatus: "running",
      criteria: [],
    });

    const evaluatedCandidate = makeCanonicalCandidate({
      id: "app-evaluated",
      processingStatus: "completed",
      judgment: "Strongly Recommended",
      lane: "1",
      criteria: [
        {
          characteristic_id: "char-1",
          name: "PostgreSQL Architecture",
          assessment: "Strong evidence",
          is_core: true,
        },
      ],
    });

    const mockGoal: api.HiringGoalOut = {
      id: "goal-1",
      title: "Backend Lead",
      description_raw: "PostgreSQL engineer",
      status: "published",
      target_hires: 1,
      intent_version: 1,
      requirements_version: 1,
      policy_version: 1,
    };

    render(
      <CandidatesTab
        goal={mockGoal}
        candidates={[inFlightCandidate, evaluatedCandidate]}
        onSelectCandidate={vi.fn()}
        onRefreshCandidates={vi.fn().mockResolvedValue(undefined)}
      />
    );

    // In-flight candidate shows "Reading…" instead of evaluated chips
    expect(screen.getByText("Reading…")).toBeDefined();

    // Evaluated candidate: must-haves in words; each requirement on focus or hover
    const words = screen.getByText("Meets 1 of 1");
    expect(screen.queryByText("PostgreSQL Architecture")).toBeNull();
    fireEvent.focus(words);
    expect(screen.getByRole("tooltip")).toHaveTextContent("PostgreSQL ArchitectureShown");
    fireEvent.blur(words);
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.mouseEnter(words);
    expect(screen.getByText("PostgreSQL Architecture")).toBeDefined();
  });

  // ── 12. Retry transitions are reflected correctly ─────────────────────────
  it("reflects retry transition when recruiter triggers retry processing", async () => {
    const failedCandidate = makeCanonicalCandidate({
      id: "failed-app-1",
      processingStatus: "failed",
      processingError: "Heartbeat lease expired",
    });

    const onRefresh = vi.fn().mockResolvedValue(undefined);
    vi.mocked(api.retryApplicationProcessing).mockResolvedValue({
      status: "queued",
      retry_count: 1,
    } as any);

    const mockGoal: api.HiringGoalOut = {
      id: "goal-1",
      title: "Backend Lead",
      description_raw: "Engineer",
      status: "published",
      target_hires: 1,
      intent_version: 1,
      requirements_version: 1,
      policy_version: 1,
    };

    render(
      <CandidatesTab
        goal={mockGoal}
        candidates={[failedCandidate]}
        onSelectCandidate={vi.fn()}
        onRefreshCandidates={onRefresh}
      />
    );

    const retryButton = screen.getByRole("button", { name: /retry/i });
    expect(retryButton).toBeDefined();

    await act(async () => {
      fireEvent.click(retryButton);
    });

    expect(api.retryApplicationProcessing).toHaveBeenCalledWith("goal-1", "failed-app-1");
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  // ── 13. Sourcing-run counters reflect authoritative backend values ────────
  it("synchronizes sourcing-run counters with authoritative backend values", async () => {
    const initialBlock: SourcingRunSummaryBlockType = {
      type: "sourcing_run_summary",
      run_id: "run-101",
      hiring_goal_id: "goal-1",
      status: "active",
      sources: ["linkedin", "github"],
      target_count: 20,
      imported_count: 2,
      completed_evaluations: 0,
      processing_count: 2,
      failed_count: 0,
      candidates: [
        {
          application_id: "app-1",
          candidate_name: "Lio Sample",
          source_platform: "github",
          stage: "understanding",
          processing_status: "running",
          has_evaluation: false,
        },
      ],
    };

    // Mock backend returning authoritative progress
    vi.mocked(api.getSourcingRun).mockResolvedValue({
      id: "run-101",
      organization_id: "org-1",
      hiring_goal_id: "goal-1",
      created_by: "user-1",
      status: "completed",
      sources: ["linkedin", "github"],
      target_count: 20,
      plan_snapshot: {},
      queries: {},
      imported_count: 2,
      evaluated_count: 2,
      completed_evaluations: 2,
      processing_count: 0,
      failed_count: 0,
      created_at: "2026-10-30T10:00:00Z",
      updated_at: "2026-10-30T10:05:00Z",
      candidate_links: [],
      candidate_details: [
        {
          id: "link-1",
          candidate_id: "c-1",
          application_id: "app-1",
          candidate_name: "Lio Sample",
          source_platform: "github",
          stage: "completed",
          stage_label: "Shortlisted",
          processing_status: "completed",
          judgment: "Strongly Recommended",
          created_at: "2026-10-30T10:00:00Z",
        },
      ],
    });

    render(<SourcingRunSummaryBlock block={initialBlock} />);

    // Initially displays 0 evaluated
    expect(screen.getAllByText("0").length).toBeGreaterThanOrEqual(1);

    // Fast-forward timer to trigger polling
    await act(async () => {
      vi.advanceTimersByTime(4000);
    });

    expect(api.getSourcingRun).toHaveBeenCalledWith("goal-1", "run-101");
    // Authoritative backend counter (2 evaluated) is reflected
    expect(screen.getAllByText("2").length).toBeGreaterThanOrEqual(1);
    // Authoritative terminal badge
    expect(screen.getByText("Finished")).toBeDefined();
  });
});
