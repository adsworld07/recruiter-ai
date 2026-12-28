import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { generateIdealCandidateDraft, ApiError } from "./api";

describe("API Client Timeout & Error Handling", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    vi.useRealTimers();
  });

  it("handles successful ideal candidate draft generation", async () => {
    const mockData = {
      id: "ic-123",
      version: 1,
      status: "draft",
      narrative: "Great backend engineer",
      characteristics: [],
    };

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => mockData,
    } as any);

    const result = await generateIdealCandidateDraft("goal-abc");
    expect(result).toEqual(mockData);
    expect(global.fetch).toHaveBeenCalledWith(
      "/api/v1/hiring-goals/goal-abc/ideal-candidate/draft",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
      })
    );
  });

  it("throws ApiError with CLIENT_TIMEOUT when fetch throws TimeoutError", async () => {
    global.fetch = vi.fn().mockRejectedValue(new DOMException("The request timed out.", "TimeoutError"));

    await expect(generateIdealCandidateDraft("goal-timeout-test")).rejects.toMatchObject({
      name: "ApiError",
      status: 408,
      code: "CLIENT_TIMEOUT",
      isTimeout: true,
      message: "That took too long, so I stopped waiting. Nothing you entered has been lost; try again.",
    });
  });

  it("distinguishes backend server 500 error from client timeout", async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => ({
        error: { message: "Internal Bedrock model error", code: "INTERNAL_ERROR" },
      }),
    } as any);

    await expect(generateIdealCandidateDraft("goal-err")).rejects.toMatchObject({
      name: "ApiError",
      status: 500,
      code: "INTERNAL_ERROR",
      isTimeout: false,
      message: "Internal Bedrock model error",
    });
  });

  it("says in plain words that the network dropped, never \"Failed to fetch\"", async () => {
    global.fetch = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));

    const err = await generateIdealCandidateDraft("goal-net-err").catch((e) => e);
    expect(err).toMatchObject({ name: "ApiError", status: 0, isTimeout: false, code: "NETWORK_ERROR" });
    expect(err.message).toMatch(/can't be reached/);
    expect(err.message).toMatch(/nothing you entered has been lost/);
    expect(err.message).not.toMatch(/fetch/i);
  });
});
