import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import { COLOURS, PAIRS, contrast } from "./tokens";

const css = readFileSync(path.resolve(__dirname, "../globals.css"), "utf8");
const root = css.slice(css.indexOf(":root {"), css.indexOf("}", css.indexOf(":root {")));

/** The hex a `:root` token holds, following `var(--x)` one step at a time. */
function tokenHex(name: string): string | null {
  const m = root.match(new RegExp(`--${name}:\\s*([^;]+);`));
  if (!m) return null;
  const v = m[1].trim();
  const ref = v.match(/^var\(--([\w-]+)\)$/);
  return ref ? tokenHex(ref[1]) : v.toLowerCase();
}

const CSS_NAME: Record<string, string> = {
  paper: "paper", "paper-2": "paper-2", "paper-3": "paper-3", ink: "ink", "ink-2": "ink-2", white: "white",
  border: "color-border", "border-strong": "color-border-strong", "border-input": "color-border-input",
  "text-secondary": "color-text-secondary", "text-tertiary": "color-text-tertiary", "surface-hover": "color-surface-hover",
  "twin-light-1": "twin-light-1", "twin-light-2": "twin-light-2", "twin-light-3": "twin-light-3", "judgment-possible": "judgment-possible",
  needs: "needs", "needs-subtle": "needs-subtle",
  success: "color-success", "success-subtle": "color-success-subtle",
  danger: "color-danger", "danger-hover": "color-danger-hover", "danger-subtle": "color-danger-subtle", info: "color-info", "info-subtle": "color-info-subtle",
  "source-linkedin": "source-linkedin",
};

describe("the Recruiter AI design system (D47, D87) and Twin Light (D59) tokens", () => {
  it("the TypeScript mirror says what globals.css says", () => {
    for (const [name, hex] of Object.entries(COLOURS)) {
      expect({ name, hex: tokenHex(CSS_NAME[name]) }).toEqual({ name, hex });
    }
  });

  it("holds the approved values", () => {
    expect(COLOURS).toMatchObject({
      paper: "#fafaf9", ink: "#0f0e0d", border: "#e2e0dc", // D87
      "twin-light-1": "#1d4ed8", "twin-light-2": "#0891b2", "twin-light-3": "#5eead4",
      needs: "#8a4b08", "needs-subtle": "#fdf3e4",
    });
  });

  it("Twin Light is one gradient, defined once in :root, from those three stops", () => {
    expect(root).toMatch(/--twin-light:\s*linear-gradient\(120deg, var\(--twin-light-1\), var\(--twin-light-2\) 55%, var\(--twin-light-3\)\);/);
    expect(root).toMatch(/--twin-light-line:\s*linear-gradient\(90deg, var\(--twin-light-1\), var\(--twin-light-2\) 55%, var\(--twin-light-3\)\);/);
    // Indigo survives only as the first stop: no indigo text token, no indigo fill token.
    expect(root).not.toMatch(/--twin(?:-text|-subtle|-border|-ring|-glow)?:/);
  });

  it("Possible match is slate, readable on every ground it sits on (D59)", () => {
    expect(COLOURS["judgment-possible"]).toBe("#5b6a80");
    for (const bg of ["white", "paper", "surface-hover", "paper-2"] as const) {
      expect(contrast(COLOURS["judgment-possible"], COLOURS[bg])).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("amber means one thing: the older name for it is the same colour (D87)", () => {
    expect(tokenHex("color-warning")).toBe(COLOURS.needs);
    expect(tokenHex("color-warning-subtle")).toBe(COLOURS["needs-subtle"]);
  });

  it("every pair in use passes WCAG AA", () => {
    const failing = PAIRS.map((p) => ({ ...p, ratio: contrast(COLOURS[p.fg], COLOURS[p.bg]) })).filter((p) => p.ratio < p.min);
    expect(failing).toEqual([]);
  });
});
