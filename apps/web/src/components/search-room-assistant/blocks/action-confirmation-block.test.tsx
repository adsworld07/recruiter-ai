/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { ActionConfirmationBlock } from "./action-confirmation-block";
import * as api from "@/lib/api";
import { onPeopleChanged } from "@/lib/messages-events";

vi.mock("@/lib/api", () => ({ executeAssistantAction: vi.fn(), dismissAssistantAction: vi.fn(() => Promise.resolve({ status: "dismissed" })) }));

describe("ActionConfirmationBlock (G-17)", () => {
  it("shows the exact action and records it only on confirm", async () => {
    vi.mocked(api.executeAssistantAction).mockResolvedValue({ status: "recorded", decision: {} as api.DecisionOut });
    render(
      <ActionConfirmationBlock
        hiringGoalId="g1"
        block={{
          type: "action_confirmation",
          action_type: "update_stage",
          candidate_id: "c1",
          application_id: "a1",
          candidate_name: "Asha Testcase",
          action_payload: { action: "reject", reason: "not a fit" },
          reasoning: "Nothing changes until you confirm.",
        }}
      />,
    );
    expect(screen.getByText(/Mark as not progressing \(internal only\)/)).toBeInTheDocument();
    expect(api.executeAssistantAction).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Confirm"));
    await waitFor(() =>
      expect(api.executeAssistantAction).toHaveBeenCalledWith("g1", {
        candidate_id: "c1",
        application_id: "a1",
        action_type: "update_stage",
        action_payload: { action: "reject", reason: "not a fit" },
      }),
    );
    expect(await screen.findByText(/Marked Asha Testcase not progressing/)).toBeInTheDocument();
  });

  it("'Not now' records nothing and says so", () => {
    render(
      <ActionConfirmationBlock
        hiringGoalId="g1"
        block={{
          type: "action_confirmation",
          action_type: "add_note",
          candidate_id: "c2",
          application_id: "a2",
          candidate_name: "Vikram Testcase",
          action_payload: { note: "Ask about Airflow." },
          reasoning: "Airflow isn't established.",
        }}
      />,
    );
    expect(screen.getByText("Ask about Airflow.")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Not now"));
    expect(screen.getByText(/Nothing was recorded for Vikram Testcase/)).toBeInTheDocument();
    expect(screen.queryByText("Confirm")).toBeNull();
  });

  it("says where a saved note went, and never calls it a decision", async () => {
    vi.mocked(api.executeAssistantAction).mockResolvedValue({ status: "recorded" } as never);
    render(
      <ActionConfirmationBlock
        hiringGoalId="g1"
        block={{
          type: "action_confirmation",
          action_type: "add_note",
          candidate_id: "c2",
          application_id: "a2",
          candidate_name: "Vikram Testcase",
          action_payload: { note: "Prefers remote." },
          reasoning: "Nothing is saved until you confirm.",
        }}
      />,
    );
    fireEvent.click(screen.getByText("Confirm"));
    expect(await screen.findByText(/Note saved/)).toHaveTextContent("Vikram Testcase");
    expect(screen.queryByText(/Decision recorded/)).toBeNull();
  });

  describe("a decision card (recruiter run, findings 102, 104 and 105)", () => {
    const shortlist = {
      type: "action_confirmation" as const, action_type: "update_stage" as const, candidate_id: "c1", application_id: "a1",
      candidate_name: "Grace Adeyemi", action_payload: { action: "advance", reason: "" }, reasoning: "Nothing changes until you confirm.",
    };

    it("says Shortlist, as the button does, and takes a reason in my own words", async () => {
      vi.mocked(api.executeAssistantAction).mockClear().mockResolvedValue({ status: "recorded" } as never);
      const heard = vi.fn();
      const stop = onPeopleChanged(heard);
      render(<ActionConfirmationBlock hiringGoalId="g1" messageId="m1" index={0} block={shortlist} />);
      expect(screen.getByText(/^Shortlist/)).toHaveTextContent("Shortlist Grace Adeyemi");
      fireEvent.change(screen.getByLabelText(/Why\?/), { target: { value: "Two years over target" } });
      fireEvent.click(screen.getByText("Confirm"));
      expect(await screen.findByText(/Shortlisted Grace Adeyemi\./)).toHaveTextContent("undo");
      expect(api.executeAssistantAction).toHaveBeenCalledWith("g1", expect.objectContaining({
        action_payload: { action: "advance", reason: "Two years over target" },
      }));
      // The list behind the chat reads itself again.
      expect(heard).toHaveBeenCalledTimes(1);
      stop();
    });

    it("a reason already given is shown, not asked for again", () => {
      render(<ActionConfirmationBlock hiringGoalId="g1" block={{ ...shortlist, action_payload: { action: "hold", reason: "waiting for budget" } }} />);
      expect(screen.getByText(/waiting for budget/)).toBeInTheDocument();
      expect(screen.queryByLabelText(/Why\?/)).toBeNull();
    });
  });

  const card = {
    type: "action_confirmation" as const, action_type: "add_note" as const, candidate_id: "c2", application_id: "a2",
    candidate_name: "Vikram Testcase", action_payload: { note: "Prefers remote." }, reasoning: "Nothing is saved until you confirm.",
  };

  it("B5: names the saved card it answers, and a reopened chat doesn't ask again", async () => {
    vi.clearAllMocks();
    vi.mocked(api.executeAssistantAction).mockResolvedValue({ status: "recorded" });
    const { unmount } = render(<ActionConfirmationBlock hiringGoalId="g1" messageId="m1" index={1} block={card} />);
    fireEvent.click(screen.getByText("Confirm"));
    await screen.findByText(/Note saved/);
    expect(api.executeAssistantAction).toHaveBeenCalledWith("g1", expect.objectContaining({ message_id: "m1", block_index: 1 }));
    unmount();
    render(<ActionConfirmationBlock hiringGoalId="g1" messageId="m1" index={1} block={{ ...card, outcome: "recorded" }} />);
    expect(screen.getByText(/Note saved/)).toBeInTheDocument();
    expect(screen.queryByText("Confirm")).toBeNull();
  });

  it("B5: 'Not now' is kept with the chat, and a reply still being saved can't be confirmed", () => {
    const { unmount } = render(<ActionConfirmationBlock hiringGoalId="g1" messageId="m1" index={1} block={card} />);
    fireEvent.click(screen.getByText("Not now"));
    expect(api.dismissAssistantAction).toHaveBeenCalledWith("g1", "m1", 1);
    unmount();
    render(<ActionConfirmationBlock hiringGoalId="g1" messageId={null} block={card} />);
    expect(screen.getByText("Confirm")).toBeDisabled();
  });
});
