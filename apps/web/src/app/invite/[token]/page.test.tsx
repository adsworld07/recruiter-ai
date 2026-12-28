/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { expect, test, vi, beforeEach } from "vitest";
import AcceptInvitationPage from "./page";
import * as api from "@/lib/api";

const replace = vi.fn();
const refresh = vi.fn();
vi.mock("next/navigation", () => ({
  useParams: () => ({ token: "tok123" }),
  useRouter: () => ({ replace, push: vi.fn() }),
}));
vi.mock("@/lib/auth-context", () => ({ useAuth: () => ({ refresh }) }));
vi.mock("@/lib/api", () => ({ viewInvitation: vi.fn(), acceptInvitation: vi.fn() }));

beforeEach(() => vi.clearAllMocks());

test("shows the workspace and joins it with name and password (G-16)", async () => {
  vi.mocked(api.viewInvitation).mockResolvedValue({ organization_name: "TeamCo", email: "mate@teamco.example", role: "recruiter" });
  vi.mocked(api.acceptInvitation).mockResolvedValue({ user_id: "u2", organization_id: "o1", organization_name: "TeamCo", role: "recruiter" });
  render(<AcceptInvitationPage />);
  expect(await screen.findByText("Join TeamCo")).toBeInTheDocument();
  expect(screen.getByDisplayValue("mate@teamco.example")).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Your name"), { target: { value: "Mate" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "password123" } });
  fireEvent.click(screen.getByRole("button", { name: /Join workspace/i }));
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
  expect(api.acceptInvitation).toHaveBeenCalledWith("tok123", { name: "Mate", password: "password123" });
  expect(refresh).toHaveBeenCalled();
});

test("an expired or used link says so and offers no form", async () => {
  vi.mocked(api.viewInvitation).mockRejectedValue(new Error("This invitation has expired. Ask your admin for a new link."));
  render(<AcceptInvitationPage />);
  expect(await screen.findByText(/has expired/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Join workspace/i })).not.toBeInTheDocument();
});
