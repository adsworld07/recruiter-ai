/// <reference types="@testing-library/jest-dom" />
import { render } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { TextBlock } from "./text-block";

describe("TextBlock (chat audit 0.6)", () => {
  it("renders **bold** as bold, never as asterisks", () => {
    const { container } = render(<TextBlock block={{ type: "text", content: "**Sourcing Run Progress** (Active):\n- **Imported**: 3" }} />);
    expect(container.textContent).not.toContain("**");
    expect(container.querySelectorAll("strong")).toHaveLength(2);
    expect(container.querySelector("strong")?.textContent).toBe("Sourcing Run Progress");
  });

  it("renders '- ' lines as a list and keeps paragraphs apart", () => {
    const { container } = render(<TextBlock block={{ type: "text", content: "Strongest first:\n- Divya\n- Vikram\n\n2 more in the Candidates tab." }} />);
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(container.querySelectorAll("p")).toHaveLength(2);
    expect(container.textContent).not.toContain("- ");
  });

  it("renders numbered lines as an ordered list", () => {
    const { container } = render(<TextBlock block={{ type: "text", content: "Strongest first:\n1. Divya\n2. Vikram" }} />);
    expect(container.querySelectorAll("ol li")).toHaveLength(2);
    expect(container.textContent).not.toContain("1.");
  });

  it("never renders text as HTML", () => {
    const { container } = render(<TextBlock block={{ type: "text", content: "<img src=x onerror=alert(1)> **a**" }} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img src=x onerror=alert(1)>");
  });
});
