import { describe, it, expect } from "vitest";
import { jobLabel, previewText } from "./job-labels";

describe("candidate-facing job labels", () => {
  it("never shows a stored code to a candidate", () => {
    expect(jobLabel("full_time")).toBe("Full-time");
    expect(jobLabel("hybrid")).toBe("Hybrid");
    expect(jobLabel("on_site")).toBe("On-site");
    expect(jobLabel("night_shift")).toBe("Night shift");
    expect(jobLabel(null)).toBe("");
  });

  it("makes a plain, bounded preview for shared links", () => {
    const text = previewText("## About\n• Build payment services\n• Design **PostgreSQL** schemas", 40);
    expect(text).not.toMatch(/[#•*]/);
    expect(text.length).toBeLessThanOrEqual(40);
    expect(text.endsWith("…")).toBe(true);
  });
});
