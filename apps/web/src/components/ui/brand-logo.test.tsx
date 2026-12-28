import { render, screen } from "@testing-library/react";
import { BrandLabel, BrandLogo } from "./brand-logo";
import { BRAND_IDS, assetUrl } from "@/lib/brands";
import black from "@/assets/brands/github-invertocat-black.svg";
import white from "@/assets/brands/github-invertocat-white.svg";

describe("BrandLogo (D60)", () => {
  it("is announced by name when it stands alone", () => {
    render(<BrandLogo brand="github" title="GitHub" />);
    const img = screen.getByRole("img", { name: "GitHub" });
    expect(img.tagName).toBe("IMG");
    expect(img).not.toHaveAttribute("aria-hidden");
    expect(img.getAttribute("src")).toBe(assetUrl(black));
  });

  it("is hidden from assistive tech when its name is printed beside it", () => {
    const { container } = render(<BrandLabel brand="github" />);
    expect(screen.queryByRole("img")).toBeNull();
    expect(container.querySelector("img")).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector("img")).toHaveAttribute("alt", "");
    expect(screen.getByText("GitHub")).toBeInTheDocument();
  });

  it("uses the light-ground file on dark ground only where the owner provides one", () => {
    const { container } = render(<BrandLogo brand="github" ground="dark" />);
    expect(container.querySelector("img")!.getAttribute("src")).toBe(assetUrl(white));
  });

  it("never renders below the brand's minimum and keeps a square box", () => {
    const { container } = render(<BrandLogo brand="google_calendar" size={24} />);
    const img = container.querySelector("img")!;
    expect(img).toHaveAttribute("width", "24");
    expect(img).toHaveAttribute("height", "24");
  });

  it("a pending brand standing alone is its name as text, with no mark", () => {
    const { container } = render(<BrandLogo brand="linkedin" title="LinkedIn" />);
    expect(container.querySelector("img, svg")).toBeNull();
    expect(screen.queryByRole("img")).toBeNull();
    const name = container.querySelector("[data-brand-pending]")!;
    expect(name.textContent).toBe("LinkedIn");
  });

  it("a pending brand beside its name renders nothing but the name", () => {
    const { container } = render(<BrandLabel brand="microsoft_outlook">Connect Microsoft Outlook</BrandLabel>);
    expect(screen.queryByRole("img")).toBeNull();
    expect(container.querySelector("[data-brand]")).toBeNull();
    expect(container.textContent).toBe("Connect Microsoft Outlook");
  });

  it("a bare pending logo renders nothing", () => {
    const { container } = render(<BrandLogo brand="indeed" />);
    expect(container.firstChild).toBeNull();
  });

  it.each(BRAND_IDS)("%s renders at every size", (id) => {
    for (const size of [16, 20, 24, 32] as const) {
      const { container, unmount } = render(<BrandLogo brand={id} size={size} title="x" />);
      expect(container.firstElementChild).toHaveAttribute("data-brand", id);
      unmount();
    }
  });
});
