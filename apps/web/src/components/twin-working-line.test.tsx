import { render } from "@testing-library/react";
import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import { TwinWorkingLine } from "./twin-working-line";

const css = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");

describe("the working line (D59)", () => {
  it("is drawn only while the Twin is really working, and is gone the moment it stops", () => {
    const { container, rerender } = render(<TwinWorkingLine working />);
    expect(container.firstElementChild).toHaveClass("twin-working-line");
    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
    rerender(<TwinWorkingLine working={false} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("is 3px and sweeps Twin Light", () => {
    expect(css).toMatch(/\.twin-working-line \{[^}]*height: 3px;[^}]*background: var\(--twin-light-sweep\);[^}]*animation: twin-light-sweep 1\.8s linear infinite;/);
    expect(css).toMatch(/@keyframes twin-light-sweep \{\s*from \{ background-position: 0% 50%; \}\s*to \{ background-position: 200% 50%; \}\s*\}/);
  });

  it("under reduced motion it stands still, the whole gradient left to right", () => {
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\) \{\s*\.twin-working-line \{ animation: none; background: var\(--twin-light-line\); \}\s*\}/);
  });
});
