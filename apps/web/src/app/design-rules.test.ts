/**
 * The design rules a build can check (docs/DESIGN_SYSTEM.md).
 *
 *   1. A colour is a token. Its value is written once, in :root.
 *   2. The marker sits behind a person's quoted words (.cited) and nowhere else. The mark's own
 *      line uses --marker-line.
 *   3. Clay means "this waits on you". It never colours a judgment about a person.
 *   4. The recruiter's main button is evergreen, and no surface or word is a gradient, apart from
 *      half-filled status squares and the loading shimmer.
 *   5. Every token used is defined, and never in terms of itself.
 */
import { readdirSync, readFileSync, statSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const SRC = path.resolve(__dirname, "..");
const RAW_COLOUR = /#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|oklch)\(/i;
const MARKER = /var\(\s*--marker\s*[,)]/;
const MARKER_LINE = /var\(\s*--marker-line\s*[,)]/;
const CLAY = /var\(\s*--clay[\w-]*\s*[,)]/;
/** Where a judgment about a person is drawn. */
const JUDGMENT = /\.(?:hw-rec-badge|verdict|sr-candidate-judgment)[\w-]*/;
/** Files that hold values on purpose: the palette page and what the browser itself is told. */
const HOLDS_VALUES = ["app/design-system/tokens.ts"];
const MARK_FILES = ["components/brand-mark.tsx", "components/cited.tsx"];

export interface Violation { file: string; where: string; why: string }

/** Every rule in a stylesheet, flattened out of @media and @supports. */
function rules(css: string): { selector: string; body: string }[] {
  const out: { selector: string; body: string }[] = [];
  const walk = (s: string) => {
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
      if (head.startsWith("@")) walk(body);
      else out.push({ selector: head, body });
      i = j;
    }
  };
  walk(css.replace(/\/\*[\s\S]*?\*\//g, ""));
  return out;
}

export function cssViolations(file: string, css: string): Violation[] {
  const out: Violation[] = [];
  for (const { selector: where, body } of rules(css)) {
    if (where === ":root") continue;
    if (RAW_COLOUR.test(body)) out.push({ file, where, why: "a raw colour outside :root" });
    if (MARKER.test(body) && !where.split(",").every((s) => /^\.cited\b/.test(s.trim()))) out.push({ file, where, why: "the marker on something that is not a quote" });
    if (CLAY.test(body) && JUDGMENT.test(where)) out.push({ file, where, why: "clay on a judgment" });
    if (/background-clip\s*:\s*text/i.test(body)) out.push({ file, where, why: "gradient text" });
    if (/gradient\(/i.test(body) && !/::before|skeleton|status-dot--working/.test(where)) out.push({ file, where, why: "a gradient" });
  }
  return out;
}

export function sourceViolations(file: string, source: string): Violation[] {
  return source.split("\n").flatMap((line, n) => {
    const where = `line ${n + 1}: ${line.trim().slice(0, 120)}`;
    const code = line.replace(/&#\w+;/g, "").replace(/href="#[\w-]*"/g, "");
    const found: Violation[] = [];
    if (!HOLDS_VALUES.includes(file) && RAW_COLOUR.test(code)) found.push({ file, where, why: "a raw colour outside :root" });
    if (!MARK_FILES.includes(file) && (MARKER.test(code) || MARKER_LINE.test(code))) found.push({ file, where, why: "the marker on something that is not a quote" });
    if (/gradient\(/i.test(code)) found.push({ file, where, why: "a gradient" });
    return found;
  });
}

function walkFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    return statSync(full).isDirectory() ? walkFiles(full) : [full];
  });
}

const files = walkFiles(SRC).map((f) => path.relative(SRC, f).split(path.sep).join("/")).filter((f) => !/\.test\.tsx?$/.test(f));
const read = (f: string) => readFileSync(path.join(SRC, f), "utf8");
const css = files.filter((f) => f.endsWith(".css"));
const code = files.filter((f) => /\.tsx?$/.test(f));
const globals = read("app/globals.css");
const why = (v: Violation[]) => v.map((x) => x.why);

describe("the design rules", () => {
  it("every stylesheet keeps them", () => {
    expect(css.flatMap((f) => cssViolations(f, read(f)))).toEqual([]);
  });

  it("every component keeps them", () => {
    expect(code.flatMap((f) => sourceViolations(f, read(f)))).toEqual([]);
  });

  it("the tokens are defined once, and only in globals.css", () => {
    const names = [...globals.slice(globals.indexOf(":root")).split("\n}")[0].matchAll(/^\s*--([\w-]+):/gm)].map((m) => m[1]);
    expect(names.length).toBeGreaterThan(40);
    expect(names.filter((n, i) => names.indexOf(n) !== i)).toEqual([]);
    expect(css.filter((f) => f !== "app/globals.css" && /^:root\b/m.test(read(f)))).toEqual([]);
  });

  it("every token that is used exists", () => {
    const defined = new Set(files.flatMap((f) => [...read(f).matchAll(/["'\s{;(](--[\w-]+)["']?\]?\s*(?:as string\])?:/g)].map((m) => m[1])));
    // next/font writes these three on <html>.
    for (const f of ["--font-body", "--font-head", "--font-code"]) defined.add(f);
    const missing = files.flatMap((f) => [...read(f).matchAll(/var\(\s*(--[\w-]+)\s*([,)])/g)].filter((m) => m[2] === ")" && !defined.has(m[1])).map((m) => `${f}: ${m[1]}`));
    expect(missing).toEqual([]);
  });

  it("no token is defined in terms of itself (that makes it invalid, and the colour silently vanishes)", () => {
    const circular = files.flatMap((f) =>
      [...read(f).matchAll(/--([\w-]+):\s*var\(--([\w-]+)\)/g)].filter((m) => m[1] === m[2]).map((m) => `${f}: ${m[0]}`));
    expect(circular).toEqual([]);
  });

  it("Possible match is grey, and the main button is evergreen", () => {
    const possible = rules(read("components/hiring-workspace/hiring-workspace.css")).find((r) => r.selector.includes(".hw-rec-badge--investigating"));
    expect(possible?.body).toMatch(/var\(--possible\)/);
    const primary = rules(globals).find((r) => r.selector.split(",").some((s) => s.trim() === ".btn-primary"));
    expect(primary?.body).toMatch(/background(?:-color)?:\s*var\(--action\)/);
  });

  it("catches a raw colour, in CSS and inline", () => {
    expect(why(cssViolations("x.css", "@media (max-width: 9px) { .card { border-color: #5EEAD4 } }"))).toEqual(["a raw colour outside :root"]);
    expect(why(cssViolations("x.css", ".card { box-shadow: 0 1px 2px rgba(0, 0, 0, 0.1); }"))).toEqual(["a raw colour outside :root"]);
    expect(why(sourceViolations("components/x.tsx", '<p style={{ color: "#3F3FB0" }}>I read it</p>'))).toEqual(["a raw colour outside :root"]);
  });

  it("catches the marker behind anything that is not a quote", () => {
    expect(why(cssViolations("x.css", ".badge { background: var(--marker); }"))).toEqual(["the marker on something that is not a quote"]);
    expect(cssViolations("x.css", ".cited > span, .btn { background: var(--marker); }")).toHaveLength(1);
    expect(sourceViolations("components/x.tsx", '<div style={{ background: "var(--marker)" }} />')).toHaveLength(1);
  });

  it("catches clay on a judgment", () => {
    expect(why(cssViolations("x.css", ".verdict--open { color: var(--clay); }"))).toEqual(["clay on a judgment"]);
    expect(cssViolations("x.css", ".hw-rec-badge--investigating { background: var(--clay-wash); }")).toHaveLength(1);
  });

  it("catches a gradient on a surface, a button or a word", () => {
    expect(why(cssViolations("x.css", ".btn { background: linear-gradient(var(--action), var(--panel)); }"))).toEqual(["a gradient"]);
    expect(why(cssViolations("x.css", ".t { background-clip: text; }"))).toEqual(["gradient text"]);
    expect(sourceViolations("components/x.tsx", '<i style={{ background: "linear-gradient(red, blue)" }} />')).toHaveLength(1);
  });

  it("allows tokens, the quote, the mark and the half-filled square", () => {
    expect(cssViolations("x.css", ":root { --action: #14523f; }")).toEqual([]);
    expect(cssViolations("x.css", ".cited > span { background: var(--marker); }")).toEqual([]);
    expect(cssViolations("x.css", ".verdict--partly::before { background: linear-gradient(90deg, currentColor 50%, transparent 50%); }")).toEqual([]);
    expect(sourceViolations("components/brand-mark.tsx", '<rect style={{ fill: "var(--marker-line)" }} />')).toEqual([]);
    expect(sourceViolations("components/x.tsx", "<a href=\"#add\">It&#39;s</a>")).toEqual([]);
  });
});
