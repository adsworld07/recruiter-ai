import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useTakingLong } from "./use-taking-long";

afterEach(() => vi.useRealTimers());

describe("useTakingLong", () => {
  it("turns true only after the wait passes, and resets when the work ends", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ on }) => useTakingLong(on, 1000), { initialProps: { on: true } });
    expect(result.current).toBe(false);
    act(() => { vi.advanceTimersByTime(999); });
    expect(result.current).toBe(false);
    act(() => { vi.advanceTimersByTime(1); });
    expect(result.current).toBe(true);
    rerender({ on: false });
    expect(result.current).toBe(false);
  });
});
