/// <reference types="@testing-library/jest-dom" />
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TwinInput } from "./twin-input";

describe("the chat box (recruiter run, finding 40)", () => {
  it("can be typed in while the Twin is answering; only sending waits", () => {
    const onSend = vi.fn();
    const { rerender } = render(<TwinInput onSend={onSend} disabled />);
    const box = screen.getByLabelText("Ask your Twin");
    expect(box).toBeEnabled();
    fireEvent.change(box, { target: { value: "and who is next?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
    expect(box).toHaveValue("and who is next?");
    rerender(<TwinInput onSend={onSend} disabled={false} />);
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onSend).toHaveBeenCalledWith("and who is next?");
  });

  it("takes the cursor when asked to", () => {
    render(<TwinInput onSend={vi.fn()} disabled={false} autoFocus />);
    expect(screen.getByLabelText("Ask your Twin")).toHaveFocus();
  });
});
