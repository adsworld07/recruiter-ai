import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { BrandLockup, BrandMark, PoweredBy, Wordmark } from "./brand-mark";
import { PublicFooter, PublicHeader } from "./public-frame";
import manifest from "@/app/manifest";
import { readFileSync } from "fs";
import path from "path";

const WEB = path.resolve(__dirname, "../..");
const css = readFileSync(path.join(WEB, "src/app/globals.css"), "utf8");

describe("Recruiter AI, the product name", () => {
  it("the wordmark is Recruiter, then AI in evergreen", () => {
    const { container } = render(<Wordmark />);
    expect(container.textContent).toBe("Recruiter AI");
    expect(container.querySelector(".wordmark-product")?.textContent).toBe("AI");
    expect(css).toMatch(/\.wordmark-product \{[^}]*color: var\(--action\)/);
  });

  it("the lockup takes people home under the product's name", () => {
    render(<BrandLockup />);
    expect(screen.getByRole("link", { name: "Recruiter AI home" })).toHaveAttribute("href", "/");
  });

  it("the mark is two square brackets around a marked line, with no letter for the product", () => {
    const { container } = render(<BrandMark />);
    expect(container.querySelector("rect")!.getAttribute("style")).toContain("var(--marker-line)");
    const brackets = container.querySelector("path")!;
    expect(brackets.getAttribute("style")).toContain("var(--action)");
    expect(brackets.getAttribute("d")!.match(/M/g)).toHaveLength(2);
    expect(brackets.getAttribute("stroke-linecap")).toBe("square");
    expect(container.querySelector("text, linearGradient")).toBeNull();
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });

  it("the brackets are drawn heavier when the mark is small, so they can still be seen", () => {
    const weight = (size: number) => Number(render(<BrandMark size={size} />).container.querySelector("path")!.getAttribute("stroke-width"));
    expect(weight(14)).toBeGreaterThan(weight(24));
  });

  it("the tile in the browser tab and the one emails and the app list use are the same file, in the design's colours", () => {
    const tile = readFileSync(path.join(WEB, "public/recruiter-ai-mark.svg"), "utf8");
    expect(readFileSync(path.join(WEB, "src/app/icon.svg"), "utf8")).toBe(tile);
    const token = Object.fromEntries([...css.matchAll(/^\s*--([\w-]+): (#[0-9a-f]{6});/gm)].map((m) => [m[1], m[2]]));
    expect(new Set(tile.match(/#[0-9a-f]{6}/g))).toEqual(new Set([token.action, token["marker-line"], token.panel]));
  });

  it("the installed app is called Recruiter AI", () => {
    const m = manifest();
    expect(m.name).toBe("Recruiter AI");
    expect(m.short_name).toBe("Recruiter AI");
    expect(m.theme_color).toBe("#ffffff");
  });
});

describe("public pages put the recruiter's company first", () => {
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
