import { describe, expect, it, vi } from "vitest";
import { newestOnly } from "./newest";

/** Recruiter run 34/105: after approving six emails the list went back to
 * "drafted but not sent", because an answer asked for earlier arrived last. */
describe("newestOnly", () => {
  const deferred = <T,>() => {
    let done!: (v: T) => void;
    return { promise: new Promise<T>((r) => { done = r; }), done };
  };

  it("an answer asked for earlier never replaces a newer one", async () => {
    const before = deferred<string>();
    const after = deferred<string>();
    const show = vi.fn();
    const load = newestOnly<string>();
    const a = load(() => before.promise, show);
    const b = load(() => after.promise, show);
    after.done("sent");
    await b;
    before.done("drafted");
    await a;
    expect(show.mock.calls).toEqual([["sent"]]);
  });

  it("answers in order are each shown, and an error reaches the caller unless something newer was asked", async () => {
    const show = vi.fn();
    const load = newestOnly<string>();
    await load(async () => "one", show);
    await load(async () => "two", show);
    expect(show.mock.calls).toEqual([["one"], ["two"]]);
    await expect(load(async () => { throw new Error("down"); }, show)).rejects.toThrow("down");
    const slow = deferred<string>();
    const old = load(() => slow.promise.then(() => { throw new Error("late"); }), show);
    await load(async () => "three", show);
    slow.done("");
    await expect(old).resolves.toBeUndefined();
  });
});
