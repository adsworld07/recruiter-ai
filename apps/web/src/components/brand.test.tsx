import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { BrandLockup, BrandMark, PoweredBy, Wordmark } from "./brand-mark";
import { PublicFooter, PublicHeader } from "./public-frame";
import manifest from "@/app/manifest";

describe("Recruiter AI, the product name (D46, D49)", () => {
  it("the wordmark is Recruiter, then AI in regular secondary ink", () => {
    const { container } = render(<Wordmark />);
    expect(container.textContent).toBe("Recruiter AI");
    expect(container.querySelector(".wordmark-company")?.textContent).toBe("Recruiter");
    expect(container.querySelector(".wordmark-product")?.textContent?.trim()).toBe("AI");
  });

  it("the lockup takes people home under the product's name", () => {
    render(<BrandLockup />);
    expect(screen.getByRole("link", { name: "Recruiter AI home" })).toHaveAttribute("href", "/");
  });

  it("the mark is an ink tile with a Twin Light edge and a round-capped paper tick, with no letter for the product", () => {
    const { container } = render(<BrandMark />);
    const [back, front] = Array.from(container.querySelectorAll("rect"));
    // D59: the back square is filled with Twin Light, its three stops from the tokens.
    const id = back.getAttribute("fill")!.match(/^url\(#(.+)\)$/)![1];
    const stops = Array.from(container.querySelectorAll(`linearGradient[id="${id}"] stop`)).map((s) => s.getAttribute("style"));
    expect(stops).toEqual(["stop-color: var(--twin-light-1);", "stop-color: var(--twin-light-2);", "stop-color: var(--twin-light-3);"]);
    expect(front.getAttribute("style")).toContain("var(--ink)");
    const y = container.querySelector("path")!;
    expect(y.getAttribute("stroke-linecap")).toBe("round");
    expect(container.querySelector("text")).toBeNull();
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });

  it("two marks on one page each have their own gradient, so a hidden one can't blank the other", () => {
    const { container } = render(<><BrandMark /><BrandMark /></>);
    const ids = Array.from(container.querySelectorAll("linearGradient")).map((g) => g.id);
    expect(ids).toHaveLength(2);
    expect(new Set(ids).size).toBe(2);
  });

  it("the installed app is called Recruiter AI", () => {
    const m = manifest();
    expect(m.name).toBe("Recruiter AI");
    expect(m.short_name).toBe("Recruiter AI");
    expect(m.theme_color).toBe("#fafaf9");
  });
});

describe("public pages put the recruiter's company first (D51)", () => {
  it("the header names the company, without Recruiter AI's mark beside it", () => {
    const { container } = render(<PublicHeader organization="Acme Fintech" />);
    expect(screen.getByText("Acme Fintech")).toBeInTheDocument();
    expect(container.querySelector("svg")).toBeNull();
    expect(container.textContent).not.toMatch(/Recruiter AI/);
  });

  it("with no company on record it says who is asking, never Recruiter AI", () => {
    render(<PublicHeader organization={null} />);
    expect(screen.getByText("The hiring team")).toBeInTheDocument();
  });

  it("the footer says, small, what runs the page", () => {
    const { container } = render(<PublicFooter />);
    expect(container.textContent).toBe("Powered by Recruiter AI");
    render(<PoweredBy />);
  });
});
