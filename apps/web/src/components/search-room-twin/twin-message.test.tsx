import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TwinMessage } from "./twin-message";
import { TwinInput } from "./twin-input";
import type { TwinMessageOut } from "./types";

const msg = (over: Partial<TwinMessageOut>): TwinMessageOut =>
  ({ id: "m1", role: "assistant", content: "", blocks: [], created_at: "2026-12-20T10:00:00Z", ...over }) as TwinMessageOut;

describe("the Twin's chat turn (D59)", () => {
  it("leads the Twin's turn with its glyph, and the recruiter's turn with none", () => {
    const twin = render(<TwinMessage message={msg({ blocks: [{ type: "text", content: "Arjun and Suresh do." }] })} />);
    expect(twin.container.querySelector(".twin-turn > .twin-glyph")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByText("Arjun and Suresh do.")).toBeInTheDocument();
    twin.unmount();
    const me = render(<TwinMessage message={msg({ role: "user", content: "Who meets every must-have?" })} />);
    expect(me.container.querySelector(".twin-glyph")).toBeNull();
  });

  it("runs the working line only while the reply is being written, and drops it when the stream ends", () => {
    // Nothing yet: the progress words and the line.
    const { container, rerender } = render(<TwinMessage message={msg({})} pending="Reading the candidates…" />);
    expect(screen.getByRole("status")).toHaveTextContent("Reading the candidates…");
    expect(container.querySelector(".twin-working-line")).not.toBeNull();
    // Words arriving while it still streams: the line stays above them.
    rerender(<TwinMessage message={msg({ blocks: [{ type: "text", content: "Arjun" }] })} pending="Working on it…" />);
    expect(container.querySelector(".twin-working-line + .twin-reply")).not.toBeNull();
    // The stream is done (`pending` is null): no line.
    rerender(<TwinMessage message={msg({ blocks: [{ type: "text", content: "Arjun and Suresh do." }] })} pending={null} />);
    expect(container.querySelector(".twin-working-line")).toBeNull();
  });
});

describe("the composer's button is Ask your Twin's (D59)", () => {
  it("is ink inside the Twin Light ring, and sends what was typed", () => {
    const onSend = vi.fn();
    render(<TwinInput onSend={onSend} disabled={false} />);
    const send = screen.getByRole("button", { name: "Send" });
    expect(send).toHaveClass("twin-send", "twin-ask");
    fireEvent.change(screen.getByRole("textbox", { name: "Ask your Twin" }), { target: { value: "Who needs me?" } });
    fireEvent.click(send);
    expect(onSend).toHaveBeenCalledWith("Who needs me?");
  });
});

vi.mock("./hooks/use-twin-chat", () => ({
  useTwinChat: () => ({ state: { messages: [], isStreaming: false, isHydrating: false, error: null, progress: null }, sendMessage: vi.fn(), scrollRef: { current: null }, startNewChat: vi.fn() }),
}));

describe("Ask your Twin (D59)", () => {
  it("is an ink button inside the Twin Light ring, never a gradient fill", async () => {
    const { TwinPanel } = await import("./twin-panel");
    render(<TwinPanel hiringGoalId="g1" />);
    const ask = screen.getByRole("button", { name: "Ask your Twin about this role" });
    expect(ask).toHaveClass("twin-ai-fab", "twin-ask");
  });
});
