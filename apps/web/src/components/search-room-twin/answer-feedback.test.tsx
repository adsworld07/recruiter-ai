/// <reference types="@testing-library/jest-dom" />
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { TwinChatProvider, useTwinChat } from "./hooks/use-twin-chat";
import { TwinMessage } from "./twin-message";
import type { TwinMessageOut } from "./types";
import * as sr from "@/lib/search-room-api";

vi.mock("@/lib/search-room-api", () => ({
  listConversations: vi.fn(),
  getConversation: vi.fn(),
  streamTwinMessage: vi.fn(),
  rateTwinAnswer: vi.fn(),
}));

const answer = (over: Partial<TwinMessageOut> = {}): TwinMessageOut => ({
  id: "m1", role: "assistant", content: "x", message_type: "structured", intent: "candidate_search",
  blocks: [{ type: "text", content: "Python is a must-have." }], sources: [], latency_ms: 5,
  created_at: "2026-12-14T00:00:00Z", feedback_rating: null, ...over,
});

beforeEach(() => {
  vi.mocked(sr.listConversations).mockResolvedValue([]);
  vi.mocked(sr.rateTwinAnswer).mockReset();
});

describe("answer feedback (chat audit 2.2)", () => {
  it("rates a finished answer helpful, and takes it back", async () => {
    vi.mocked(sr.rateTwinAnswer).mockResolvedValue({ rating: "helpful", message: "Thanks. This helps me answer better." });
    render(<TwinMessage message={answer()} hiringGoalId="g1" />);
    const helpful = screen.getByRole("button", { name: "Helpful" });
    expect(helpful).toHaveAttribute("aria-pressed", "false");
    await act(async () => fireEvent.click(helpful));
    expect(sr.rateTwinAnswer).toHaveBeenCalledWith("g1", "m1", "helpful", undefined);
    expect(helpful).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("status")).toHaveTextContent("Thanks.");
    vi.mocked(sr.rateTwinAnswer).mockResolvedValue({ rating: null, message: "" });
    await act(async () => fireEvent.click(helpful));
    expect(sr.rateTwinAnswer).toHaveBeenLastCalledWith("g1", "m1", null, undefined);
    expect(helpful).toHaveAttribute("aria-pressed", "false");
  });

  it("asks what is wrong and sends it to the team", async () => {
    vi.mocked(sr.rateTwinAnswer).mockResolvedValue({ rating: "wrong", message: "Thanks. The Recruiter AI team reads every report.", report_id: "r1" });
    render(<TwinMessage message={answer()} hiringGoalId="g1" />);
    fireEvent.click(screen.getByRole("button", { name: "Something's wrong" }));
    fireEvent.change(screen.getByLabelText("What's wrong with this answer? (optional)"), {
      target: { value: "The resume does mention Python." },
    });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Send to the Recruiter AI team" })));
    expect(sr.rateTwinAnswer).toHaveBeenCalledWith("g1", "m1", "wrong", "The resume does mention Python.");
    expect(screen.getByRole("button", { name: "Something's wrong" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByLabelText("What's wrong with this answer? (optional)")).not.toBeInTheDocument();
  });

  it("says so when the rating could not be saved", async () => {
    vi.mocked(sr.rateTwinAnswer).mockRejectedValue(new Error("Answer not found"));
    render(<TwinMessage message={answer()} hiringGoalId="g1" />);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Helpful" })));
    expect(screen.getByRole("alert")).toHaveTextContent("Answer not found");
    expect(screen.getByRole("button", { name: "Helpful" })).toHaveAttribute("aria-pressed", "false");
  });

  it("is not offered on a question, or on an answer still being worked on", () => {
    const { rerender } = render(<TwinMessage message={answer({ role: "user", content: "q" })} hiringGoalId="g1" />);
    expect(screen.queryByRole("button", { name: "Helpful" })).not.toBeInTheDocument();
    rerender(<TwinMessage message={answer({ intent: null, blocks: [] })} hiringGoalId="g1" pending="Reading…" />);
    expect(screen.queryByRole("button", { name: "Helpful" })).not.toBeInTheDocument();
  });

  it("rates the saved answer, by the id the stream returns", async () => {
    vi.mocked(sr.streamTwinMessage).mockImplementation((async function* () {
      yield { type: "message.started", conversation_id: "c1" };
      yield { type: "message.block.created", block: { type: "text", content: "Python is a must-have." } };
      yield { type: "message.completed", intent: "candidate_search", latency_ms: 1, conversation_id: "c1", message_id: "saved-1" };
    }) as any);
    vi.mocked(sr.rateTwinAnswer).mockResolvedValue({ rating: "helpful", message: "Thanks." });
    const wrapper = ({ children }: { children: ReactNode }) => <TwinChatProvider hiringGoalId="g1">{children}</TwinChatProvider>;
    const { result } = renderHook(() => ({ tab: useTwinChat("g1"), panel: useTwinChat("g1") }), { wrapper });
    await waitFor(() => expect(result.current.tab.state.isHydrating).toBe(false));
    await act(() => result.current.tab.sendMessage("Who has Python?"));
    const saved = result.current.tab.state.messages[1];
    expect(saved.id).toBe("saved-1");
    render(<TwinMessage message={saved} hiringGoalId="g1" />, { wrapper });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Helpful" })));
    expect(sr.rateTwinAnswer).toHaveBeenCalledWith("g1", "saved-1", "helpful", undefined);
  });
});
