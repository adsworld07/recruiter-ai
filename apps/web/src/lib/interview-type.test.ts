import { describe, it, expect } from "vitest";
import { interviewName } from "./interview-type";

describe("interviewName", () => {
  it("adds 'interview' to a bare type", () => {
    expect(interviewName("Technical")).toBe("Technical interview");
    expect(interviewName("Hiring manager")).toBe("Hiring manager interview");
  });
  it("never doubles it, and leaves screens and calls alone", () => {
    expect(interviewName("Technical interview")).toBe("Technical interview");
    expect(interviewName("Phone screen")).toBe("Phone screen");
    expect(interviewName("Intro call")).toBe("Intro call");
  });
  it("falls back to 'Interview'", () => {
    expect(interviewName("")).toBe("Interview");
    expect(interviewName(null)).toBe("Interview");
  });
});
