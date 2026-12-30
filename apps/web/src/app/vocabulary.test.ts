/**
 * One vocabulary (partner-ready brief, 2026-12-20, item 7). Where two words
 * meant the same thing, one was kept (D43's labels win; D54 is the spelling of
 * "resume"). This fails when a retired word comes back into text a recruiter,
 * candidate or client reads: the web app, the public pages, the extension, and
 * the assistant's chat answers. Internal keys ("Strongly Recommended", "preferred")
 * are not text and are not checked. The full glossary is in
 */
import { readdirSync, readFileSync, statSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const WEB = path.resolve(__dirname, "..");
const EXTENSION = path.resolve(__dirname, "../../../extension/src");
const CHAT = path.resolve(__dirname, "../../../api/src/recruiter_ai/twin/search_room");
const API = path.resolve(__dirname, "../../../api/src/recruiter_ai");

/** Retired word → the word that replaced it. */
const RETIRED: [RegExp, string][] = [
  [/Ready for your decision/, "Ready for you (and only when Needs you isn't already saying it)"],
  [/Recommended candidates/, "Strong matches"],
  [/r[ée]sum[ée]s?\b(?<=é\w*|é)/, "resume (D54)"],
  [/\bNice to have\b/, "Nice-to-have"],
  [/\b(core|good to have) criteria\b/i, "must-haves / nice-to-haves"],
  [/button: "Hold"/, "Put on hold"],
  [/"Preferred"\]/, "Nice-to-have, matters more"],
];
const RESUME_ACCENT = /résumé/;

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    if (name === "node_modules" || name === "dist") return [];
    return statSync(full).isDirectory() ? files(full) : [full];
  });
}

const blank = (m: string) => m.replace(/[^\n]/g, " ");
const tsText = (s: string) =>
  s.replace(/\/\*[\s\S]*?\*\//g, blank).split("\n").map((l) => l.replace(/(^|[^:"'`\\])\/\/.*$/, "$1")).join("\n");
const pyText = (s: string) =>
  s.replace(/("""|''')[\s\S]*?\1/g, blank).split("\n").map((l) => l.replace(/(^|\s)#.*$/, "$1")).join("\n");

function retiredIn(label: string, text: string): string[] {
  return text.split("\n").flatMap((line, i) =>
    RETIRED.filter(([rx]) => (rx.source.includes("sum") ? RESUME_ACCENT.test(line) : rx.test(line)))
      .map(([, now]) => `${label}:${i + 1}: "${line.trim().slice(0, 100)}" → ${now}`),
  );
}

describe("one vocabulary", () => {
  it("no retired word is on a screen, a public page or in the extension", () => {
    const found = [
      ...files(WEB).map((f) => ({ f, label: `web:${path.relative(WEB, f)}` })),
      ...files(EXTENSION).map((f) => ({ f, label: `extension:${path.relative(EXTENSION, f)}` })),
    ]
      .filter(({ f }) => /\.(tsx?|html)$/.test(f) && !/\.test\.tsx?$/.test(f) && !f.includes("design-system"))
      .flatMap(({ f, label }) => retiredIn(label, tsText(readFileSync(f, "utf8"))));
    expect(found).toEqual([]);
  });

  it("no retired word is in text the API stores or sends", () => {
    // Seen in the partner-ready walk: the chip beside Needs you still said
    // "Ready for your decision", because that label came from the API.
    const found = files(API)
      .filter((f) => f.endsWith(".py"))
      // A line marked "vocab: input words" reads what the recruiter typed, so it must still accept the old word.
      .flatMap((f) => retiredIn(`api:${path.relative(API, f)}`,
        pyText(readFileSync(f, "utf8").split("\n").map((l) => (l.includes("vocab: input words") ? "" : l)).join("\n"))));
    expect(found).toEqual([]);
  });

  it("the assistant's chat answers call it a role, never a search", () => {
    const SAID = /\b(on|in|for|from|to) this search\b|\bthis search's\b|\bthe search's record\b/;
    const found = files(CHAT)
      .filter((f) => f.endsWith(".py") && !/(criteria|classifier)\.py$/.test(f)) // these read the recruiter's words
      .flatMap((f) => pyText(readFileSync(f, "utf8")).split("\n")
        .map((line, i) => ({ line, i }))
        .filter(({ line }) => SAID.test(line.replace(/\\'/g, "'")))
        .map(({ line, i }) => `${path.basename(f)}:${i + 1}: ${line.trim().slice(0, 120)}`));
    expect(found).toEqual([]);
  });

  it("the check itself catches a retired word", () => {
    expect(retiredIn("x", 'const a = "I read their résumé";')).toHaveLength(1);
    expect(retiredIn("x", 'label: "Ready for your decision"')).toHaveLength(1);
    expect(retiredIn("x", 'label: "Nice-to-have"')).toHaveLength(0);
  });
});
