/**
 * THE COLOUR RULE (D47, amended by D59 "Twin Light"), for the extension. Same
 * rule as apps/web/src/app/colour-rule.test.ts: Twin Light only on the mark
 * and the Twin glyph; every word is ink; the old indigo nowhere; no judgment in the Twin's colours; the
 * recruiter's buttons are ink.
 */
import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const SRC = __dirname;
const TWIN_LIGHT = /var\(\s*--(?:tw-)?twin-light[\w-]*\s*[,)]|#1d4ed8\b|#0891b2\b|#5eead4\b|rgba\(\s*29\s*,\s*78\s*,\s*216/i;
const OLD_INDIGO = /var\(\s*--(?:tw-)?twin(?:-(?:text|subtle|border|ring|glow))?\s*[,)]|--(?:tw-)?twin(?:-(?:text|subtle|border|ring|glow))?\s*:|#3f3fb0\b|#eeeefb\b|#d6d6f5\b/i;
const TWIN_LIGHT_SELECTOR = /\.(?:brand-mark|mark-twin|mark-stop-\d|twin-glyph|twin-ask)(?![\w-])/;
const TOKENS = /^(?::root|:host)$/;
const TEXT_COLOUR = /(?:^|[;\s{])(?:color|-webkit-text-fill-color|text-decoration-color|caret-color)\s*:\s*([^;]+)/gi;
const JUDGMENT = /\.(?:[\w-]*verdict[\w-]*|tone-[\w-]+|score-pill[\w-]*)/;

function rules(css: string) {
  const out: { selector: string; body: string; keyframes: string | null }[] = [];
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
      const kf = head.match(/^@keyframes\s+([\w-]+)/);
      if (kf) walk(body, kf[1]);
      else if (head.startsWith("@")) walk(body, keyframes);
      else out.push({ selector: head, body, keyframes });
      i = j;
    }
  };
  walk(css.replace(/\/\*[\s\S]*?\*\//g, ""), null);
  return out;
}

export function cssViolations(css: string): string[] {
  const out: string[] = [];
  for (const r of rules(css)) {
    const where = r.keyframes ? `@keyframes ${r.keyframes}` : r.selector;
    const tokens = !r.keyframes && TOKENS.test(r.selector);
    const own = !r.keyframes && r.selector.split(",").every((s) => TWIN_LIGHT_SELECTOR.test(s.trim()));
    if (OLD_INDIGO.test(r.body)) out.push(`${where}: old indigo`);
    if (!tokens && !own && TWIN_LIGHT.test(r.body)) out.push(`${where}: Twin Light outside the mark, glyph and ring`);
    for (const m of r.body.matchAll(TEXT_COLOUR)) if (TWIN_LIGHT.test(m[1]) || /gradient/i.test(m[1])) out.push(`${where}: Twin Light text`);
    if (/background-clip\s*:\s*text/i.test(r.body)) out.push(`${where}: gradient text`);
    if (!r.keyframes && JUDGMENT.test(r.selector) && TWIN_LIGHT.test(r.body)) out.push(`${where}: Twin Light on a judgment`);
    for (const m of r.body.matchAll(/background(?:-image)?\s*:\s*([^;]+)/gi)) {
      if (TWIN_LIGHT.test(m[1]) && /twin-ask/.test(r.selector) && !/linear-gradient\(\s*var\(--tw-(?:ink|accent-hover)\)\s*,\s*var\(--tw-(?:ink|accent-hover)\)\s*\)\s*padding-box\s*,\s*var\(--tw-twin-light\)\s*border-box/.test(m[1])) {
        out.push(`${where}: Twin Light fills a button`);
      }
    }
  }
  return out;
}

const POPUP_CSS = readFileSync(path.join(SRC, "popup.css"), "utf8");

describe("the colour rule in the extension (D59)", () => {
  it("the popup's stylesheet keeps Twin Light on the mark and glyph, and has no indigo", () => {
    expect(cssViolations(readFileSync(path.join(SRC, "popup.css"), "utf8"))).toEqual([]);
  });

  it("the popup never uses Twin Light or indigo inline", () => {
    expect(readFileSync(path.join(SRC, "popup.html"), "utf8").split("\n").filter((l) => TWIN_LIGHT.test(l) || OLD_INDIGO.test(l))).toEqual([]);
    expect(readFileSync(path.join(SRC, "popup.ts"), "utf8").split("\n").filter((l) => TWIN_LIGHT.test(l) || OLD_INDIGO.test(l))).toEqual([]);
  });

  it("the mark's back square is Twin Light, each copy with its own gradient", () => {
    expect(readFileSync(path.join(SRC, "popup.css"), "utf8")).toMatch(/\.brand-mark \.mark-twin \{ fill: url\(#popup-twin-light\); \}/);
  });

  it("catches Twin Light off its surfaces, indigo, and a gradient-filled button", () => {
    expect(cssViolations(".recruiter-ai-btn.primary { background: var(--tw-twin-light); }")).toEqual([".recruiter-ai-btn.primary: Twin Light outside the mark, glyph and ring"]);
    expect(cssViolations(".twin-label { color: var(--tw-twin-text); }")).toEqual([".twin-label: old indigo"]);
    expect(cssViolations(".twin-glyph { color: #1d4ed8; }")).toEqual([".twin-glyph: Twin Light text"]);
    expect(cssViolations(".recruiter-ai-pill.twin-ask { background: var(--tw-twin-light); }")).toEqual([".recruiter-ai-pill.twin-ask: Twin Light fills a button"]);
    expect(cssViolations(".tone-accent .verdict-chip, .twin-glyph { background: #5eead4; }")).toHaveLength(2);
    expect(cssViolations(":host { --tw-twin-text: #3f3fb0; }")).not.toEqual([]);
  });

  it("allows Twin Light on its own surfaces", () => {
    expect(cssViolations(":host { --tw-twin-light-1: #1d4ed8; }")).toEqual([]);
    expect(cssViolations(".twin-glyph { background: var(--tw-twin-light); }")).toEqual([]);
    expect(cssViolations(".recruiter-ai-pill.twin-ask { background: linear-gradient(var(--tw-ink), var(--tw-ink)) padding-box, var(--tw-twin-light) border-box; }")).toEqual([]);
  });

  it("the popup's result line is led by the glyph only for the Twin's own work", () => {
    const html = readFileSync(path.join(SRC, "popup.html"), "utf8");
    expect(html).toMatch(/<p id="result-line" class="result-line twin-line"><span class="twin-glyph" aria-hidden="true"><svg [^>]*>.*<path class="mark-y"/);
    expect(readFileSync(path.join(SRC, "popup.ts"), "utf8")).toMatch(/resultLine\.classList\.toggle\("twin-line", result\.status !== "already_exists"\)/);
    expect(readFileSync(path.join(SRC, "popup.css"), "utf8")).toMatch(/\.result-line:not\(\.twin-line\) \.twin-glyph \{ display: none; \}/);
  });

  it("the recruiter's primary buttons are ink", () => {
    expect(POPUP_CSS).toMatch(/\.btn-primary \{ background: var\(--ink\)/);
  });
});

describe("tokens are values, never themselves", () => {
  it("no custom property is defined in terms of itself (that makes it invalid, and the colour silently vanishes)", () => {
    const files = [path.join(SRC, "popup.css")];
    const circular = files.flatMap((f) =>
      [...readFileSync(f, "utf8").matchAll(/--([\w-]+):\s*var\(--([\w-]+)\)/g)].filter((m) => m[1] === m[2]).map((m) => `${path.basename(f)}: ${m[0]}`),
    );
    expect(circular).toEqual([]);
  });
});
