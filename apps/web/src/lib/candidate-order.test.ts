import { describe, expect, it } from "vitest";
import { mustHaves, strongestFirst } from "./candidate-order";
import type { CanonicalCandidate } from "./canonical-state";

const c = (id: string, lane: CanonicalCandidate["lane"], assessments: string[], createdAt = "2026-01-01"): CanonicalCandidate => ({
  id, lane, createdAt, criteria: assessments.map((assessment, i) => ({ name: `m${i}`, assessment, is_core: true })),
}) as unknown as CanonicalCandidate;
const YES = "Strong evidence", NO = "Unknown", NEAR = "Related evidence";

describe("strongest first", () => {
  it("orders by how many must-haves are still missing, then by the assistant's view; ruled out comes last", () => {
    const people = [
      c("not-match", "3", [YES, YES]), c("unread", null, []), c("question", "2", [YES, YES]),
      c("strong", "1", [YES, YES]), c("review-1-missing", "4", [YES, NO]), c("review-full", "4", [YES, YES]),
    ];
    expect(strongestFirst(people).map((p) => p.id)).toEqual(
      ["strong", "review-full", "question", "review-1-missing", "unread", "not-match"]);
  });

  it("four of four never sits below none of four, whatever the assistant's view (simulation, problem 3)", () => {
    for (const lane of ["1", "2", "4", "5"] as const) {
      for (const other of ["2", "4", "5", "3"] as const) {
        const people = [c("none", other, [NO, NO, NO, NO]), c("all", lane, [YES, YES, YES, YES], "2026-05-01")];
        expect(strongestFirst(people).map((p) => p.id), `${lane} against ${other}`).toEqual(["all", "none"]);
      }
    }
  });

  it("a nice-to-have never makes up for a missing must-have", () => {
    const extras = c("extras", "4", [YES, NO]);
    extras.criteria!.push(...Array.from({ length: 9 }, (_, i) => ({ name: `n${i}`, assessment: YES, is_core: false })));
    expect(strongestFirst([extras, c("complete", "4", [YES, YES])])[0].id).toBe("complete");
  });

  it("related evidence separates two people who miss the same number; then the earliest applicant comes first", () => {
    const people = [c("late", "4", [YES, NO], "2026-03-01"), c("early", "4", [YES, NO], "2026-02-01"), c("near", "4", [YES, NEAR], "2026-04-01")];
    expect(strongestFirst(people).map((p) => p.id)).toEqual(["near", "early", "late"]);
  });

  it("counts only must-haves", () => {
    expect(mustHaves(c("x", "1", [YES, NO, NEAR]))).toEqual({ shown: 1, total: 3 });
    expect(mustHaves(c("x", "1", []))).toBeNull();
  });
});
