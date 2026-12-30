import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import { COLOURS, PAIRS, contrast } from "./tokens";

const css = readFileSync(path.resolve(__dirname, "../globals.css"), "utf8");
const root = css.slice(css.indexOf(":root {"), css.indexOf("\n}", css.indexOf(":root {")));
const tokenHex = (name: string) => root.match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6});`))?.[1].toLowerCase() ?? null;

describe("the design system's colours", () => {
  it("the TypeScript mirror says what globals.css says", () => {
    for (const [name, hex] of Object.entries(COLOURS)) expect({ name, hex: tokenHex(name) }).toEqual({ name, hex });
  });

  it("every pair in use passes WCAG AA", () => {
    const failing = PAIRS.map((p) => ({ ...p, ratio: contrast(COLOURS[p.fg], COLOURS[p.bg]) })).filter((p) => p.ratio < p.min);
    expect(failing).toEqual([]);
  });

  it("the three meanings are three different colours: shown, needs you, not met", () => {
    expect(new Set([COLOURS.shown, COLOURS.clay, COLOURS.danger, COLOURS.caution]).size).toBe(4);
  });

  it("contrast is measured the WCAG way", () => {
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(contrast("#777777", "#ffffff")).toBeCloseTo(4.48, 2);
  });
});
