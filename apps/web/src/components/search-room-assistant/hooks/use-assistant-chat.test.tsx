/// <reference types="@testing-library/jest-dom" />
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { AssistantChatProvider, useAssistantChat } from "./use-assistant-chat";
import { AssistantMessage } from "../assistant-message";
import * as sr from "@/lib/search-room-api";

vi.mock("@/lib/search-room-api", () => ({
  listConversations: vi.fn(),
  getConversation: vi.fn(),
  streamAssistantMessage: vi.fn(),
}));

function reply(...events: any[]) {
  return async function* () {
    for (const e of events) yield e;
  };
}

beforeEach(() => {
  vi.mocked(sr.listConversations).mockResolvedValue([]);
});

describe("useAssistantChat (chat audit 1.2)", () => {
  it("shares one conversation between every view on the page", async () => {
    vi.mocked(sr.streamAssistantMessage).mockImplementation(
      reply(
        { type: "message.started", conversation_id: "c1" },
        { type: "message.block.created", block: { type: "text", content: "Priya is strongest." } },
        { type: "message.completed", intent: "x", latency_ms: 1, conversation_id: "c1" },
      ) as any,
    );
    const wrapper = ({ children }: { children: ReactNode }) => (
      <AssistantChatProvider hiringGoalId="g1">{children}</AssistantChatProvider>
    );
    const { result } = renderHook(
      () => ({ tab: useAssistantChat("g1"), panel: useAssistantChat("g1", "app-7") }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.tab.state.isHydrating).toBe(false));
    await act(() => result.current.panel.sendMessage("Who is strongest?"));
    expect(result.current.tab.state.messages.map((m) => m.role)).toEqual(["user", "assistant"]);
    expect(result.current.tab.state.messages[1].blocks?.[0]).toEqual({ type: "text", content: "Priya is strongest." });
    // The panel sends its own selection; the next send continues the same conversation.
    expect(vi.mocked(sr.streamAssistantMessage).mock.calls[0][1]).toEqual({
      content: "Who is strongest?", conversation_id: undefined, selected_candidate_id: "app-7",
    });
    await act(() => result.current.tab.sendMessage("and Rahul?"));
    expect(vi.mocked(sr.streamAssistantMessage).mock.calls[1][1]).toMatchObject({ conversation_id: "c1", selected_candidate_id: undefined });
    expect(sr.listConversations).toHaveBeenCalledTimes(1);
  });

  it("ignores a second send while the first is still being answered", async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    vi.mocked(sr.streamAssistantMessage).mockImplementation((async function* () {
      yield { type: "message.started", conversation_id: "c1" };
      await gate;
      yield { type: "message.completed", intent: "x", latency_ms: 1, conversation_id: "c1" };
    }) as any);
    const { result } = renderHook(() => useAssistantChat("g1"));
    await waitFor(() => expect(result.current.state.isHydrating).toBe(false));
    let first!: Promise<void>;
    act(() => {
      first = result.current.sendMessage("one");
    });
    await act(() => result.current.sendMessage("two"));
    release();
    await act(() => first);
    expect(sr.streamAssistantMessage).toHaveBeenCalledTimes(1);
  });
});

describe("progress (chat audit 1.3)", () => {
  it("shows what the assistant is doing until the first block arrives", async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    vi.mocked(sr.streamAssistantMessage).mockImplementation((async function* () {
      yield { type: "message.started", conversation_id: "c1" };
      yield { type: "message.progress", text: "Reading 214 candidates' evaluations…" };
      await gate;
      yield { type: "message.block.created", block: { type: "text", content: "Done." } };
      yield { type: "message.completed", intent: "x", latency_ms: 1, conversation_id: "c1" };
    }) as any);
    const { result } = renderHook(() => useAssistantChat("g1"));
    await waitFor(() => expect(result.current.state.isHydrating).toBe(false));
    let sending!: Promise<void>;
    act(() => {
      sending = result.current.sendMessage("Who is strongest?");
    });
    await waitFor(() => expect(result.current.state.progress).toBe("Reading 214 candidates' evaluations…"));
    const pending = result.current.state.messages[1];
    render(<AssistantMessage message={pending} pending={result.current.state.progress} />);
    expect(screen.getByRole("status")).toHaveTextContent("Reading 214 candidates' evaluations…");
    release();
    await act(() => sending);
    expect(result.current.state.progress).toBeNull();
    expect(result.current.state.isStreaming).toBe(false);
  });
});
