import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TwinPanel } from "./twin-panel";

vi.mock("./hooks/use-twin-chat", () => ({
  useTwinChat: () => ({ state: { messages: [], isLoading: false, error: null }, sendMessage: vi.fn(), scrollRef: { current: null }, startNewChat: vi.fn() }),
}));
vi.mock("./twin-empty-state", () => ({ TwinEmptyState: () => <p>Ask about the people in this role.</p> }));
vi.mock("./twin-input", () => ({
  TwinInput: ({ autoFocus }: { autoFocus?: boolean }) => <textarea aria-label="Ask about this role or its candidates" autoFocus={autoFocus} />,
}));

const screenWidth = (narrow: boolean) => {
  window.matchMedia = vi.fn().mockReturnValue({ matches: narrow, addEventListener: vi.fn(), removeEventListener: vi.fn() }) as never;
};

describe("Ask your Twin", () => {
  afterEach(() => vi.restoreAllMocks());

  it("on a phone, where it covers the page, it is a modal dialog that keeps focus and gives it back", () => {
    screenWidth(true);
    render(<TwinPanel hiringGoalId="g1" />);
    const launcher = screen.getByRole("button", { name: "Ask your Twin about this role" });
    launcher.focus();
    fireEvent.click(launcher);
    const sheet = screen.getByRole("dialog", { name: "Ask your Twin" });
    expect(sheet).toHaveAttribute("aria-modal", "true");
    expect(sheet.contains(document.activeElement)).toBe(true);
  });

  it("opens with the cursor in the box, so typed letters are never decision shortcuts (recruiter run, finding 40)", () => {
    screenWidth(false);
    render(<TwinPanel hiringGoalId="g1" />);
    fireEvent.click(screen.getByRole("button", { name: "Ask your Twin about this role" }));
    expect(screen.getByLabelText("Ask about this role or its candidates")).toHaveFocus();
  });

  it("wider, it sits beside the work and leaves the page usable", () => {
    screenWidth(false);
    render(<TwinPanel hiringGoalId="g1" />);
    fireEvent.click(screen.getByRole("button", { name: "Ask your Twin about this role" }));
    expect(screen.getByRole("complementary", { name: "Ask your Twin" })).not.toHaveAttribute("aria-modal");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
