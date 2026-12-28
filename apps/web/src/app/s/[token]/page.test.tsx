import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import CandidateScreeningPage from "./page";

vi.mock("next/navigation", () => ({ useParams: () => ({ token: "abc" }) }));

afterEach(() => vi.unstubAllGlobals());

function stubFetch(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: status < 400, status, json: async () => body }));
}

describe("candidate screening page", () => {
  test("a dead link explains itself and offers no retry", async () => {
    stubFetch(404, { detail: "Screening request not found" });
    render(<CandidateScreeningPage />);
    expect(await screen.findByText("This link is no longer active")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /try again/i })).not.toBeInTheDocument();
  });

  test("a temporary failure can be retried", async () => {
    stubFetch(503, { detail: "Service busy" });
    render(<CandidateScreeningPage />);
    expect(await screen.findByText(/couldn.t load this page/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument();
  });

  test("an open question shows the answer box", async () => {
    stubFetch(200, {
      candidate_name: "Jordan",
      role_title: "Backend Engineer",
      conversation_history: [],
      current_question: "How long have you run Go in production?",
      is_complete: false,
      is_processing: false,
    });
    render(<CandidateScreeningPage />);
    expect(await screen.findByText("How long have you run Go in production?")).toBeInTheDocument();
    expect(screen.getByLabelText(/your response/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /send answer/i })).toBeDisabled();
  });

  test("177: one question is called one question, and the page stops asking once it is answered", async () => {
    const open = {
      candidate_name: "Fatima", role_title: "Account Executive", conversation_history: [], is_complete: false, is_processing: false,
      welcome_message: "Thank you for taking the time to share more about your experience for the Account Executive role.",
      current_question: "What size were the deals?",
    };
    stubFetch(200, open);
    const { container, unmount } = render(<CandidateScreeningPage />);
    expect(await screen.findByText(/Please answer the question below/)).toBeInTheDocument();
    expect(container).toHaveTextContent("A question from the hiring team");
    expect(container).not.toHaveTextContent(/Application for|questions/i); // they may never have applied
    unmount();
    stubFetch(200, { ...open, current_question: null, is_complete: true, conversation_history: [{ question: "What size were the deals?", response: "£40k" }] });
    const done = render(<CandidateScreeningPage />);
    expect(await screen.findByText(/Your answer has been shared with the hiring team/)).toBeInTheDocument();
    expect(done.container).not.toHaveTextContent(/Please answer/);
  });
});
