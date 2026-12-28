/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import * as api from "@/lib/api";
import ForgotPasswordPage from "./forgot-password/page";
import ResetPasswordPage from "./reset-password/[token]/page";

vi.mock("@/lib/api", () => ({
  requestPasswordReset: vi.fn(),
  viewPasswordReset: vi.fn(),
  completePasswordReset: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useParams: () => ({ token: "tok-1" }) }));
vi.mock("@/components/brand-mark", () => ({ BrandLockup: () => null }));

describe("password reset pages", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks for an email and shows the same answer whatever the account", async () => {
    vi.mocked(api.requestPasswordReset).mockResolvedValue({ message: "If an account uses that email, we've sent a link." });
    render(<ForgotPasswordPage />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "me@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Send reset link" }));
    expect(await screen.findByRole("status")).toHaveTextContent("If an account uses that email");
    expect(api.requestPasswordReset).toHaveBeenCalledWith("me@example.com");
  });

  it("sets a new password from a valid link and refuses a mismatch", async () => {
    vi.mocked(api.viewPasswordReset).mockResolvedValue({ email: "me@example.com" });
    vi.mocked(api.completePasswordReset).mockResolvedValue({ message: "ok", email: "me@example.com" });
    render(<ResetPasswordPage />);
    expect(await screen.findByText(/For me@example.com/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "new-password-1" } });
    fireEvent.change(screen.getByLabelText("Repeat it"), { target: { value: "different-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Set password" }));
    expect(await screen.findByText("The two passwords don't match.")).toBeInTheDocument();
    expect(api.completePasswordReset).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Repeat it"), { target: { value: "new-password-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Set password" }));
    await waitFor(() => expect(api.completePasswordReset).toHaveBeenCalledWith("tok-1", "new-password-1"));
    expect(await screen.findByRole("status")).toHaveTextContent("Your password is set");
  });

  it("explains an expired link and offers a new one", async () => {
    vi.mocked(api.viewPasswordReset).mockRejectedValue(new Error("This reset link has expired. Ask for a new one."));
    render(<ResetPasswordPage />);
    expect(await screen.findByText("This reset link has expired. Ask for a new one.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Get a new link" })).toHaveAttribute("href", "/forgot-password");
  });
});
