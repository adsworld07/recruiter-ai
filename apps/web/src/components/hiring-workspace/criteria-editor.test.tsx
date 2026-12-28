import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { CriteriaEditor } from "./criteria-editor";

const req = (name: string, importance: string) =>
  ({ id: name, stable_id: `s-${name}`, version: 1, name, description: `${name} services`, importance }) as api.RequirementOut;
const goal = { id: "g1", requirements_version: 1, requirements: [req("Python", "must_have"), req("Go", "nice_to_have")] } as api.HiringGoalOut;

describe("CriteriaEditor (B-03)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("sends every criterion with its identity, and the new one without", async () => {
    const saved = { ...goal, requirements_version: 2 };
    const save = vi.spyOn(api, "editCriteria").mockResolvedValue(saved);
    const onSaved = vi.fn();
    render(<CriteriaEditor goal={goal} onSaved={onSaved} onCancel={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Importance of Go"), { target: { value: "must_have" } });
    fireEvent.click(screen.getByRole("button", { name: "Add a requirement" }));
    fireEvent.change(screen.getByLabelText("Requirement 3"), { target: { value: "Kafka" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(saved));
    expect(save).toHaveBeenCalledWith("g1", [
      { stable_id: "s-Python", name: "Python", description: "Python services", importance: "must_have" },
      { stable_id: "s-Go", name: "Go", description: "Go services", importance: "must_have" },
      { stable_id: null, name: "Kafka", description: "", importance: "must_have" },
    ], false);
  });

  it("won't save a role with no must-have", () => {
    render(<CriteriaEditor goal={goal} onSaved={vi.fn()} onCancel={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Remove Python" }));
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText(/at least one must-have/i)).toBeInTheDocument();
  });

  it("shows a fairness warning and saves only when it is confirmed", async () => {
    const save = vi.spyOn(api, "editCriteria")
      .mockRejectedValueOnce(new api.ApiError("\"Young\" mentions age.", 409, api.FAIRNESS_REVIEW_REQUIRED))
      .mockResolvedValueOnce(goal);
    const onSaved = vi.fn();
    render(<CriteriaEditor goal={goal} onSaved={onSaved} onCancel={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Requirement 1"), { target: { value: "Young" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("mentions age");
    expect(onSaved).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /genuinely required/i }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(save).toHaveBeenLastCalledWith("g1", expect.anything(), true);
  });

  it("puts the cursor in a requirement just added, and forgets one left blank", async () => {
    const edit = vi.spyOn(api, "editCriteria").mockResolvedValue(goal);
    render(<CriteriaEditor goal={goal} onSaved={vi.fn()} onCancel={vi.fn()} />);
    const start = goal.requirements.length;
    fireEvent.click(screen.getByRole("button", { name: "Add a requirement" }));
    const added = screen.getByLabelText(`Requirement ${start + 1}`);
    expect(added).toHaveFocus();
    fireEvent.change(added, { target: { value: "Event streaming" } });
    fireEvent.click(screen.getByRole("button", { name: "Add a requirement" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(edit).toHaveBeenCalled());
    expect(edit.mock.calls.at(-1)![1].map((r) => r.name)).toEqual([...goal.requirements.map((r) => r.name), "Event streaming"]);
  });

  it("says why it can't be saved when a requirement has lost its name", () => {
    render(<CriteriaEditor goal={goal} onSaved={vi.fn()} onCancel={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Requirement 1"), { target: { value: "" } });
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText("Give every requirement a name, or remove it.")).toBeInTheDocument();
  });
});
