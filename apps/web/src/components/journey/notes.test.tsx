/// <reference types="@testing-library/jest-dom" />
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { Notes, noteTitle } from "./feedback-panel";

vi.mock("@/lib/api", () => ({ listNotes: vi.fn(), createNote: vi.fn() }));

it("shows a short note as it is, and folds a long one", async () => {
  const note = (id: string, body: string) =>
    ({ id, title: `Note ${id}`, body, kind: "note", source_label: "Written by a teammate" }) as api.InterviewNoteOut;
  vi.mocked(api.listNotes).mockResolvedValue([note("a", "Prefers Pune"), note("b", "x".repeat(400))]);
  render(<Notes applicationId="1" interviews={[]} />);
  expect((await screen.findByText("Prefers Pune")).closest("details")).toBeNull();
  expect(screen.getByText("x".repeat(400)).closest("details")).not.toHaveAttribute("open");
});

it("problem 6: can open with the note form showing", async () => {
  vi.mocked(api.listNotes).mockResolvedValue([]);
  render(<Notes applicationId="1" interviews={[]} startAdding />);
  expect(await screen.findByLabelText("Title (optional)")).toBeInTheDocument();
});

it("a note needs no title: Save works on the words alone, and the title is their start", async () => {
  vi.mocked(api.listNotes).mockResolvedValue([]);
  vi.mocked(api.createNote).mockResolvedValue({} as never);
  render(<Notes applicationId="1" interviews={[]} startAdding />);
  const save = await screen.findByRole("button", { name: "Save" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Notes"), { target: { value: "Counter-offer at 40 LPA. PayNest matched at 41 LPA; he decides by Tuesday." } });
  expect(save).toBeEnabled();
  fireEvent.click(save);
  await waitFor(() => expect(api.createNote).toHaveBeenCalledWith("1", expect.objectContaining({ title: "Counter-offer at 40 LPA. PayNest matched at 41 LPA; he…" })));
});

it("a typed title is kept as it is", () => {
  expect(noteTitle("  Offer call  ", "anything")).toBe("Offer call");
  expect(noteTitle("", "Short note\nsecond line")).toBe("Short note");
});
