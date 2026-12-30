import { describe, expect, it } from "vitest";
import { landingTab } from "./role-tab";

describe("the tab a role opens on", () => {
  it("opens on the candidates by default", () => {
    expect(landingTab(null, null)).toBe("candidates");
    expect(landingTab("candidates", null)).toBe("candidates");
  });
  it("keeps the assistant one link away", () => {
    expect(landingTab("assistant", null)).toBe("assistant");
    // Links made before the tab was renamed still open it.
    expect(landingTab("twin", null)).toBe("assistant");
  });
  it("shows a deep-linked candidate over the list", () => {
    expect(landingTab("assistant", "a1")).toBe("candidates");
    expect(landingTab("twin", "a1")).toBe("candidates");
    expect(landingTab(null, "a1")).toBe("candidates");
  });
});
