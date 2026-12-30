import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { AssistantTab } from "./assistant-tab";
import * as api from "@/lib/api";

vi.mock("@/components/search-room-assistant/hooks/use-assistant-chat", () => ({
  useAssistantChat: () => ({
    state: { messages: [], isStreaming: false, isHydrating: false, error: null },
    sendMessage: vi.fn(),
    scrollRef: { current: null },
    startNewChat: vi.fn(),
  }),
}));

const goal = {
  id: "g1",
  title: "Backend Engineer",
  status: "published",
  public_job: { status: "published", slug: "backend-engineer" },
} as unknown as api.HiringGoalOut;

describe("AssistantTab first run", () => {
  it("a role with no candidates offers the next step instead of empty stats", () => {
    const onNavigate = vi.fn();
    render(<AssistantTab goal={goal} candidates={[]} onSelectCandidate={vi.fn()} onNavigateToCandidates={onNavigate} />);

    expect(screen.getByRole("heading", { name: /get candidates in front of the assistant/i })).toBeInTheDocument();
    // No zero-value metrics, and no "you're clear" when there is nothing to be clear of.
    expect(screen.queryByText("Candidates read")).not.toBeInTheDocument();
    expect(screen.queryByText("You're clear.")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /copy job link/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /add resumes/i }));
    expect(onNavigate).toHaveBeenCalledWith("all");
  });
});
