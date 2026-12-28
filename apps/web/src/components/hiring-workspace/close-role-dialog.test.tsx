import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { CloseRoleDialog } from "./close-role-dialog";

const closed = { id: "g1", status: "closed" } as api.HiringGoalOut;
const person = (name: string, id: string) => ({ application_id: id, name });

function open(check: api.CloseCheck) {
  vi.spyOn(api, "getCloseCheck").mockResolvedValue(check);
  const props = { hiringGoalId: "g1", isOpen: true, onCancel: vi.fn(), onClosed: vi.fn(), onOpenCandidate: vi.fn() };
  render(<CloseRoleDialog {...props} />);
  return props;
}

describe("CloseRoleDialog (B-02, F-17)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("closes a filled role, naming who filled it", async () => {
    const close = vi.spyOn(api, "closeHiringGoal").mockResolvedValue(closed);
    const props = open({ hired: [person("Asha Rao", "a1")], loose_ends: [] });
    expect(await screen.findByLabelText(/Filled by Asha Rao/)).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Close role" }));
    await waitFor(() => expect(props.onClosed).toHaveBeenCalledWith(closed));
    expect(close).toHaveBeenCalledWith("g1", { outcome: "filled", reason: "", acknowledge_loose_ends: false });
  });

  it("can't be called filled when nobody is hired, and asks why it stopped", async () => {
    const close = vi.spyOn(api, "closeHiringGoal").mockResolvedValue(closed);
    open({ hired: [], loose_ends: [] });
    expect(await screen.findByLabelText(/Filled/)).toBeDisabled();
    expect(screen.getByText(/mark them as hired first/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close role" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Why did it stop/), { target: { value: "Budget cut" } });
    fireEvent.click(screen.getByRole("button", { name: "Close role" }));
    await waitFor(() => expect(close).toHaveBeenCalledWith("g1", { outcome: "stopped", reason: "Budget cut", acknowledge_loose_ends: false }));
  });

  it("names everyone left hanging before it closes", async () => {
    const close = vi.spyOn(api, "closeHiringGoal").mockResolvedValue(closed);
    const props = open({
      hired: [person("Asha Rao", "a1")],
      loose_ends: [{ kind: "not_told", label: "1 person marked not progressing hasn't been told", people: [person("Vikram Shah", "a2")] }],
    });
    fireEvent.click(await screen.findByRole("button", { name: "Vikram Shah" }));
    expect(props.onOpenCandidate).toHaveBeenCalledWith("a2");
    fireEvent.click(screen.getByRole("button", { name: "Close anyway" }));
    await waitFor(() => expect(close).toHaveBeenCalledWith("g1", { outcome: "filled", reason: "", acknowledge_loose_ends: true }));
  });

  it("drafts the rejection emails for approval; it sends nothing", async () => {
    const draft = vi.spyOn(api, "draftRejections").mockResolvedValue({} as never);
    const approve = vi.spyOn(api, "approveMessages");
    open({ hired: [], loose_ends: [{ kind: "not_told", label: "1 person marked not progressing hasn't been told", people: [person("Vikram Shah", "a2")] }] });
    fireEvent.click(await screen.findByRole("button", { name: /Draft their rejection email/ }));
    await waitFor(() => expect(draft).toHaveBeenCalledWith("g1", ["a2"]));
    expect(await screen.findByText(/waiting for your approval/i)).toBeInTheDocument();
    expect(api.getCloseCheck).toHaveBeenCalledTimes(2);
    expect(approve).not.toHaveBeenCalled();
  });

  it("offers to draft 'position filled' emails for everyone still undecided (problem 9)", async () => {
    const close = vi.spyOn(api, "closeHiringGoal").mockResolvedValue(closed);
    const approve = vi.spyOn(api, "approveMessages");
    open({
      hired: [person("Asha Rao", "a1")],
      loose_ends: [{ kind: "undecided", label: "2 people have no final decision", people: [person("Bala", "a2"), person("Chitra", "a3")] }],
    });
    const offer = await screen.findByLabelText(/draft emails telling them the position is filled.*I approve each one/i);
    expect(offer).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Close anyway" }));
    await waitFor(() => expect(close).toHaveBeenLastCalledWith("g1", expect.objectContaining({ draft_role_closed_emails: true })));
    fireEvent.click(offer);
    fireEvent.click(screen.getByRole("button", { name: "Close anyway" }));
    await waitFor(() => expect(close).toHaveBeenLastCalledWith("g1", expect.objectContaining({ draft_role_closed_emails: false })));
    expect(approve).not.toHaveBeenCalled();
  });

  it("says so when it can't check, and doesn't offer to close blind", async () => {
    vi.spyOn(api, "getCloseCheck").mockRejectedValue(new Error("Request failed (500)"));
    render(<CloseRoleDialog hiringGoalId="g1" isOpen onCancel={vi.fn()} onClosed={vi.fn()} onOpenCandidate={vi.fn()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Request failed (500)");
    expect(screen.getByRole("button", { name: "Close role" })).toBeDisabled();
  });
});

describe("People who already have a drafted email (recruiter run, finding 203)", () => {
  const five = [person("Bala", "a2"), person("Chitra", "a3")];
  const told = { kind: "not_told", label: "2 people marked not progressing haven't been told", people: five };

  it("doesn't offer to draft for people whose email is already drafted", async () => {
    open({ hired: [], loose_ends: [told, { kind: "message_open", label: "2 emails are drafted or didn't send", people: five }] });
    await screen.findByText(told.label);
    expect(screen.queryByRole("button", { name: /Draft their rejection email/ })).toBeNull();
  });

  it("drafts only for the ones without", async () => {
    const draft = vi.spyOn(api, "draftRejections").mockResolvedValue({ drafts: [], skipped: [] } as never);
    open({ hired: [], loose_ends: [told, { kind: "message_open", label: "1 email is drafted or didn't send", people: [five[0]] }] });
    fireEvent.click(await screen.findByRole("button", { name: "Draft their rejection email" }));
    await waitFor(() => expect(draft).toHaveBeenCalledWith("g1", ["a3"]));
  });
});
