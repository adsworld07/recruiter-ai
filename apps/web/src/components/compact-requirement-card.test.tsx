import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import React from "react";
import { CompactRequirementCard } from "./compact-requirement-card";

describe("CompactRequirementCard Component", () => {
  const baseReq = {
    id: "req-1",
    stable_id: "stable-1",
    name: "Python & FastAPI Backend Engineering",
    description: "Has strong background in building backend services using Python and FastAPI.",
    importance: "must_have",
    why_it_matters: "Core tech stack",
    source: "explicit",
  };

  it("renders non-editing view with accessible edit buttons and min 36px height", () => {
    const onEdit = vi.fn();
    const onRemove = vi.fn();
    const onChangeImportance = vi.fn();

    render(
      <CompactRequirementCard
        req={baseReq}
        isEditing={false}
        onEdit={onEdit}
        onCancel={vi.fn()}
        onSave={vi.fn()}
        onRemove={onRemove}
        onChangeImportance={onChangeImportance}
      />
    );

    expect(screen.getByText("Python & FastAPI Backend Engineering")).toBeDefined();
    const editBtn = screen.getByRole("button", { name: "Edit Python & FastAPI Backend Engineering" });
    expect(editBtn).toBeDefined();
    expect(editBtn.style.minHeight).toBe("36px");

    const moveBtn = screen.getByRole("button", { name: "Move Python & FastAPI Backend Engineering to nice-to-haves" });
    expect(moveBtn).toBeDefined();
    expect(moveBtn.style.minHeight).toBe("36px");

    // Click edit
    fireEvent.click(editBtn);
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  it("supports keyboard Enter key on the card to begin editing", () => {
    const onEdit = vi.fn();

    render(
      <CompactRequirementCard
        req={baseReq}
        isEditing={false}
        onEdit={onEdit}
        onCancel={vi.fn()}
        onSave={vi.fn()}
        onRemove={vi.fn()}
        onChangeImportance={vi.fn()}
      />
    );

    const card = screen.getByTestId("compact-requirement-card-view");
    fireEvent.keyDown(card, { key: "Enter" });
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  it("saves changes when clicking Save or pressing Enter on characteristic name input", () => {
    const onSave = vi.fn();

    render(
      <CompactRequirementCard
        req={baseReq}
        isEditing={true}
        onEdit={vi.fn()}
        onCancel={vi.fn()}
        onSave={onSave}
        onRemove={vi.fn()}
        onChangeImportance={vi.fn()}
      />
    );

    const nameInput = screen.getByTestId("requirement-name-input") as HTMLInputElement;
    fireEvent.change(nameInput, { target: { value: "Updated Python Specialist" } });

    // Press Enter to save
    fireEvent.keyDown(nameInput, { key: "Enter" });
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Updated Python Specialist",
      })
    );
  });

  it("cancels immediately when no unsaved changes exist", () => {
    const onCancel = vi.fn();

    render(
      <CompactRequirementCard
        req={baseReq}
        isEditing={true}
        onEdit={vi.fn()}
        onCancel={onCancel}
        onSave={vi.fn()}
        onRemove={vi.fn()}
        onChangeImportance={vi.fn()}
      />
    );

    const cancelBtn = screen.getByTestId("cancel-edit-btn");
    fireEvent.click(cancelBtn);
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("prompts with discard confirmation when changes are unsaved, preventing accidental data loss", () => {
    const onCancel = vi.fn();

    render(
      <CompactRequirementCard
        req={baseReq}
        isEditing={true}
        onEdit={vi.fn()}
        onCancel={onCancel}
        onSave={vi.fn()}
        onRemove={vi.fn()}
        onChangeImportance={vi.fn()}
      />
    );

    const nameInput = screen.getByTestId("requirement-name-input");
    fireEvent.change(nameInput, { target: { value: "Heavily modified requirement" } });

    // Click cancel while dirty
    const cancelBtn = screen.getByTestId("cancel-edit-btn");
    fireEvent.click(cancelBtn);

    // Verify onCancel is NOT called immediately
    expect(onCancel).not.toHaveBeenCalled();

    // Verify discard confirmation banner appears
    expect(screen.getByTestId("discard-confirm-banner")).toBeDefined();
    expect(screen.getByText("Unsaved changes. Discard?")).toBeDefined();

    // Clicking "Keep editing" keeps editor open
    const keepBtn = screen.getByTestId("keep-editing-btn");
    fireEvent.click(keepBtn);
    expect(screen.queryByTestId("discard-confirm-banner")).toBeNull();
    expect(onCancel).not.toHaveBeenCalled();

    // Pressing Escape while dirty triggers discard confirmation again
    const editor = screen.getByTestId("compact-requirement-card-editor");
    fireEvent.keyDown(editor, { key: "Escape" });
    expect(screen.getByTestId("discard-confirm-banner")).toBeDefined();

    // Clicking "Discard" confirms discard and calls onCancel
    const discardBtn = screen.getByTestId("confirm-discard-btn");
    fireEvent.click(discardBtn);
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});

