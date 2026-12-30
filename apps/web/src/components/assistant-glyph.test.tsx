import { render } from "@testing-library/react";
import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import { AssistantGlyph } from "./assistant-glyph";

const css = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");
const rule = (selector: string) => css.split("\n").find((l) => l.startsWith(`${selector} {`)) ?? "";

describe("the assistant's tag", () => {
  it("is one decorative tag, hidden from screen readers", () => {
    const { container } = render(<AssistantGlyph className="extra" />);
    const g = container.firstElementChild!;
    expect(g).toHaveClass("assistant-glyph", "extra");
    expect(g).toHaveAttribute("aria-hidden", "true");
  });

  it("is drawn by the stylesheet, so copying the assistant's line never copies the tag", () => {
    expect(render(<AssistantGlyph />).container.textContent).toBe("");
    expect(rule(".assistant-glyph::before")).toContain('content: "AI"');
  });

  it("is an evergreen outline, not a filled badge: it says who is speaking, not how well someone did", () => {
    expect(rule(".assistant-glyph")).toContain("border: 1px solid var(--action-edge)");
    expect(rule(".assistant-glyph")).toContain("color: var(--action)");
    expect(rule(".assistant-glyph")).toContain("background: var(--panel)");
  });

  it("is shorter than a line of text and never shrinks, so it adds no height and keeps its shape", () => {
    expect(Number(rule(".assistant-glyph").match(/height: (\d+)px/)![1])).toBeLessThanOrEqual(18);
    expect(rule(".assistant-glyph")).toContain("flex-shrink: 0");
    expect(rule(".assistant-labelled")).toMatch(/display: flex;/);
  });
});
