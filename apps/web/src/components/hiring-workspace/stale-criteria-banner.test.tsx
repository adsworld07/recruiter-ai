/// <reference types="@testing-library/jest-dom" />
import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { StaleCriteriaBanner } from "./stale-criteria-banner";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({ getReEvaluationSummary: vi.fn(), startReEvaluation: vi.fn() }));

describe("StaleCriteriaBanner", () => {
  beforeEach(() => vi.clearAllMocks());

  it("is hidden when nothing is stale", async () => {
    vi.mocked(api.getReEvaluationSummary).mockResolvedValue({ current_requirements_version: 2, stale_count: 0, application_ids: [] });
    const { container } = render(<StaleCriteriaBanner hiringGoalId="g1" />);
    await waitFor(() => expect(api.getReEvaluationSummary).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("re-evaluates only when the recruiter asks", async () => {
    vi.mocked(api.getReEvaluationSummary)
      .mockResolvedValueOnce({ current_requirements_version: 2, stale_count: 3, application_ids: ["a", "b", "c"] })
      .mockResolvedValue({ current_requirements_version: 2, stale_count: 0, application_ids: [] });
    vi.mocked(api.startReEvaluation).mockResolvedValue({ queued: 2, skipped: [{ application_id: "c", reason: "no readable resume" }] });
    render(<StaleCriteriaBanner hiringGoalId="g1" />);
    expect(await screen.findByText(/3 candidates were read against an earlier version/)).toBeInTheDocument();
    expect(api.startReEvaluation).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Read 3 again" }));
    expect(await screen.findByText(/Reading 2 candidates again against what you look for now. 1 skipped/)).toBeInTheDocument();
  });
});

describe("once everyone has been read again (finding 25)", () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(() => vi.useRealTimers());
  const summary = (n: number) => ({ current_requirements_version: 2, stale_count: n, application_ids: Array(n).fill("x") });
  const start = async (skipped: number) => {
    vi.mocked(api.startReEvaluation).mockResolvedValue({ queued: 2, skipped: Array(skipped).fill({ application_id: "c", reason: "no readable resume" }) });
    const view = render(<StaleCriteriaBanner hiringGoalId="g1" />);
    fireEvent.click(await screen.findByRole("button", { name: /Read \d again/ }));
    await screen.findByText(/Reading 2 candidates again/);
    return view;
  };

  it("goes away", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.getReEvaluationSummary).mockResolvedValueOnce(summary(2)).mockResolvedValueOnce(summary(1)).mockResolvedValue(summary(0));
    const { container } = await start(0);
    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(screen.getByText(/Reading 2 candidates again/)).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(container).toBeEmptyDOMElement();
  });

  it("says who is left when some couldn't be read again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.getReEvaluationSummary).mockResolvedValueOnce(summary(3)).mockResolvedValue(summary(1));
    await start(1);
    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(screen.getByText("I've read the others again. 1 candidate wasn't: already being read, or no readable resume.")).toBeInTheDocument();
  });
});
