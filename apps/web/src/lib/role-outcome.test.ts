import { describe, expect, it } from "vitest";
import type { HiringGoalOut } from "./api";
import { roleOutcome } from "./role-outcome";

const goal = (over: Partial<HiringGoalOut>) => ({ status: "closed", ...over }) as HiringGoalOut;
const hired = (...names: string[]) => names.map((name, i) => ({ application_id: String(i), name }));

describe("roleOutcome (B-02)", () => {
  it.each([
    [goal({ close_outcome: "filled", hired: hired("Asha Rao") }), "Filled: Asha Rao"],
    [goal({ close_outcome: "filled", hired: hired("Asha", "Ben") }), "Filled: Asha and Ben"],
    [goal({ close_outcome: "filled", hired: hired("Asha", "Ben", "Chen") }), "Filled: Asha and 2 others"],
    [goal({ close_outcome: "filled", hired: [] }), "Filled"],
    [goal({ close_outcome: "stopped", close_reason: "Budget cut" }), "Stopped"],
    [goal({}), "Closed"],
  ])("reads as it ended", (g, label) => expect(roleOutcome(g)).toBe(label));
  it("says nothing about an open role", () => expect(roleOutcome(goal({ status: "published" }))).toBeNull());
});
