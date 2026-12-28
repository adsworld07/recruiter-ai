import { describe, it, expect, vi, afterEach } from "vitest";
import { batchFiles, uploadResumesBulk, BULK_BATCH_BYTES, MAX_RESUME_BYTES } from "./api";

const MB = 1024 * 1024;
function file(name: string, bytes: number): File {
  const f = new File(["x"], name, { type: "application/pdf" });
  Object.defineProperty(f, "size", { value: bytes });
  return f;
}

describe("bulk resume upload (recruiter simulation: >10 MB drops failed with a 500)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("keeps every batch under the proxy's buffer and preserves order", () => {
    const files = Array.from({ length: 12 }, (_, i) => file(`cv${i}.pdf`, 1.5 * MB));
    const batches = batchFiles(files);
    expect(batches.flat().map((f) => f.name)).toEqual(files.map((f) => f.name));
    for (const b of batches) expect(b.reduce((n, f) => n + f.size, 0)).toBeLessThanOrEqual(BULK_BATCH_BYTES);
    expect(batches.length).toBe(3);
  });

  it("never puts more than 200 files in one request, however small they are (F16)", () => {
    // The API refuses more than 200 (apps/api infra/uploads.py MAX_BULK_FILES).
    const files = Array.from({ length: 450 }, (_, i) => file(`cv${i}.pdf`, 1024));
    const batches = batchFiles(files);
    expect(batches.map((b) => b.length)).toEqual([200, 200, 50]);
    expect(batches.flat().map((f) => f.name)).toEqual(files.map((f) => f.name));
  });

  it("sends a single large resume on its own", () => {
    const batches = batchFiles([file("a.pdf", 1 * MB), file("big.pdf", 9 * MB), file("b.pdf", 1 * MB)]);
    expect(batches.map((b) => b.map((f) => f.name))).toEqual([["a.pdf"], ["big.pdf"], ["b.pdf"]]);
  });

  it("refuses an oversized file locally and uploads the rest in batches", async () => {
    const calls: number[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        const n = (init.body as FormData).getAll("files").length;
        calls.push(n);
        return new Response(JSON.stringify({ job_ids: Array.from({ length: n }, (_, i) => `j${calls.length}-${i}`), rejected: [] }), { status: 201 });
      }),
    );
    const progress: Array<[number, number]> = [];
    const files = [file("huge.pdf", MAX_RESUME_BYTES + 1), ...Array.from({ length: 10 }, (_, i) => file(`cv${i}.pdf`, 2 * MB))];
    const result = await uploadResumesBulk("g1", files, (s, t) => progress.push([s, t]));
    expect(result.job_ids).toHaveLength(10);
    expect(result.rejected).toEqual([{ filename: "huge.pdf", code: "file_too_large", message: "Resume must be 10 MB or smaller." }]);
    expect(calls.reduce((a, b) => a + b, 0)).toBe(10);
    expect(calls.length).toBeGreaterThan(1);
    expect(progress.at(-1)).toEqual([10, 10]);
  });

  it("passes on the files that were already on the role", async () => {
    vi.stubGlobal("fetch", vi.fn(async () =>
      new Response(JSON.stringify({ job_ids: [], rejected: [], duplicates: [{ filename: "cv0.pdf", candidate_name: "Rahul" }] }), { status: 201 })));
    const result = await uploadResumesBulk("g1", [file("cv0.pdf", 10)]);
    expect(result.duplicates).toEqual([{ filename: "cv0.pdf", candidate_name: "Rahul" }]);
  });

  it("keeps the batches already accepted when a later batch fails", async () => {
    let n = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        n += 1;
        return n === 1
          ? new Response(JSON.stringify({ job_ids: ["a", "b", "c", "d"], rejected: [] }), { status: 201 })
          : new Response(JSON.stringify({ error: { message: "Service busy" } }), { status: 503 });
      }),
    );
    const files = Array.from({ length: 8 }, (_, i) => file(`cv${i}.pdf`, 2 * MB));
    const result = await uploadResumesBulk("g1", files);
    expect(result.job_ids).toEqual(["a", "b", "c", "d"]);
    expect(result.rejected?.map((r) => r.filename)).toEqual(["cv4.pdf", "cv5.pdf", "cv6.pdf", "cv7.pdf"]);
    expect(result.rejected?.[0].message).toBe("Service busy");
  });
});
