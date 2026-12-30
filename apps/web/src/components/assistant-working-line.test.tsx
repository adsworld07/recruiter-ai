import { render } from "@testing-library/react";
import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";
import { AssistantWorkingLine } from "./assistant-working-line";

const css = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");

describe("the working line", () => {
  it("is drawn only while the assistant is really working, and is gone the moment it stops", () => {
    const { container, rerender } = render(<AssistantWorkingLine working />);
    expect(container.firstElementChild).toHaveClass("assistant-working-line");
    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
    rerender(<AssistantWorkingLine working={false} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("is a 2px hairline with an evergreen block travelling along it", () => {
    expect(css).toMatch(/\.assistant-working-line \{[^}]*height: 2px;[^}]*overflow: hidden;/);
    expect(css).toMatch(/\.assistant-working-line::after \{[^}]*background: var\(--action\);[^}]*animation: travel [\d.]+s linear infinite;/);
    expect(css).toMatch(/@keyframes travel \{/);
  });

  it("under reduced motion it stands still, the whole line evergreen", () => {
    expect(css).toMatch(/\.assistant-working-line::after \{ inset: 0; animation: none; \}/);
  });
});
