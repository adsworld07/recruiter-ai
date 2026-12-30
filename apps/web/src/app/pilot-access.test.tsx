/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import * as api from "@/lib/api";
import RegisterPage from "./register/page";
import VerifyEmailPage from "./verify-email/[token]/page";
import ErrorPage from "./error";
import NotFound from "./not-found";
import { VerifyEmailBanner } from "@/components/verify-email-banner";
import { ReportProblem } from "@/components/report-problem";

vi.mock("@/lib/api", () => ({
  registrationStatus: vi.fn(),
  verifyEmail: vi.fn(),
  resendEmailVerification: vi.fn(),
  reportProblem: vi.fn(),
}));

let pathname = "/goals/abc";
vi.mock("next/navigation", () => ({
  useParams: () => ({ token: "tok-1" }),
  usePathname: () => pathname,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/components/brand-mark", () => ({ BrandLockup: () => null }));

const register = vi.fn();
const refresh = vi.fn();
let authUser: { email: string } | null = null;
vi.mock("@/lib/auth-context", () => ({
  useAuth: () => ({ user: authUser, loading: false, error: null, register, refresh }),
}));

describe("pilot access", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    authUser = null;
    pathname = "/goals/abc";
  });

  it("says sign-up is invite-only and offers no form when the pilot is closed", async () => {
    vi.mocked(api.registrationStatus).mockResolvedValue({ mode: "closed", accepts_code: false });
    render(<RegisterPage />);
    expect(await screen.findByText(/invite-only/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create account" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toBeInTheDocument();
  });

  it("asks for an access code when the pilot uses codes and sends it", async () => {
    vi.mocked(api.registrationStatus).mockResolvedValue({ mode: "invite_only", accepts_code: true });
    register.mockResolvedValue(undefined);
    render(<RegisterPage />);
    fireEvent.change(await screen.findByLabelText("Organization name"), { target: { value: "Acme" } });
    fireEvent.change(screen.getByLabelText("Work email"), { target: { value: "a@acme.example" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "password-1" } });
    fireEvent.change(screen.getByLabelText("Access code"), { target: { value: " pilot-7 " } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(register).toHaveBeenCalledWith("a@acme.example", "password-1", "", "Acme", "pilot-7"));
  });

  it("offers the access code box on an invite-only pilot even if the server says no codes are in use", async () => {
    // Someone holding a code had nowhere to type it: the live pilot allows a domain, so it answered accepts_code: false.
    vi.mocked(api.registrationStatus).mockResolvedValue({ mode: "invite_only", accepts_code: false });
    render(<RegisterPage />);
    expect(await screen.findByLabelText("Access code")).toBeInTheDocument();
  });

  it("shows no access code field when sign-up is open", async () => {
    vi.mocked(api.registrationStatus).mockResolvedValue({ mode: "open", accepts_code: false });
    render(<RegisterPage />);
    await screen.findByLabelText("Organization name");
    expect(screen.queryByLabelText("Access code")).not.toBeInTheDocument();
  });

  it("confirms an email only when the person clicks, and says what it unlocks", async () => {
    vi.mocked(api.verifyEmail).mockResolvedValue({ email_verified: true, email: "a@acme.example" });
    render(<VerifyEmailPage />);
    expect(api.verifyEmail).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Confirm my email" }));
    expect(await screen.findByRole("status")).toHaveTextContent("a@acme.example is confirmed");
    // Once confirmed, the heading says so and the next step is a real button.
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Your email is confirmed");
    expect(screen.getByRole("link", { name: /Continue to Home|Sign in/ })).toHaveClass("btn-primary");
    expect(api.verifyEmail).toHaveBeenCalledWith("tok-1");
    expect(refresh).toHaveBeenCalled();
  });

  it("explains an expired confirmation link", async () => {
    vi.mocked(api.verifyEmail).mockRejectedValue(new Error("This confirmation link has expired. Sign in and ask for a new one."));
    render(<VerifyEmailPage />);
    fireEvent.click(screen.getByRole("button", { name: "Confirm my email" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("expired");
  });

  it("the banner says what is held back and sends a new link", async () => {
    vi.mocked(api.resendEmailVerification).mockResolvedValue({
      email_verified: false,
      message: "We've sent a new confirmation link to a@acme.example.",
    });
    render(<VerifyEmailBanner email="a@acme.example" />);
    expect(screen.getByRole("status")).toHaveTextContent("to let Recruiter AI email candidates and publish job pages");
    fireEvent.click(screen.getByRole("button", { name: "Send a new link" }));
    expect(await screen.findByText(/sent a new confirmation link/)).toBeInTheDocument();
  });
});

describe("report a problem", () => {
  beforeEach(() => vi.clearAllMocks());

  it("sends the message with the page path and thanks the person", async () => {
    vi.mocked(api.reportProblem).mockResolvedValue({ id: "r1", message: "Thanks. The Recruiter AI team reads every report." });
    render(<ReportProblem />);
    fireEvent.click(screen.getByRole("button", { name: "Report a problem" }));
    const dialog = screen.getByRole("dialog", { name: "Report a problem" });
    expect(dialog).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Write a few words");
    expect(api.reportProblem).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Describe the problem"), { target: { value: "Upload stuck" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Thanks.");
    expect(api.reportProblem).toHaveBeenCalledWith("Upload stuck", "/goals/abc");
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("the icon alone keeps an accessible name, and shows it on hover", () => {
    render(<ReportProblem />);
    expect(screen.getByRole("button", { name: "Report a problem" })).toHaveAttribute("title", "Report a problem");
  });
});

describe("error pages", () => {
  beforeEach(() => {
    authUser = null;
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("offers a retry, a way home and a report to signed-in recruiters", () => {
    authUser = { email: "a@acme.example" };
    pathname = "/goals/abc";
    const retry = vi.fn();
    const err = Object.assign(new Error("boom"), { digest: "abc123" });
    render(<ErrorPage error={err} retry={retry} />);
    expect(screen.getByRole("heading", { name: "Something went wrong" })).toBeInTheDocument();
    expect(screen.getByText("Reference: abc123")).toBeInTheDocument();
    expect(screen.queryByText("boom")).not.toBeInTheDocument(); // no internals shown
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Go to Recruiter AI" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Report a problem" })).toBeInTheDocument();
  });

  it("a candidate-facing page never links into the recruiter app", () => {
    pathname = "/s/token";
    render(<ErrorPage error={new Error("x")} retry={vi.fn()} />);
    expect(screen.queryByRole("link", { name: "Go to Recruiter AI" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Report a problem" })).not.toBeInTheDocument();
  });

  it("not found says so and leads back", () => {
    render(<NotFound />);
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Recruiter AI" })).toHaveAttribute("href", "/");
  });
});
