import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { EDIT_EMAIL_EVENT, EmailLine } from "./email-line";

describe("EmailLine", () => {
  it("corrects the address, says nothing was sent and what came back to draft", async () => {
    const spy = vi.spyOn(api, "correctCandidateEmail").mockResolvedValue({ email: "asha.new@example.com", changed: true, redrafted: 1 });
    const onSaved = vi.fn();
    render(<EmailLine applicationId="a1" email="asha@example.com" missing="No email" onSaved={onSaved} />);
    fireEvent.click(screen.getByRole("button", { name: "Change email" }));
    expect(screen.getByText(/Nothing is sent when you save/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "asha.new@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(spy).toHaveBeenCalledWith("a1", "asha.new@example.com");
    expect(onSaved.mock.calls[0][0]).toBe("Saved. 1 unsent email is back as a draft to asha.new@example.com, waiting for your approval.");
  });

  it("offers to add an email when the resume had none", () => {
    render(<EmailLine applicationId="a1" email={null} missing="No email on the resume" onSaved={vi.fn()} />);
    expect(screen.getByText(/No email on the resume/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add email" })).toBeInTheDocument();
  });

  it("a file that named nobody: their name and email are typed in one go", async () => {
    const named = vi.spyOn(api, "setCandidateName").mockResolvedValue({ name: "Farhan Qureshi", changed: true });
    const emailed = vi.spyOn(api, "correctCandidateEmail").mockResolvedValue({ email: "farhan@example.com", changed: true, redrafted: 0 });
    const onSaved = vi.fn();
    render(<EmailLine applicationId="a1" email={null} missing="No email on the resume" nameMissing onSaved={onSaved} />);
    fireEvent.click(screen.getByRole("button", { name: "Add name and email" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Farhan Qureshi" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "farhan@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith("Saved. I'll use farhan@example.com from now on."));
    expect(named).toHaveBeenCalledWith("a1", "Farhan Qureshi");
    expect(emailed).toHaveBeenCalledWith("a1", "farhan@example.com");
  });

  it("only the name is enough", async () => {
    vi.spyOn(api, "setCandidateName").mockResolvedValue({ name: "Farhan Qureshi", changed: true });
    const emailed = vi.spyOn(api, "correctCandidateEmail").mockClear();
    const onSaved = vi.fn();
    render(<EmailLine applicationId="a1" email={null} missing="No email on the resume" nameMissing onSaved={onSaved} />);
    fireEvent.click(screen.getByRole("button", { name: "Add name and email" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Farhan Qureshi" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith("Saved."));
    expect(emailed).not.toHaveBeenCalled();
  });

  it("a new address that the server says it already has was saved the first time", async () => {
    // Recruiter run 81: the first save was slow, a second one answered "no change".
    vi.spyOn(api, "correctCandidateEmail").mockResolvedValue({ email: "asha.new@example.com", changed: false, redrafted: 0 });
    const onSaved = vi.fn();
    render(<EmailLine applicationId="a1" email={null} missing="No email" onSaved={onSaved} />);
    fireEvent.click(screen.getByRole("button", { name: "Add email" }));
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "asha.new@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith("Saved. I'll use asha.new@example.com from now on."));
  });

  it("opens when a bounce asks the recruiter to check the address, and shows a refusal plainly", async () => {
    vi.spyOn(api, "correctCandidateEmail").mockRejectedValue(new Error("That address is already on Ravi Other's record."));
    render(<EmailLine applicationId="a1" email="asha@example.com" missing="No email" onSaved={vi.fn()} />);
    act(() => { window.dispatchEvent(new Event(EDIT_EMAIL_EVENT)); });
    expect(screen.getByLabelText("Email")).toHaveFocus();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ravi@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already on Ravi Other's record");
  });
});
