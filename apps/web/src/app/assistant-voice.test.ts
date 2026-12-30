/**
 * The assistant speaks for itself (assistant-voice brief, 2026-12-20). Anything on screen
 * that reports what the assistant did or is doing says "I", as Home does: "I drafted
 * one screening question for Arjun", never "The assistant's screening question
 * needs your approval". Product narration that explains Recruiter AI ("The assistant
 * reads every resume", on the empty Home and in settings) is not the assistant
 * talking, and stays.
 *
 * This reads every component, page and library file in the web app and the
 * Chrome extension, and every module of the API (whose words are stored in
 * the timeline, sent in emails, or shown word for word), drops comments and
 * docstrings, and fails on a third-person Assistant line.
 */
import { readdirSync, readFileSync, statSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const WEB = path.resolve(__dirname, "..");
const EXTENSION = path.resolve(__dirname, "../../../extension/src");
const API = path.resolve(__dirname, "../../../api/src/recruiter_ai");

/**
 * "The assistant's …", "the assistant is/can't/will/drafted/…": one piece of its work, told by someone else.
 * What it does as a rule ("The assistant reads each application", "can be wrong") explains the product, and
 * "Ask the assistant" is a button's name; neither is a report, so neither is caught. The API's stored and
 * sent sentences explain nothing, so there even those are (REPORTED).
 */
const THIRD_PERSON =
  /\bthe Assistant(?:'s|&apos;s|’s|\s+(?:is|isn|was|will|can&apos;t|can't|cannot|couldn|could|doesn|has|hasn|read|drafted|prepared|asked|keeps|found|sees|noticed|only|reviewed|opened|identified|extracted|missed|recommends))\b|\bYour Assistant\s+(?:is|has|hasn|drafted|keeps|couldn|will|found|asked|prepared|noticed)\b|\b(?:told|asked) the assistant\b|\bRecruiter AI (?:drafts|drafted|is reading|keeps trying|reads (?:their|it|the))\b/i;

const REPORTED = new RegExp(`${THIRD_PERSON.source}|\\bthe assistant\\s+(?:can|does|reads|asks)\\b|\\b(?:tell|ask) the assistant\\b`, "i");

/** Staff-only and palette pages: they name the assistant as a thing, by design. */
const ALLOWED = [
  "web:app/design-system/", // the palette page names the assistant's colours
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
    .filter(({ line }) => (python ? REPORTED : THIRD_PERSON).test(line))
    .map(({ line, i }) => `${label}:${i + 1}: ${line.trim().slice(0, 140)}`);
}

describe("the assistant speaks in the first person", () => {
  it("no screen in the web app or the extension speaks of the assistant in the third person", () => {
    const sources = [
      ...files(WEB).map((f) => ({ f, label: `web:${path.relative(WEB, f).split(path.sep).join("/")}` })),
      ...files(EXTENSION).map((f) => ({ f, label: `extension:${path.relative(EXTENSION, f).split(path.sep).join("/")}` })),
    ]
      .filter(({ f }) => /\.(tsx?|html)$/.test(f) && !/\.test\.tsx?$/.test(f))
      .filter(({ label }) => !ALLOWED.some((a) => label.startsWith(a)));
    const found = sources.flatMap(({ f, label }) => thirdPerson(label, readFileSync(f, "utf8")));
    expect(found).toEqual([]);
  });

  it("no line the API stores, sends or shows speaks of the assistant in the third person", () => {
    const found = files(API)
      .filter((f) => f.endsWith(".py"))
      .map((f) => ({ f, label: `api:${path.relative(API, f).split(path.sep).join("/")}` }))
      .filter(({ label }) => !ALLOWED.some((a) => label.startsWith(a)))
      .flatMap(({ f, label }) => thirdPerson(label, readFileSync(f, "utf8"), true));
    expect(found).toEqual([]);
  });

  it("reads Python: catches a stored why, leaves comments and docstrings alone", () => {
    expect(thirdPerson("x", `why="The assistant opened an investigation to resolve the uncertainty."`, true)).toHaveLength(1);
    expect(thirdPerson("x", `f" The assistant missed: {note}"`, true)).toHaveLength(1);
    expect(thirdPerson("x", `why="The assistant reads the calendar first."`, true)).toHaveLength(1);
    expect(thirdPerson("x", `# The assistant reads the resume first`, true)).toEqual([]);
    expect(thirdPerson("x", `def f():\n    """The assistant reads it.\n    The assistant is careful."""\n    return 1`, true)).toEqual([]);
  });

  it("catches the line this brief started from, and leaves narration and comments alone", () => {
    expect(thirdPerson("x", `const a = "The assistant's screening question needs your approval.";`)).toHaveLength(1);
    expect(thirdPerson("x", `<p>Uploaded. The assistant is reading it now.</p>`)).toHaveLength(1);
    expect(thirdPerson("x", `<span>The assistant is reading their profile.</span>`)).toHaveLength(1);
    // The assistant's own work credited to the product, or the assistant spoken to in the third person.
    expect(thirdPerson("x", `<p>Nothing yet. Recruiter AI drafts each invitation for you to approve.</p>`)).toHaveLength(1);
    expect(thirdPerson("x", `<p>What the candidate told the assistant directly.</p>`)).toHaveLength(1);
    // What Recruiter AI, the product, reads from a calendar is a data practice, not the assistant speaking.
    expect(thirdPerson("x", `<p>Recruiter AI reads only when you&apos;re busy.</p>`)).toEqual([]);
    expect(thirdPerson("x", `// The assistant's read comes first`)).toEqual([]);
    expect(thirdPerson("x", `<strong>The assistant reads every resume</strong>`)).toEqual([]);
    expect(thirdPerson("x", `<button>Ask the assistant</button>`)).toEqual([]);
    expect(thirdPerson("x", `<span className="assistant-label">AI assessment:</span>`)).toEqual([]);
  });
});
