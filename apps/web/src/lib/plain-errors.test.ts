import { afterEach, describe, expect, it, vi } from "vitest";
import { apiFetch, ApiError, request } from "./api";
import { SESSION_ENDED_EVENT, plainMessage, safeNext } from "./plain-errors";

afterEach(() => vi.restoreAllMocks());

const respond = (status: number, body: unknown = {}) =>
  vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));

describe("plain failure messages", () => {
  it("keeps the server's own words when it gave any", () => {
    expect(plainMessage("/v1/x", 409, "This role is closed.")).toBe("This role is closed.");
  });

  it("never shows a status code or a bare server error", () => {
    for (const [status, text] of [[500, "Request failed (500)"], [502, ""], [503, "Internal Server Error"], [500, "An internal error occurred."], [400, "Upload failed (400)"]] as const) {
      const msg = plainMessage("/v1/x", status, text);
      expect(msg).not.toMatch(/\d{3}|internal (server )?error|request failed/i);
    }
  });

  it("an ended session is announced once, and the message says the page is kept", async () => {
    global.fetch = respond(401, { detail: "Not authenticated" });
    const heard = vi.fn();
    window.addEventListener(SESSION_ENDED_EVENT, heard);
    const err = await request("/v1/hiring-goals").catch((e) => e);
    window.removeEventListener(SESSION_ENDED_EVENT, heard);
    expect(heard).toHaveBeenCalledTimes(1);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(401);
    expect(err.message).not.toMatch(/not authenticated/i);
    expect(err.message).toMatch(/signed out/);
  });

  it("a wrong password is not an ended session", async () => {
    global.fetch = respond(401, { error: { message: "That email and password don't match." } });
    const heard = vi.fn();
    window.addEventListener(SESSION_ENDED_EVENT, heard);
    const err = await request("/v1/auth/login", { method: "POST" }).catch((e) => e);
    window.removeEventListener(SESSION_ENDED_EVENT, heard);
    expect(heard).not.toHaveBeenCalled();
    expect(err.message).toBe("That email and password don't match.");
  });

  it("a caller's own abort is passed through untouched", async () => {
    global.fetch = vi.fn().mockRejectedValue(new DOMException("aborted", "AbortError"));
    await expect(apiFetch("/v1/x")).rejects.toMatchObject({ name: "AbortError" });
  });
});

describe("where to go after signing in", () => {
  it("returns only to a page on this site", () => {
    expect(safeNext("/goals/abc?candidate=1")).toBe("/goals/abc?candidate=1");
    expect(safeNext("//evil.example.com")).toBeNull();
    expect(safeNext("https://evil.example.com")).toBeNull();
    expect(safeNext("/\\\\evil.example.com")).toBeNull();
    expect(safeNext("/login")).toBeNull();
    expect(safeNext(null)).toBeNull();
  });
});
