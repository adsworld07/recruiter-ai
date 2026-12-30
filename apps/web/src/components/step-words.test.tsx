import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StepWords } from "./step-words";

describe("StepWords", () => {
  it("leads what the assistant did with the assistant glyph, then the next step in ink", () => {
    const { container } = render(<StepWords words={{ did: "I read their résumé.", next: "Decide." }} />);
    expect(container.querySelector(".assistant-line")?.textContent).toBe("I read their résumé.");
    expect(container.querySelector(".assistant-line > .assistant-glyph")).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector(".step-next")?.textContent).toBe("Decide.");
  });

  it("draws someone else's doing without the glyph: it marks only the assistant's work", () => {
    const { container } = render(<StepWords words={{ did: "Kavya said yes.", next: "Pick a time.", by: "others" }} />);
    expect(container.querySelector(".assistant-line")).toBeNull();
    expect(container.querySelector(".assistant-glyph")).toBeNull();
    expect(container.querySelector(".step-did")?.textContent).toBe("Kavya said yes.");
  });
});
