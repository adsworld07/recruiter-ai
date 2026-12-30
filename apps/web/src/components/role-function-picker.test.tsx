/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { RoleFunctionPicker } from "./role-function-picker";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({ setRoleFunction: vi.fn() }));

const OPTIONS = ["Software Engineering", "Sales", "Marketing"];

function goal(role: Partial<api.RoleOut>): api.HiringGoalOut {
  return {
    id: "g1",
    title: "Backend Engineer",
    status: "published",
    role: {
      id: "r1",
      function_label: null,
      seniority: null,
      location: null,
      summary: null,
      structured: {},
      function_options: OPTIONS,
      function_decided: false,
      ...role,
    },
  } as unknown as api.HiringGoalOut;
}

describe("RoleFunctionPicker", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks for a function the assistant could not read, and saves the recruiter's choice", async () => {
    const saved = goal({ function_label: "Sales", function_decided: true, function_set_by: "recruiter" });
    vi.mocked(api.setRoleFunction).mockResolvedValue(saved);
    const onSaved = vi.fn();
    render(<RoleFunctionPicker goal={goal({})} tone="attention" onSaved={onSaved} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Choose one before publishing.");
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByLabelText("What kind of work is this role?"), { target: { value: "Sales" } });
    fireEvent.click(save);
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(saved));
    expect(api.setRoleFunction).toHaveBeenCalledWith("g1", "Sales");
  });

  it("lets the recruiter say the role has no single function", async () => {
    vi.mocked(api.setRoleFunction).mockResolvedValue(goal({ function_decided: true }));
    render(<RoleFunctionPicker goal={goal({})} onSaved={() => {}} />);
    fireEvent.change(screen.getByLabelText("What kind of work is this role?"), { target: { value: "__none__" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.setRoleFunction).toHaveBeenCalledWith("g1", null));
  });

  it("shows the assistant's reading and lets the recruiter correct it", () => {
    render(<RoleFunctionPicker goal={goal({ function_label: "Software Engineering", function_decided: true, function_set_by: "twin" })} onSaved={() => {}} />);
    expect(screen.getByText(/^I read this from your description/)).toBeInTheDocument();
    expect(screen.getByLabelText("What kind of work is this role?")).toHaveValue("Software Engineering");
    // Nothing to save until the recruiter picks something different.
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("What kind of work is this role?"), { target: { value: "Sales" } });
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("shows the server's refusal", async () => {
    vi.mocked(api.setRoleFunction).mockRejectedValue(new Error("This role is closed."));
    render(<RoleFunctionPicker goal={goal({})} onSaved={() => {}} />);
    fireEvent.change(screen.getByLabelText("What kind of work is this role?"), { target: { value: "Sales" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("This role is closed.")).toBeInTheDocument();
  });
});
