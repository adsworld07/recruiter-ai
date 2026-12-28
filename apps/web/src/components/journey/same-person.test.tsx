/** Recruiter run, 23 Dec 2026: one person on a role twice, with no link between the entries and no quiet way to close one. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { SamePerson } from "./same-person";
import { CandidateActionBar } from "./candidate-action-bar";

afterEach(() => vi.restoreAllMocks());
const other: api.SamePersonEntry = { application_id: "b", hiring_goal_id: "g", name: "Rahul Menon", role_title: "Backend", same_role: true,
  matched_on: "email", standing: "Shortlisted", going_on: true };

it("links to the other entry, and closes this one without telling anyone", async () => {
  const record = vi.spyOn(api, "recordDecision").mockResolvedValue({} as never);
  const changed = vi.fn();
  render(<SamePerson applicationId="a" entries={[other]} decided={null} onChanged={changed} />);
  expect(screen.getByText(/Probably the same person/)).toHaveTextContent("Shortlisted on this role, with the same email address");
  expect(screen.getByRole("link", { name: "Open the other entry" })).toHaveAttribute("href", "/goals/g?tab=candidates&candidate=b");
  fireEvent.click(screen.getByRole("button", { name: "Close this entry" }));
  await waitFor(() => expect(record).toHaveBeenCalledWith("a", expect.objectContaining({ action: "reject", reason: expect.stringMatching(/Same person/) })));
  expect(changed).toHaveBeenCalled();
});

it("offers no closing for someone on another role, or once this entry is closed", () => {
  const { rerender } = render(<SamePerson applicationId="a" entries={[{ ...other, same_role: false }]} decided={null} onChanged={vi.fn()} />);
  expect(screen.getByText(/Probably the same person/)).toHaveTextContent("Backend");
  expect(screen.queryByRole("button")).toBeNull();
  rerender(<SamePerson applicationId="a" entries={[other]} decided="reject" onChanged={vi.fn()} />);
  expect(screen.queryByRole("button")).toBeNull();
});

it("only the entry that is behind can be closed: the shortlisted one isn't offered for closing", () => {
  render(<SamePerson applicationId="a" entries={[{ ...other, standing: "Not decided yet" }]} decided="advance" onChanged={vi.fn()} />);
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.getByRole("link", { name: "Open the other entry" })).toBeInTheDocument();
});

it("turning down a spare entry doesn't lead on to an email to the same address", async () => {
  vi.spyOn(api, "listDecisions").mockResolvedValue([]);
  vi.spyOn(api, "recordDecision").mockResolvedValue({} as never);
  const preview = vi.spyOn(api, "previewMessage");
  render(<CandidateActionBar applicationId="a" candidateName="Rahul Menon" spare onChanged={vi.fn()} onScheduleInterview={vi.fn()} onWriteEmail={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: /Not progressing/ }));
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Older copy" } });
  fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter", metaKey: true });
  expect(await screen.findByText(/Nothing was sent to Rahul: their other entry is still going on/)).toBeInTheDocument();
  expect(preview).not.toHaveBeenCalled();
});
