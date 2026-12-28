import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SESSION_ENDED_EVENT } from "@/lib/plain-errors";

vi.mock("next/navigation", () => ({ usePathname: () => "/goals/g1" }));
const login = vi.fn();
vi.mock("@/lib/api", () => ({ login: (...a: unknown[]) => login(...a) }));

import { SessionEndedDialog } from "./session-ended-dialog";

describe("SessionEndedDialog", () => {
  it("opens over the page when the session ends, and closes after signing in, keeping the page", async () => {
    login.mockResolvedValue({ email: "r@example.com" });
    render(
      <>
        <textarea aria-label="Reason" defaultValue="Half-written reason" />
        <SessionEndedDialog email="r@example.com" />
      </>,
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    act(() => { window.dispatchEvent(new Event(SESSION_ENDED_EVENT)); });
    const dialog = screen.getByRole("dialog", { name: "Sign in to carry on" });
    expect(dialog).toHaveTextContent("Nothing on this page has been lost");
    expect(screen.getByRole("link", { name: "Use another account" })).toHaveAttribute("href", "/login?next=%2F");
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret-pass" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(login).toHaveBeenCalledWith({ email: "r@example.com", password: "secret-pass" });
    expect(screen.getByLabelText("Reason")).toHaveValue("Half-written reason");
  });

  it("says why when the password is wrong, and stays open", async () => {
    login.mockRejectedValue(new Error("That email and password don't match."));
    render(<SessionEndedDialog email="r@example.com" />);
    act(() => { window.dispatchEvent(new Event(SESSION_ENDED_EVENT)); });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "nope" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("don't match");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
