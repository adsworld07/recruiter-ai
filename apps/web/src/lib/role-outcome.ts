import type { HiringGoalOut } from "./api";

/** How a closed role ended, in a few words; null while it is open (B-02). */
export function roleOutcome(goal: Pick<HiringGoalOut, "status" | "close_outcome" | "hired">): string | null {
  if (goal.status !== "closed" && goal.status !== "achieved") return null;
  if (goal.close_outcome === "stopped") return "Stopped";
  if (goal.close_outcome !== "filled") return "Closed";
  const names = (goal.hired ?? []).map((h) => h.name);
  if (names.length === 0) return "Filled";
  if (names.length === 1) return `Filled: ${names[0]}`;
  if (names.length === 2) return `Filled: ${names[0]} and ${names[1]}`;
  return `Filled: ${names[0]} and ${names.length - 1} others`;
}
