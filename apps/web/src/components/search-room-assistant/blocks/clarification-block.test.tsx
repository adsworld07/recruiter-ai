/// <reference types="@testing-library/jest-dom" />
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AssistantBlockRenderer } from "./renderer";

const block = {
  type: "clarification" as const,
  message: "Two people are called Olivia Bennett. Which one?",
  suggestions: ["Olivia Bennett (olivia.pdf)", "Olivia Bennett (cv-2.pdf)"],
  sends: ["shortlist Olivia Bennett (olivia.pdf)", "shortlist Olivia Bennett (cv-2.pdf)"],
};

describe("a choice the assistant offers (recruiter run, findings 106 and 115)", () => {
  it("pressing it sends the whole request, not just the name", () => {
    const onSend = vi.fn();
    render(<AssistantBlockRenderer blocks={[block]} onSend={onSend} />);
    fireEvent.click(screen.getByRole("button", { name: "Olivia Bennett (cv-2.pdf)" }));
    expect(onSend).toHaveBeenCalledWith("shortlist Olivia Bennett (cv-2.pdf)");
  });

  it("an older saved question, with no request kept, sends the words on the button", () => {
    const onSend = vi.fn();
    render(<AssistantBlockRenderer blocks={[{ ...block, sends: undefined }]} onSend={onSend} />);
    fireEvent.click(screen.getByRole("button", { name: "Olivia Bennett (olivia.pdf)" }));
    expect(onSend).toHaveBeenCalledWith("Olivia Bennett (olivia.pdf)");
  });

  it("where nothing can be sent, the choices are not buttons that do nothing", () => {
    render(<AssistantBlockRenderer blocks={[block]} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("Olivia Bennett (olivia.pdf)")).toBeInTheDocument();
  });
});
