import { render } from "@testing-library/react";
import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import { BrandMark } from "./brand-mark";
import { TwinGlyph } from "./twin-glyph";

const art = (c: HTMLElement) => ({
  squares: Array.from(c.querySelectorAll("rect")).map((r) => ["x", "y", "width", "rx"].map((a) => r.getAttribute(a))),
  y: c.querySelector("path")?.getAttribute("d"),
});

describe("the Twin glyph (D59)", () => {
  it("is one decorative mark, hidden from screen readers", () => {
    const { container } = render(<TwinGlyph />);
    const g = container.firstElementChild!;
    expect(g).toHaveClass("twin-glyph");
    expect(g).toHaveAttribute("aria-hidden", "true");
    expect(Array.from(g.children).map((c) => c.tagName)).toEqual(["svg"]);
    expect(g.textContent).toBe("");
  });

  it("is the Recruiter AI mark itself, with its Y, at both sizes", () => {
    const mark = art(render(<BrandMark />).container);
    expect(mark.y).toBeTruthy();
    for (const size of [14, 16] as const) {
      const { container } = render(<TwinGlyph size={size} />);
      expect(art(container)).toEqual(mark);
      expect(container.querySelector(".twin-glyph")).toHaveAttribute("aria-hidden", "true");
    }
  });

  it("draws the Y heavier when the mark is small, so it can still be seen", () => {
    const weight = (size: number) => Number(render(<BrandMark size={size} />).container.querySelector("path")!.getAttribute("stroke-width"));
    expect(weight(24)).toBe(7);
    expect(weight(14)).toBeGreaterThan(7);
  });

  it("comes in 14px and 16px", () => {
    const css = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");
    expect(css).toMatch(/\.twin-glyph \{[^}]*width: 14px;[^}]*height: 14px;/);
    expect(css).toMatch(/\.twin-glyph--16 \{ width: 16px; height: 16px; \}/);
    expect(render(<TwinGlyph size={16} />).container.firstElementChild).toHaveClass("twin-glyph--16");
  });

  it("the back square is Twin Light and the front square ink", () => {
    const [back, front] = Array.from(render(<TwinGlyph />).container.querySelectorAll("rect"));
    expect(back.getAttribute("fill")).toMatch(/^url\(#twin-light-/);
    expect(front.getAttribute("style")).toContain("var(--ink)");
  });

  it("leading a heading, it adds no height and moves no baseline", () => {
    // The candidate panel's read card grew 1.8px (12-task T4): the glyph, having no text, set the heading's baseline.
    const css = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");
    expect(css).toMatch(/\.twin-labelled \{ display: flex;/);
    expect(css).not.toMatch(/\.twin-labelled \{ display: inline-flex;/);
    expect(css).toMatch(/\.twin-labelled > \.twin-glyph \{ margin-block: -1px; \}/);
    // The words give the heading its baseline, so a row aligned by baseline doesn't grow.
    expect(css).toMatch(/\.twin-labelled > :not\(\.twin-glyph\) \{ align-self: baseline; \}/);
  });
});
