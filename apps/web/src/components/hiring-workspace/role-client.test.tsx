import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { RoleClient } from "./role-client";

const goal = (over: Partial<api.HiringGoalOut> = {}) =>
  ({ id: "g1", title: "Backend Engineer", status: "published", public_job: { public_title: "Backend Engineer" }, ...over }) as api.HiringGoalOut;

describe("RoleClient (problem 8)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("asks who the role is for and keeps the name private until the recruiter names it", async () => {
    const saved = goal({ client_name: "PayNest", client_named: false });
    const save = vi.spyOn(api, "setRoleClient").mockResolvedValue(saved);
    const onChanged = vi.fn();
    render(<RoleClient goal={goal()} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole("button", { name: "Add client" }));
    // The example is there from the start, so Save never moves while I type.
    expect(screen.getByText("Backend Engineer at our client")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Client"), { target: { value: "PayNest" } });
    expect(screen.getByRole("radio", { name: /Write “our client”/ })).toBeChecked();
    expect(screen.getByText("Backend Engineer at our client")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith(saved));
    expect(save).toHaveBeenCalledWith("g1", "PayNest", false);
  });

  it("237: the cursor is in the name, so I can type at once", async () => {
    render(<RoleClient goal={goal()} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Add client" }));
    await waitFor(() => expect(screen.getByLabelText("Client")).toHaveFocus());
  });

  it("shows what candidates will read when the client is named", async () => {
    const save = vi.spyOn(api, "setRoleClient").mockResolvedValue(goal());
    render(<RoleClient goal={goal({ client_name: "PayNest", client_named: false })} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Client: PayNest, not named to candidates" }));
    fireEvent.click(screen.getByRole("radio", { name: /Name the client/ }));
    expect(screen.getByText("Backend Engineer at PayNest")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith("g1", "PayNest", true));
  });

  it("can be removed, and says so when saving fails", async () => {
    const save = vi.spyOn(api, "setRoleClient").mockRejectedValue(new Error("Couldn't reach Recruiter AI."));
    render(<RoleClient goal={goal({ client_name: "PayNest", client_named: true })} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Client: PayNest" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove client" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith("g1", null, false));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't reach Recruiter AI.");
  });
});
