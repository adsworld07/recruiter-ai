import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ActionMenu } from "./action-menu";

const original = window.matchMedia;
afterEach(() => { window.matchMedia = original; });

function asPhone() {
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({
    matches: q === "(max-width: 640px)", media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(),
  })) as unknown as typeof window.matchMedia;
}

const items = (onClose = vi.fn()) => [
  { label: "Copy job link", onSelect: vi.fn() },
  { label: "Close role", onSelect: onClose, danger: true },
];

describe("ActionMenu", () => {
  it("on a desktop, opens beside its trigger", () => {
    const { container } = render(<div className="header"><ActionMenu label="More" title="Role actions" items={items()} /></div>);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(container.querySelector(".header [role=menu]")).not.toBeNull();
  });

  it("184: with no room below, it opens above its trigger instead of under what covers the edge", () => {
    const at = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      const [top, height] = this.dataset.testid === "pane" ? [100, 700] : this.getAttribute("role") === "menu" ? [765, 100] : [725, 32];
      return { top, height, bottom: top + height, left: 0, right: 0, width: 0, x: 0, y: top, toJSON: () => null } as DOMRect;
    });
    render(<div data-testid="pane" style={{ overflowY: "auto" }}><ActionMenu label="Data requests" title="Data requests" items={items()} /></div>);
    fireEvent.click(screen.getByRole("button", { name: "Data requests" }));
    expect(screen.getByRole("menu")).toHaveAttribute("data-side", "above");
    at.mockRestore();
  });

  it("on a phone, the sheet sits at the top of the page so no header can put it under the tab bar", () => {
    asPhone();
    const { container } = render(<div className="header"><ActionMenu label="More" title="Role actions" items={items()} /></div>);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    const menu = screen.getByRole("menu", { name: "Role actions" });
    expect(container.contains(menu)).toBe(false);
    expect(menu.parentElement).toBe(document.body);
    // The keyboard still works across the portal: focus starts on the first item,
    // arrows move, Escape closes and returns focus to the trigger.
    expect(screen.getByRole("menuitem", { name: "Copy job link" })).toHaveFocus();
    fireEvent.keyDown(menu, { key: "ArrowDown" });
    expect(screen.getByRole("menuitem", { name: "Close role" })).toHaveFocus();
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("button", { name: "More" })).toHaveFocus();
  });

  it("on a phone inside a dialog, the sheet stays inside that dialog (its focus trap)", () => {
    asPhone();
    render(<div role="dialog" aria-label="Candidate"><div className="deep"><ActionMenu label="Data requests" title="Data requests" items={items()} /></div></div>);
    fireEvent.click(screen.getByRole("button", { name: "Data requests" }));
    expect(screen.getByRole("menu").parentElement).toBe(screen.getByRole("dialog"));
  });

  it("a final action sits apart below a divider, and choosing it runs it", () => {
    const onClose = vi.fn();
    render(<ActionMenu label="More" title="Role actions" items={items(onClose)} />);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    const menu = screen.getByRole("menu");
    const kids = [...menu.children].map((e) => e.getAttribute("role") ?? "");
    expect(kids.slice(-2)).toEqual(["separator", "menuitem"]);
    fireEvent.click(screen.getByRole("menuitem", { name: "Close role" }));
    expect(onClose).toHaveBeenCalledOnce();
    expect(screen.queryByRole("menu")).toBeNull();
  });
});
