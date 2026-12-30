import { describe, expect, it } from "vitest";
import { byArrival, instant, strongestFirst } from "./candidate-order";
import { needsYou } from "@/components/hiring-workspace/needs-you-panel";
import type { CanonicalCandidate } from "./canonical-state";

/**
 * Two equally strong people, read in the same millisecond, must not swap places
 * between visits (assistant-voice brief, problem 3). The last word is the server's:
 * earliest added first, then the id (next_step.in_turn).
 */
const YES = "Strong evidence";
const person = (id: string, createdAt: string, since = "2026-12-20T10:00:00.000100+00:00"): CanonicalCandidate => ({
  id, displayName: id, lane: "1", createdAt, needsAttention: true, lastActivityText: "",
  criteria: [{ name: "Python", assessment: YES, is_core: true }, { name: "PostgreSQL", assessment: YES, is_core: true }],
  nextStep: { phase: "new", phase_label: "New", who: "you", kind: "decide", label: "Meets every must-have. Shortlist?", action: "Decide", since, client_replied: false },
}) as unknown as CanonicalCandidate;

function permutations<T>(xs: T[]): T[][] {
  return xs.length <= 1 ? [xs] : xs.flatMap((x, i) => permutations([...xs.slice(0, i), ...xs.slice(i + 1)]).map((rest) => [x, ...rest]));
}

describe("one stable order for equal people", () => {
  const sameMoment = "2026-12-20T09:00:00.123456+00:00";
  const equal = [
    person("b7c1e2a0-0000-4000-8000-000000000002", sameMoment),
    person("0a1d2c3b-0000-4000-8000-000000000001", sameMoment),
    person("f00dfeed-0000-4000-8000-000000000003", "2026-12-20T09:00:00.123455+00:00"),
  ];
  // Added first (one microsecond earlier), then by id.
  const expected = ["f00dfeed-0000-4000-8000-000000000003", "0a1d2c3b-0000-4000-8000-000000000001", "b7c1e2a0-0000-4000-8000-000000000002"];

  it("the list (strongest first) gives the same order whatever order the records arrive in", () => {
    for (const arrangement of permutations(equal)) expect(strongestFirst(arrangement).map((c) => c.id)).toEqual(expected);
  });

  it("the Needs you box gives the same order whatever order the records arrive in", () => {
    for (const arrangement of permutations(equal)) expect(needsYou(arrangement).map((c) => c.id)).toEqual(expected);
  });

  it("the box and the list agree on equal people", () => {
    expect(needsYou(equal).map((c) => c.id)).toEqual(strongestFirst(equal).map((c) => c.id));
  });

  it("tells apart two moments inside one millisecond, as the server does", () => {
    expect(instant("2026-12-20T09:00:00.123455+00:00")).toBeLessThan(instant("2026-12-20T09:00:00.123456+00:00"));
    expect(instant("2026-12-20T09:00:00.123+00:00")).toBe(instant("2026-12-20T09:00:00.123000Z"));
    expect(instant("2026-12-20T14:30:00.5+05:30")).toBe(instant("2026-12-20T09:00:00.500000Z"));
    expect(instant("2026-01-01")).toBe(Date.parse("2026-01-01") * 1000);
    expect(instant(null)).toBe(0);
  });

  it("the id breaks a tie the way the server's str(uuid) comparison does", () => {
    const a = { id: "0a", createdAt: sameMoment }, b = { id: "a0", createdAt: sameMoment };
    expect(byArrival(a, b)).toBeLessThan(0);
    expect(byArrival(b, a)).toBeGreaterThan(0);
    expect(byArrival(a, a)).toBe(0);
  });

  it("never lets arrival outrank strength", () => {
    const weakerButFirst = { ...person("first", "2026-12-01T00:00:00Z"), criteria: [{ name: "Python", assessment: YES, is_core: true }, { name: "PostgreSQL", assessment: "Unknown", is_core: true }] } as CanonicalCandidate;
    const strongerButLast = person("last", "2026-12-19T00:00:00Z");
    expect(strongestFirst([weakerButFirst, strongerButLast]).map((c) => c.id)).toEqual(["last", "first"]);
    expect(needsYou([weakerButFirst, strongerButLast]).map((c) => c.id)).toEqual(["last", "first"]);
  });

  // D52 narrows D42 inside a group: people waiting for the same step are ordered as the list
  // orders them, so the box, the list and Home name the same person first. The wait no longer
  // reorders them; it still decides between different kinds of step.
  it("inside one kind of step the box follows the list, not who has waited longest", () => {
    const addedFirst = person("added-first", "2026-12-20T08:00:00Z", "2026-12-20T11:00:00Z");
    const waitedLonger = person("waited-longer", "2026-12-20T09:00:00Z", "2026-12-20T07:00:00Z");
    for (const arrangement of permutations([addedFirst, waitedLonger])) {
      expect(needsYou(arrangement).map((c) => c.id)).toEqual(["added-first", "waited-longer"]);
      expect(strongestFirst(arrangement).map((c) => c.id)).toEqual(["added-first", "waited-longer"]);
    }
  });

  it("between kinds of step the longest wait still leads", () => {
    const decideNew = person("decide-new", "2026-12-20T08:00:00Z", "2026-12-20T11:00:00Z");
    const scheduleOld = { ...person("schedule-old", "2026-12-20T09:00:00Z"), nextStep: { ...person("x", "").nextStep!, kind: "schedule", since: "2026-12-18T09:00:00Z" } } as CanonicalCandidate;
    expect(needsYou([decideNew, scheduleOld]).map((c) => c.id)).toEqual(["schedule-old", "decide-new"]);
  });
});
