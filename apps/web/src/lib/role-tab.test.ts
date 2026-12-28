import { describe, expect, it } from "vitest";
import { landingTab } from "./role-tab";

describe("the tab a role opens on", () => {
  it("opens on the candidates by default", () => {
    expect(landingTab(null, null)).toBe("candidates");
    expect(landingTab("candidates", null)).toBe("candidates");
  });
  it("keeps the Twin one link away", () => {
    expect(landingTab("twin", null)).toBe("twin");
  });
  it("shows a deep-linked candidate over the list", () => {
    expect(landingTab("twin", "a1")).toBe("candidates");
    expect(landingTab(null, "a1")).toBe("candidates");
  });
});
