/// <reference types="@testing-library/jest-dom" />
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { AssistantEmptyState } from "./assistant-empty-state";

describe("AssistantEmptyState", () => {
  it("offers questions about candidates once someone has been read", () => {
    render(<AssistantEmptyState onSuggest={() => {}} />);
    expect(screen.getByRole("button", { name: "Who are the strongest candidates?" })).toBeInTheDocument();
  });

  it("only offers answerable questions while the role has no candidates", () => {
    const onSuggest = vi.fn();
    render(<AssistantEmptyState onSuggest={onSuggest} hasCandidates={false} />);
    expect(screen.queryByRole("button", { name: "Who are the strongest candidates?" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Compare my top candidates" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Source candidates on LinkedIn or Naukri" }));
    expect(onSuggest).toHaveBeenCalledWith("Source candidates on LinkedIn or Naukri");
  });
});
