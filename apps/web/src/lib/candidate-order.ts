import type { CanonicalCandidate } from "./canonical-state";

/** How many must-haves the resume shows. Null before anyone has read it. */
export function mustHaves(c: Pick<CanonicalCandidate, "criteria">): { shown: number; total: number } | null {
  const must = (c.criteria ?? []).filter((r) => r.is_core);
  return must.length ? { shown: must.filter((r) => r.assessment === "Strong evidence").length, total: must.length } : null;
}

const LANES: Record<string, number> = { "1": 0, "4": 1, "2": 2, "5": 3 };
const UNREAD = 1, RULED_OUT = 2;

/** The same people in the order already on screen; anyone new goes last. */
export function inOrder<T extends { id: string }>(people: T[], ids: string[]): T[] {
  const place = new Map(ids.map((id, i) => [id, i]));
  return [...people].sort((a, b) => (place.get(a.id) ?? ids.length) - (place.get(b.id) ?? ids.length));
}

/**
 * An order, not a score (B-05), and the same one the assistant uses in chat
 * (assistant/search_room/ranking.py): people the evidence rules out come last, then
 * whoever has the fewest must-haves missing, then the assistant's view, then related
 * experience, then who was added first, then the id. Someone with every must-have is never
 * below someone with none. Nice-to-haves never make up for a must-have.
 */
export function strongestFirst(people: CanonicalCandidate[]): CanonicalCandidate[] {
  return people
    .map((c) => ({ c, k: strengthKey(c) }))
    .sort((a, b) => compareKeys(a.k, b.k) || byArrival(a.c, b.c))
    .map(({ c }) => c);
}

/**
 * A moment in microseconds, as the server stores it. `Date.parse` keeps only
 * milliseconds, and a bulk upload adds several people inside one millisecond:
 * the server would tell them apart and this page would not.
 */
export function instant(iso: string | null | undefined): number {
  if (!iso) return 0;
  const m = iso.match(/^(.*T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(.*)$/);
  if (!m) return (Date.parse(iso) || 0) * 1000;
  const seconds = Date.parse(m[1] + (m[3] || "Z"));
  if (Number.isNaN(seconds)) return 0;
  return seconds * 1000 + Number((m[2] ?? "").padEnd(6, "0").slice(0, 6));
}

/**
 * The last word between two people who are otherwise equal, the same as the
 * server's (`next_step.in_turn`): whoever was added first, then the id. Without
 * it, two equally strong people read in the same moment could swap places
 * between visits.
 */
export function byArrival(a: { id: string; createdAt: string }, b: { id: string; createdAt: string }): number {
  return instant(a.createdAt) - instant(b.createdAt) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/** How strong someone is, without the arrival tie-break: equal keys are equally strong. */
export function strengthKey(c: CanonicalCandidate): number[] {
  const must = (c.criteria ?? []).filter((r) => r.is_core);
  return [
    c.lane === "3" ? RULED_OUT : c.lane ? 0 : UNREAD,
    must.filter((r) => r.assessment !== "Strong evidence").length,
    c.lane ? LANES[c.lane] ?? 0 : 0,
    -must.filter((r) => r.assessment === "Related evidence").length,
  ];
}

export function compareKeys(a: number[], b: number[]): number {
  return a.map((v, i) => v - b[i]).find((d) => d !== 0) ?? 0;
}
