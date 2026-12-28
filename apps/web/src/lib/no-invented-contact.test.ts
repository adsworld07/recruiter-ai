import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { toCanonical } from "./canonical-state";

describe("the UI never invents contact or contact state", () => {
  it("never fabricates an email address for a candidate without one", () => {
    const src = readFileSync(join(__dirname, "../components/candidate-workspace.tsx"), "utf8");
    expect(src).not.toMatch(/@example\.com/);
  });

  it("a lane-2 candidate with no server status is not shown as awaiting a reply", () => {
    const c = toCanonical({
      application_id: "a1",
      candidate_id: "c1",
      name: "Sam",
      lane: "2",
      investigation_status: null,
    } as never);
    expect(c.investigationStatus).toBe("not_started");
  });
});

describe("no dead decision controls", () => {
  it("the candidate panel has no Archive/Shortlist buttons without handlers", () => {
    const src = readFileSync(join(__dirname, "../components/candidate-workspace.tsx"), "utf8");
    expect(src).not.toMatch(/cw-fab-btn/);
  });
});
