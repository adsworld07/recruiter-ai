import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { AcknowledgementDialog } from "./acknowledgement-dialog";

const off: api.Acknowledgement = { enabled: false, subject: "We have your application", body: "Hi [first name],\n\nThank you.", approved_by: null, approved_at: null, names_role: true };

describe("the email every applicant gets (B-08)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("is off until these exact words are approved", async () => {
    vi.spyOn(api, "getAcknowledgement").mockResolvedValue(off);
    const save = vi.spyOn(api, "saveAcknowledgement").mockResolvedValue({ ...off, enabled: true });
    const onClose = vi.fn();
    render(<AcknowledgementDialog hiringGoalId="g1" onClose={onClose} />);
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "Hi [first name],\n\nGot it." } });
    expect(screen.getByText(/Hi Asha,/)).toBeInTheDocument(); // what one applicant would read
    fireEvent.click(screen.getByRole("button", { name: "Approve and send to everyone who applies" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(save).toHaveBeenCalledWith("g1", { enabled: true, subject: "We have your application", body: "Hi [first name],\n\nGot it." });
  });

  it("can be turned off, and says when the role's title no longer matches", async () => {
    vi.spyOn(api, "getAcknowledgement").mockResolvedValue({ ...off, enabled: true, approved_by: "Rina", names_role: false });
    const save = vi.spyOn(api, "saveAcknowledgement").mockResolvedValue(off);
    render(<AcknowledgementDialog hiringGoalId="g1" onClose={vi.fn()} />);
    expect(await screen.findByText(/Approved by Rina/)).toBeInTheDocument();
    expect(screen.getByText(/doesn't mention the role's current title/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Stop sending" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith("g1", expect.objectContaining({ enabled: false })));
  });
});
