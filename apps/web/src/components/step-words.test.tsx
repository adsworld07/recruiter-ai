import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StepWords } from "./step-words";

describe("StepWords", () => {
  it("leads what the Twin did with the Twin glyph, then the next step in ink (D59)", () => {
    const { container } = render(<StepWords words={{ did: "I read their résumé.", next: "Decide." }} />);
    expect(container.querySelector(".twin-line")?.textContent).toBe("I read their résumé.");
    expect(container.querySelector(".twin-line > .twin-glyph")).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector(".step-next")?.textContent).toBe("Decide.");
  });

  it("draws someone else's doing without the glyph: it marks only the Twin's work (D59)", () => {
    const { container } = render(<StepWords words={{ did: "Kavya said yes.", next: "Pick a time.", by: "others" }} />);
    expect(container.querySelector(".twin-line")).toBeNull();
    expect(container.querySelector(".twin-glyph")).toBeNull();
    expect(container.querySelector(".step-did")?.textContent).toBe("Kavya said yes.");
  });
});
