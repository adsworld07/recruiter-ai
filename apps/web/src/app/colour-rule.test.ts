/**
 * THE COLOUR RULE (D47, amended by D59 "Twin Light").
 *
 * The Twin is marked by one gradient, Twin Light (#1D4ED8 → #0891B2 → #5EEAD4),
 * in three components and nowhere else:
 *   1. the Twin mark and its glyph   (.brand-mark, .powered-by-mark, .twin-glyph*;
 *                                      components/brand-mark.tsx, components/twin-glyph.tsx)
 *   2. Ask your Twin's ring           (.twin-ask: the Ask button and the composer's send button)
 *   3. the working line               (.twin-working-line; components/twin-working-line.tsx)
 * Every word is ink or secondary ink. So this test fails the build when:
 *   - Twin Light (its tokens, or its raw stops, indigo included) is used outside
 *     those three components or the :root tokens that define it;
 *   - the old indigo is used at all: its tokens (--twin, --twin-text, …) or its text values;
 *   - any text colour (color, text-fill, text-decoration colour, caret) is indigo or
 *     Twin Light, or text is filled with a gradient (background-clip: text), even inside
 *     the three components;
 *   - a judgment (the Twin's read: Strong match, Possible match, Not a match…) uses
 *     indigo or Twin Light; Possible match is slate (--judgment-possible);
 *   - a button is filled with Twin Light: Ask your Twin is ink, the gradient only its 2px ring.
 * The design-system page is the one exception: it shows the palette itself.
 */
import { readdirSync, readFileSync, statSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const SRC = path.resolve(__dirname, "..");

/** Twin Light: its tokens and its raw stops (the first stop is the old indigo). */
const TWIN_LIGHT = /var\(\s*--twin-light[\w-]*\s*[,)]|#1d4ed8\b|#0891b2\b|#5eead4\b|rgba\(\s*29\s*,\s*78\s*,\s*216/i;

/** The old flat indigo, retired by D59: its tokens and the values only it used. */
const OLD_INDIGO = /var\(\s*--twin(?:-(?:text|subtle|border|ring|glow))?\s*[,)]|--twin(?:-(?:text|subtle|border|ring|glow))?\s*:|#3f3fb0\b|#eeeefb\b|#d6d6f5\b/i;

/** Selectors of the three Twin Light components. */
const TWIN_LIGHT_SELECTOR = /\.(?:brand-mark|powered-by-mark|twin-glyph(?:-mark|--16)?|twin-ask|twin-working-line)(?![\w-])/;

/** The only keyframes that may animate Twin Light: the working line's sweep. */
const TWIN_LIGHT_KEYFRAMES = /^twin-light-sweep$/;

/** The components' own files: they may use Twin Light inline. */
const TWIN_LIGHT_FILES = ["components/brand-mark.tsx", "components/twin-glyph.tsx", "components/twin-working-line.tsx"];

/** Properties that colour text. */
const TEXT_COLOUR = /(?:^|[;\s{])(?:color|-webkit-text-fill-color|text-decoration-color|text-emphasis-color|caret-color)\s*:\s*([^;]+)/gi;

/** Rules that show a judgment: the Twin's read, its badges and verdicts. */
const JUDGMENT_SELECTOR = /\.(?:hw-rec-badge[\w-]*|sr-candidate-judgment[\w-]*|[\w-]*verdict[\w-]*|[\w-]*judgment[\w-]*)/;

export interface Violation { file: string; where: string; why: string }

/** Every rule in a stylesheet, flattened out of @media and @supports. */
function rules(css: string): { selector: string; body: string; keyframes: string | null }[] {
  const out: { selector: string; body: string; keyframes: string | null }[] = [];
  const text = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const walk = (s: string, keyframes: string | null) => {
    let i = 0;
    while (i < s.length) {
      const open = s.indexOf("{", i);
      if (open < 0) return;
      const head = s.slice(i, open).trim().replace(/^[;}]+/, "").trim();
      let depth = 1;
      let j = open + 1;
      while (j < s.length && depth > 0) {
        if (s[j] === "{") depth++;
        else if (s[j] === "}") depth--;
        j++;
      }
      const body = s.slice(open + 1, j - 1);
      const kf = head.match(/^@(?:-webkit-)?keyframes\s+([\w-]+)/);
      if (kf) walk(body, kf[1]);
      else if (head.startsWith("@")) walk(body, keyframes);
      else out.push({ selector: head, body, keyframes });
      i = j;
    }
  };
  walk(text, null);
  return out;
}

const isTwinLightRule = (r: { selector: string; keyframes: string | null }) =>
  r.keyframes ? TWIN_LIGHT_KEYFRAMES.test(r.keyframes) : r.selector.split(",").every((sel) => TWIN_LIGHT_SELECTOR.test(sel.trim()));

/** Where a stylesheet breaks the colour rule. */
export function cssViolations(file: string, css: string): Violation[] {
  const out: Violation[] = [];
  for (const r of rules(css)) {
    const where = r.keyframes ? `@keyframes ${r.keyframes}` : r.selector;
    const root = !r.keyframes && r.selector === ":root";
    if (OLD_INDIGO.test(r.body)) out.push({ file, where, why: "old indigo" });
    if (!root && TWIN_LIGHT.test(r.body) && !isTwinLightRule(r)) out.push({ file, where, why: "Twin Light outside its three components" });
    for (const m of r.body.matchAll(TEXT_COLOUR)) {
      if (TWIN_LIGHT.test(m[1]) || OLD_INDIGO.test(m[1]) || /gradient/i.test(m[1])) out.push({ file, where, why: "indigo or Twin Light text" });
    }
    if (/background-clip\s*:\s*text/i.test(r.body)) out.push({ file, where, why: "gradient text" });
    if (!r.keyframes && JUDGMENT_SELECTOR.test(r.selector) && (TWIN_LIGHT.test(r.body) || OLD_INDIGO.test(r.body))) {
      out.push({ file, where, why: "indigo or Twin Light on a judgment" });
    }
    // Ask your Twin: the gradient is a ring around ink, never the fill.
    for (const m of r.body.matchAll(/background(?:-image)?\s*:\s*([^;]+)/gi)) {
      if (TWIN_LIGHT.test(m[1]) && /twin-ask/.test(r.selector) && !/linear-gradient\(\s*var\(--color-ink[\w-]*\)\s*,\s*var\(--color-ink[\w-]*\)\s*\)\s*padding-box\s*,\s*var\(--twin-light\)\s*border-box/.test(m[1])) {
        out.push({ file, where, why: "Twin Light fills a button" });
      }
    }
  }
  return out;
}

/** Where a component breaks the colour rule. */
export function sourceViolations(file: string, source: string): Violation[] {
  const own = TWIN_LIGHT_FILES.includes(file);
  return source.split("\n").flatMap((line, n) => {
    const where = `line ${n + 1}: ${line.trim().slice(0, 120)}`;
    const found: Violation[] = [];
    if (OLD_INDIGO.test(line)) found.push({ file, where, why: "old indigo" });
    if (!own && TWIN_LIGHT.test(line)) found.push({ file, where, why: "Twin Light outside its three components" });
    if (/\bcolor\s*[:=]\s*["'`{]?[^,}]*(?:--twin|#1d4ed8|#0891b2|#5eead4|#3f3fb0|gradient)/i.test(line)) found.push({ file, where, why: "indigo or Twin Light text" });
    return found;
  });
}

function walkFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    return statSync(full).isDirectory() ? walkFiles(full) : [full];
  });
}

describe("the colour rule: Twin Light in three components, every word in ink (D59)", () => {
  const files = walkFiles(SRC)
    .map((f) => path.relative(SRC, f).split(path.sep).join("/"))
    .filter((f) => !/\.test\.tsx?$/.test(f))
    // The design-system page shows the palette itself, swatches and all.
    .filter((f) => !f.startsWith("app/design-system/"));

  it("no stylesheet uses Twin Light outside its three components, indigo at all, or either on text or a judgment", () => {
    const found = files
      .filter((f) => f.endsWith(".css"))
      .flatMap((f) => cssViolations(f, readFileSync(path.join(SRC, f), "utf8")));
    expect(found).toEqual([]);
  });

  it("no component uses Twin Light unless it is one of the three, nor the old indigo", () => {
    const found = files
      .filter((f) => /\.(tsx?|jsx?)$/.test(f))
      .flatMap((f) => sourceViolations(f, readFileSync(path.join(SRC, f), "utf8")));
    expect(found).toEqual([]);
  });

  it("Twin Light is defined once, in :root", () => {
    const css = readFileSync(path.join(SRC, "app/globals.css"), "utf8");
    const defs = [...css.matchAll(/--twin-light(?:-[\w]+)?\s*:/g)].length;
    expect(defs).toBe(6); // three stops, the shapes gradient, the line, the sweep
    const elsewhere = files.filter((f) => f.endsWith(".css") && f !== "app/globals.css")
      .filter((f) => /--twin-light[\w-]*\s*:/.test(readFileSync(path.join(SRC, f), "utf8")));
    expect(elsewhere).toEqual([]);
  });

  it("Possible match is slate, and no judgment wears the Twin's colour", () => {
    const css = readFileSync(path.join(SRC, "components/hiring-workspace/hiring-workspace.css"), "utf8");
    const possible = rules(css).find((r) => r.selector === ".hw-rec-badge--investigating");
    expect(possible?.body).toMatch(/--dot:\s*var\(--judgment-possible\)/);
    expect(possible?.body).toMatch(/color:\s*var\(--judgment-possible\)/);
  });

  it("no token is defined in terms of itself (that makes it invalid, and the colour silently vanishes)", () => {
    const circular = files
      .filter((f) => /\.(css|tsx?)$/.test(f))
      .flatMap((f) =>
        [...readFileSync(path.join(SRC, f), "utf8").matchAll(/--([\w-]+):\s*var\(--([\w-]+)\)/g)]
          .filter((m) => m[1] === m[2])
          .map((m) => `${f}: ${m[0]}`),
      );
    expect(circular).toEqual([]);
  });

  it("catches Twin Light outside its components, in CSS and inline", () => {
    expect(cssViolations("x.css", ".btn-primary { border-image: var(--twin-light) 1; }")).toHaveLength(1);
    expect(cssViolations("x.css", ".twin-ask, .btn { background: linear-gradient(var(--color-ink), var(--color-ink)) padding-box, var(--twin-light) border-box; }")).toHaveLength(1);
    expect(cssViolations("x.css", "@media (max-width: 9px) { .card { border-color: #5EEAD4 } }")).toHaveLength(1);
    expect(cssViolations("x.css", "@keyframes glow { 0% { background: var(--twin-light-line) } }")).toHaveLength(1);
    expect(sourceViolations("components/x.tsx", '<div style={{ background: "var(--twin-light)" }} />')).toHaveLength(1);
  });

  it("catches the old indigo as text, anywhere, even on a Twin class", () => {
    expect(cssViolations("x.css", ".twin-line { color: var(--twin-text); }").map((v) => v.why)).toContain("old indigo");
    expect(cssViolations("x.css", ".twin-glyph { color: #1d4ed8; }").map((v) => v.why)).toContain("indigo or Twin Light text");
    expect(cssViolations("x.css", ":root { --twin-text: #3f3fb0; }")).not.toEqual([]);
    expect(cssViolations("x.css", ".twin-working-line { background: var(--twin-light); background-clip: text; }").map((v) => v.why)).toContain("gradient text");
    expect(sourceViolations("components/brand-mark.tsx", '<span style={{ color: "var(--twin-light-1)" }}>Twin</span>')).toHaveLength(1);
    expect(sourceViolations("components/x.tsx", '<p style={{ color: "#3F3FB0" }}>I read it</p>')).not.toEqual([]);
  });

  it("catches indigo or Twin Light on a judgment", () => {
    expect(cssViolations("x.css", ".hw-rec-badge--investigating { --dot: #1d4ed8; }").map((v) => v.why)).toContain("indigo or Twin Light on a judgment");
    expect(cssViolations("x.css", ".twin-glyph, .verdict-chip { background: var(--twin-light); }").length).toBeGreaterThan(0);
  });

  it("catches a button filled with Twin Light", () => {
    expect(cssViolations("x.css", ".twin-ask { background: var(--twin-light); }").map((v) => v.why)).toEqual(["Twin Light fills a button"]);
  });

  it("allows Twin Light on its three components and its tokens", () => {
    expect(cssViolations("x.css", ":root { --twin-light-1: #1d4ed8; --twin-light: linear-gradient(120deg, var(--twin-light-1), #5eead4); }")).toEqual([]);
    expect(cssViolations("x.css", ".twin-glyph { background: var(--twin-light); }")).toEqual([]);
    expect(cssViolations("x.css", ".twin-ask:hover:not(:disabled) { background: linear-gradient(var(--color-ink-hover), var(--color-ink-hover)) padding-box, var(--twin-light) border-box; }")).toEqual([]);
    expect(cssViolations("x.css", "@media (prefers-reduced-motion: reduce) { .twin-working-line { background: var(--twin-light-line); } }")).toEqual([]);
    expect(sourceViolations("components/brand-mark.tsx", '<stop style={{ stopColor: "var(--twin-light-1)" }} />')).toEqual([]);
  });
});
