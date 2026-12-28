import { describe, expect, it } from "vitest";
import { mustHaveWords, requirementWord } from "./must-haves";

const c = (assessment: string, is_core = true) => ({ name: assessment, assessment, is_core });

describe("must-haves in words, never a score (problem 3)", () => {
  it("says how many must-haves the resume shows", () => {
    expect(mustHaveWords([c("Strong evidence"), c("Strong evidence"), c("Strong evidence"), c("Strong evidence")])).toBe("Meets 4 of 4");
    expect(mustHaveWords([c("Strong evidence"), c("Unknown"), c("Related evidence"), c("Strong evidence")])).toBe("Shows 2 of 4");
    expect(mustHaveWords([c("Unknown"), c("Related evidence")])).toBe("None shown yet");
  });

  it("counts must-haves only; a nice-to-have never changes it", () => {
    expect(mustHaveWords([c("Strong evidence"), c("Unknown", false)])).toBe("Meets 1 of 1");
    expect(mustHaveWords([c("Strong evidence", false)])).toBeNull();
    expect(mustHaveWords([])).toBeNull();
  });

  it("is words, with no fraction or number out of a hundred", () => {
    for (const w of [mustHaveWords([c("Strong evidence"), c("Unknown")]), mustHaveWords([c("Strong evidence")])]) {
      expect(w).not.toMatch(/\d+\s*\/\s*\d+|%|score/i);
    }
  });

  it("names each requirement's state the way the candidate panel does", () => {
    expect(requirementWord("Strong evidence")).toBe("Shown");
    expect(requirementWord("Related evidence")).toBe("Partly shown");
    expect(requirementWord("Unknown")).toBe("Not shown yet");
  });
});
