import { fireEvent, render, screen } from "@testing-library/react";
import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it, vi } from "vitest";
import { AssistantMessage } from "./assistant-message";
import { AssistantInput } from "./assistant-input";
import type { AssistantMessageOut } from "./types";

const css = readFileSync(path.resolve(__dirname, "../../app/globals.css"), "utf8");

const msg = (over: Partial<AssistantMessageOut>): AssistantMessageOut =>
  ({ id: "m1", role: "assistant", content: "", blocks: [], created_at: "2026-12-20T10:00:00Z", ...over }) as AssistantMessageOut;

describe("the assistant's chat turn", () => {
  it("leads the assistant's turn with its glyph, and the recruiter's turn with none", () => {
    const assistant = render(<AssistantMessage message={msg({ blocks: [{ type: "text", content: "Arjun and Suresh do." }] })} />);
    expect(assistant.container.querySelector(".assistant-turn > .assistant-glyph")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByText("Arjun and Suresh do.")).toBeInTheDocument();
    assistant.unmount();
    const me = render(<AssistantMessage message={msg({ role: "user", content: "Who meets every must-have?" })} />);
    expect(me.container.querySelector(".assistant-glyph")).toBeNull();
  });

  it("runs the working line only while the reply is being written, and drops it when the stream ends", () => {
    // Nothing yet: the progress words and the line.
    const { container, rerender } = render(<AssistantMessage message={msg({})} pending="Reading the candidates…" />);
    expect(screen.getByRole("status")).toHaveTextContent("Reading the candidates…");
    expect(container.querySelector(".assistant-working-line")).not.toBeNull();
    // Words arriving while it still streams: the line stays above them.
    rerender(<AssistantMessage message={msg({ blocks: [{ type: "text", content: "Arjun" }] })} pending="Working on it…" />);
    expect(container.querySelector(".assistant-working-line + .assistant-reply")).not.toBeNull();
    // The stream is done (`pending` is null): no line.
    rerender(<AssistantMessage message={msg({ blocks: [{ type: "text", content: "Arjun and Suresh do." }] })} pending={null} />);
    expect(container.querySelector(".assistant-working-line")).toBeNull();
  });
});

describe("the composer's button is Ask the assistant's", () => {
  it("is an evergreen button, and sends what was typed", () => {
    const onSend = vi.fn();
    render(<AssistantInput onSend={onSend} disabled={false} />);
    const send = screen.getByRole("button", { name: "Send" });
    expect(send).toHaveClass("assistant-send");
    expect(css).toMatch(/\.assistant-send[^{]*\{[^}]*background: var\(--action\)/);
    fireEvent.change(screen.getByRole("textbox", { name: "Ask the assistant" }), { target: { value: "Who needs me?" } });
    fireEvent.click(send);
    expect(onSend).toHaveBeenCalledWith("Who needs me?");
  });
});

vi.mock("./hooks/use-assistant-chat", () => ({
  useAssistantChat: () => ({ state: { messages: [], isStreaming: false, isHydrating: false, error: null, progress: null }, sendMessage: vi.fn(), scrollRef: { current: null }, startNewChat: vi.fn() }),
}));

describe("Ask the assistant", () => {
  it("is a white button with an evergreen edge, never competing with the page's main action", async () => {
    const { AssistantPanel } = await import("./assistant-panel");
    render(<AssistantPanel hiringGoalId="g1" />);
    const ask = screen.getByRole("button", { name: "Ask the assistant about this role" });
    expect(ask).toHaveClass("assistant-ai-fab");
    expect(css).toMatch(/\.assistant-ai-fab \{[^}]*border: 1px solid var\(--action\);[^}]*background: var\(--panel\)/);
  });
});
