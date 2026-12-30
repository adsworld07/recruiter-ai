/// <reference types="@testing-library/jest-dom" />
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AssistantInput } from "./assistant-input";

describe("the chat box (recruiter run, finding 40)", () => {
  it("can be typed in while the assistant is answering; only sending waits", () => {
    const onSend = vi.fn();
    const { rerender } = render(<AssistantInput onSend={onSend} disabled />);
    const box = screen.getByLabelText("Ask the assistant");
    expect(box).toBeEnabled();
    fireEvent.change(box, { target: { value: "and who is next?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
    expect(box).toHaveValue("and who is next?");
    rerender(<AssistantInput onSend={onSend} disabled={false} />);
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).toHaveBeenCalledWith("and who is next?");
  });

  it("takes the cursor when asked to", () => {
    render(<AssistantInput onSend={vi.fn()} disabled={false} autoFocus />);
    expect(screen.getByLabelText("Ask the assistant")).toHaveFocus();
  });
});
