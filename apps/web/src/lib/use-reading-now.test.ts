import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { useReadingNow } from "./use-reading-now";

const steps = (reading: number) => ({ as_of: "", people: [], roles: [{ hiring_goal_id: "g1", title: "R", status: "published", candidates: 6, needs_you: 0, not_told: 0, reading, phases: {} }] });

describe("useReadingNow: the role page's working line, from the same source as Home's Now: (D48, D59)", () => {
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

  it("asks GET /v1/next-steps for the role, again every 15 s while reading, and stops at zero", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const spy = vi.spyOn(api, "getNextSteps")
      .mockResolvedValueOnce(steps(3) as never)
      .mockResolvedValueOnce(steps(1) as never)
      .mockResolvedValue(steps(0) as never);
    const { result } = renderHook(() => useReadingNow("g1"));
    await waitFor(() => expect(result.current).toBe(3));
    expect(spy).toHaveBeenCalledWith("g1");
    await act(async () => { vi.advanceTimersByTime(15_000); });
    await waitFor(() => expect(result.current).toBe(1));
    await act(async () => { vi.advanceTimersByTime(15_000); });
    await waitFor(() => expect(result.current).toBe(0));
    const calls = spy.mock.calls.length;
    // Nothing being read: no more asking.
    await act(async () => { vi.advanceTimersByTime(60_000); });
    expect(spy.mock.calls.length).toBe(calls);
  });

  it("asks again when nudged (an upload), even while idle", async () => {
    const spy = vi.spyOn(api, "getNextSteps").mockResolvedValueOnce(steps(0) as never).mockResolvedValue(steps(2) as never);
    const { result, rerender } = renderHook(({ n }) => useReadingNow("g1", n), { initialProps: { n: "6:0" } });
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(1));
    expect(result.current).toBe(0);
    rerender({ n: "8:2" });
    await waitFor(() => expect(result.current).toBe(2));
  });
});
