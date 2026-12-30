import type * as api from "./api";

/**
 * Must-haves in words, for the list: "Meets 4 of 4", "Shows 2 of 4", "None shown yet".
 *
 * A count of requirements, never a score: it is written as words in neutral
 * plain text, not as a coloured "4/4". Only what the resume shows is counted; what is
 * not shown yet is unknown, never "failed" (unknown is not rejection).
 */
export function mustHaveWords(criteria: api.CriterionAssessmentOut[] | null | undefined): string | null {
  const core = (criteria ?? []).filter((c) => c.is_core);
  if (core.length === 0) return null;
  const shown = core.filter((c) => c.assessment === "Strong evidence").length;
  if (shown === core.length) return `Meets ${shown} of ${core.length}`;
  if (shown === 0) return "None shown yet";
  return `Shows ${shown} of ${core.length}`;
}

/** One requirement's state, in the words the candidate panel uses. */
export function requirementWord(assessment: string): string {
  if (assessment === "Strong evidence") return "Shown";
  if (assessment === "Related evidence") return "Partly shown";
  return "Not shown yet";
}
