/** The design rules a build can check, for the extension. The web app has the full set (apps/web/src/app/design-rules.test.ts). */
import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const read = (f: string) => readFileSync(path.join(__dirname, f), "utf8");
const CSS = read("popup.css");
const HTML = read("popup.html");
const TS = read("popup.ts");
const RAW_COLOUR = /#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|oklch)\(/i;

/** A rule's selector and body, comments and :root left out. */
function rules(css: string): [string, string][] {
  return [...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .map((m): [string, string] => [m[1].trim(), m[2]])
    .filter(([selector]) => selector !== ":root");
}

export function cssViolations(css: string): string[] {
  return rules(css).flatMap(([selector, body]) => [
    ...(RAW_COLOUR.test(body) ? [`${selector}: a raw colour outside :root`] : []),
    ...(/gradient\(/i.test(body) ? [`${selector}: a gradient`] : []),
    ...(/background-clip\s*:\s*text/i.test(body) ? [`${selector}: gradient text`] : []),
    ...(/var\(--marker/.test(body) && !/\.mark-line$/.test(selector) ? [`${selector}: the marker off the mark`] : []),
  ]);
}

describe("the design rules in the extension", () => {
  it("the popup's stylesheet keeps them", () => {
    expect(cssViolations(CSS)).toEqual([]);
  });

  it("the popup never sets a colour or a style inline", () => {
    const code = [...HTML.split("\n"), ...TS.split("\n")];
    expect(code.filter((l) => RAW_COLOUR.test(l.replace(/href="#"/g, "")) || /style="|\.style\./.test(l))).toEqual([]);
  });

  it("the mark is two evergreen brackets around the marker's line", () => {
    expect(CSS).toMatch(/\.brand-mark \.mark-brackets \{ stroke: var\(--action\); \}/);
    expect(CSS).toMatch(/\.brand-mark \.mark-line \{ fill: var\(--marker-line\); \}/);
    expect(HTML).toMatch(/<rect class="mark-line"[^>]*>\s*<path class="mark-brackets"/);
  });

  it("catches a raw colour, a gradient, gradient text and a stray marker", () => {
    expect(cssViolations(".btn { background: #1d4ed8; }")).toEqual([".btn: a raw colour outside :root"]);
    expect(cssViolations(".btn { background: linear-gradient(var(--action), var(--panel)); }")).toEqual([".btn: a gradient"]);
    expect(cssViolations(".t { background-clip: text; }")).toEqual([".t: gradient text"]);
    expect(cssViolations(".badge { background: var(--marker-line); }")).toEqual([".badge: the marker off the mark"]);
  });

  it("allows tokens and the mark", () => {
    expect(cssViolations(":root { --action: #14523f; }")).toEqual([]);
    expect(cssViolations(".brand-mark .mark-line { fill: var(--marker-line); }")).toEqual([]);
  });

  it("the popup's result line is tagged only for the assistant's own work", () => {
    expect(HTML).toMatch(/<p id="result-line" class="result-line assistant-line"><span class="assistant-glyph" aria-hidden="true"><\/span>/);
    expect(CSS).toMatch(/\.assistant-glyph::before \{ content: "AI"; \}/);
    expect(TS).toMatch(/resultLine\.classList\.toggle\("assistant-line", result\.status !== "already_exists"\)/);
    expect(CSS).toMatch(/\.result-line:not\(\.assistant-line\) \.assistant-glyph \{ display: none; \}/);
  });

  it("the recruiter's primary button is evergreen", () => {
    expect(CSS).toMatch(/\.btn-primary \{ background: var\(--action\)/);
  });
});

describe("tokens are values, never themselves", () => {
  it("no custom property is defined in terms of itself, and every one used is defined", () => {
    expect([...CSS.matchAll(/--([\w-]+):\s*var\(--([\w-]+)\)/g)].filter((m) => m[1] === m[2]).map((m) => m[0])).toEqual([]);
    const defined = new Set([...CSS.matchAll(/^\s*--([\w-]+):/gm)].map((m) => m[1]));
    expect([...CSS.matchAll(/var\(--([\w-]+)\)/g)].map((m) => m[1]).filter((n) => !defined.has(n))).toEqual([]);
  });
});
