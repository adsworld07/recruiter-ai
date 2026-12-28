import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { LoadingState } from "./state";

describe("LoadingState", () => {
  it("is announced by its words; the spinner itself is hidden (axe: aria-prohibited-attr)", () => {
    render(<LoadingState text="I'm drafting what to look for…" />);
    expect(screen.getByRole("status")).toHaveTextContent("I'm drafting what to look for…");
    expect(document.querySelector("[aria-label]")).toBeNull();
  });

  it("without words, it still says Loading to a screen reader", () => {
    render(<LoadingState text="" />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });
});
