/**
 * The Twin speaks for itself (Twin-voice brief, 2026-12-20). Anything on screen
 * that reports what the Twin did or is doing says "I", as Home does: "I drafted
 * one screening question for Arjun", never "The Twin's screening question
 * needs your approval". Product narration that explains Recruiter AI ("Your Twin
 * reads every resume", on the empty Home and in settings) is not the Twin
 * talking, and stays.
 *
 * This reads every component, page and library file in the web app and the
 * Chrome extension, and every module of the API (whose words are stored in
 * the timeline, sent in emails, or shown word for word), drops comments and
 * docstrings, and fails on a third-person Twin line.
 */
import { readdirSync, readFileSync, statSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const WEB = path.resolve(__dirname, "..");
const EXTENSION = path.resolve(__dirname, "../../../extension/src");
const API = path.resolve(__dirname, "../../../api/src/recruiter_ai");

/** "The Twin's …", "the Twin is/can't/will/…", "Your Twin is/keeps/drafted/…": the Twin spoken of, not speaking. */
const THIRD_PERSON =
  /\bthe Twin(?:'s|&apos;s|’s|\s+(?:is|isn|was|will|can|can&apos;t|can't|cannot|couldn|could|does|doesn|has|hasn|read|reads|drafted|prepared|asks|asked|keeps|found|sees|noticed|only|reviewed|opened|identified|extracted|missed|recommends))\b|\bYour Twin\s+(?:is|has|hasn|drafted|keeps|couldn|will|found|asked|prepared|noticed)\b|\b(?:told|tell|asked|ask) the Twin\b|\bRecruiter AI (?:drafts|drafted|is reading|keeps trying|reads (?:their|it|the))\b/i;

/** Staff-only and palette pages: they name the Twin as a thing, by design. */
const ALLOWED = [
  "web:app/design-system/", // the palette page names the Twin's colours
  "web:components/admin/", // Recruiter AI staff's operations page, not the recruiter's
  // The old stored sentences themselves, kept so `readable()` can say them in the first person.
  "api:intelligence/explanation.py",
  // A tool's description for the model, never shown to anyone.
  "api:tools/base.py",
];

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    if (name === "node_modules" || name === "dist") return [];
    return statSync(full).isDirectory() ? files(full) : [full];
  });
}

/** Source without comments, keeping line numbers. */
function withoutComments(source: string): string {
  return source
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "))
    .replace(/\{\s*\/\*[\s\S]*?\*\/\s*\}/g, (m) => m.replace(/[^\n]/g, " "))
    .replace(/<!--[\s\S]*?-->/g, (m) => m.replace(/[^\n]/g, " "))
    .split("\n")
    .map((line) => line.replace(/(^|[^:"'`\\])\/\/.*$/, "$1"))
    .join("\n");
}

/** Python without comments or docstrings (any triple-quoted block), keeping line numbers. */
function pythonWithoutComments(source: string): string {
  return source
    .replace(/("""|\'\'\')[\s\S]*?\1/g, (m) => m.replace(/[^\n]/g, " "))
    .split("\n")
    .map((line) => line.replace(/(^|\s)#.*$/, "$1"))
    .join("\n");
}

export function thirdPerson(label: string, source: string, python = false): string[] {
  return (python ? pythonWithoutComments(source) : withoutComments(source))
    .split("\n")
    .map((line, i) => ({ line, i }))
    .filter(({ line }) => THIRD_PERSON.test(line))
    .map(({ line, i }) => `${label}:${i + 1}: ${line.trim().slice(0, 140)}`);
}

describe("the Twin speaks in the first person", () => {
  it("no screen in the web app or the extension speaks of the Twin in the third person", () => {
    const sources = [
      ...files(WEB).map((f) => ({ f, label: `web:${path.relative(WEB, f).split(path.sep).join("/")}` })),
      ...files(EXTENSION).map((f) => ({ f, label: `extension:${path.relative(EXTENSION, f).split(path.sep).join("/")}` })),
    ]
      .filter(({ f }) => /\.(tsx?|html)$/.test(f) && !/\.test\.tsx?$/.test(f))
      .filter(({ label }) => !ALLOWED.some((a) => label.startsWith(a)));
    const found = sources.flatMap(({ f, label }) => thirdPerson(label, readFileSync(f, "utf8")));
    expect(found).toEqual([]);
  });

  it("no line the API stores, sends or shows speaks of the Twin in the third person", () => {
    const found = files(API)
      .filter((f) => f.endsWith(".py"))
      .map((f) => ({ f, label: `api:${path.relative(API, f).split(path.sep).join("/")}` }))
      .filter(({ label }) => !ALLOWED.some((a) => label.startsWith(a)))
      .flatMap(({ f, label }) => thirdPerson(label, readFileSync(f, "utf8"), true));
    expect(found).toEqual([]);
  });

  it("reads Python: catches a stored why, leaves comments and docstrings alone", () => {
    expect(thirdPerson("x", `why="The Twin opened an investigation to resolve the uncertainty."`, true)).toHaveLength(1);
    expect(thirdPerson("x", `f" The Twin missed: {note}"`, true)).toHaveLength(1);
    expect(thirdPerson("x", `# The Twin reads the resume first`, true)).toEqual([]);
    expect(thirdPerson("x", `def f():\n    """The Twin reads it.\n    The Twin is careful."""\n    return 1`, true)).toEqual([]);
  });

  it("catches the line this brief started from, and leaves narration and comments alone", () => {
    expect(thirdPerson("x", `const a = "The Twin's screening question needs your approval.";`)).toHaveLength(1);
    expect(thirdPerson("x", `<p>Uploaded. The Twin is reading it now.</p>`)).toHaveLength(1);
    expect(thirdPerson("x", `<span>Your Twin is reading their profile.</span>`)).toHaveLength(1);
    // The Twin's own work credited to the product, or the Twin spoken to in the third person.
    expect(thirdPerson("x", `<p>Nothing yet. Recruiter AI drafts each invitation for you to approve.</p>`)).toHaveLength(1);
    expect(thirdPerson("x", `<p>What the candidate told the Twin directly.</p>`)).toHaveLength(1);
    // What Recruiter AI, the product, reads from a calendar is a data practice, not the Twin speaking.
    expect(thirdPerson("x", `<p>Recruiter AI reads only when you&apos;re busy.</p>`)).toEqual([]);
    expect(thirdPerson("x", `// The Twin's read comes first`)).toEqual([]);
    expect(thirdPerson("x", `<strong>Your Twin reads every resume</strong>`)).toEqual([]);
    expect(thirdPerson("x", `<span className="twin-label">Twin&apos;s read:</span>`)).toEqual([]);
  });
});
