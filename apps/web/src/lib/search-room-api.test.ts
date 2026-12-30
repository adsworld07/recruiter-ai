import { describe, it, expect, vi, afterEach } from "vitest";
import { streamAssistantMessage } from "./search-room-api";

function streamOf(chunks: string[]) {
  const enc = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks) controller.enqueue(enc.encode(c));
      controller.close();
    },
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("streamAssistantMessage (chat audit 1.3)", () => {
  it("keeps an event whose lines arrive in different network chunks", async () => {
    const block = { type: "text", content: "Priya is strongest." };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(streamOf([
      'event: message.started\ndata: {"conversation_id": "c1"}\n\nevent: message.progress\n',
      'data: {"text": "Reading 3 candidates\' evaluations…"}\n\nevent: message.block.cre',
      `ated\ndata: ${JSON.stringify(block)}\n`,
      '\nevent: message.completed\ndata: {"intent": "x", "latency_ms": 1, "conversation_id": "c1", "message_id": "m9"}\n\n',
    ]), { status: 200 })));
    const events = [];
    for await (const e of streamAssistantMessage("g1", { content: "Who?" })) events.push(e);
    expect(events).toEqual([
      { type: "message.started", conversation_id: "c1" },
      { type: "message.progress", text: "Reading 3 candidates' evaluations…" },
      { type: "message.block.created", block },
      { type: "message.completed", intent: "x", latency_ms: 1, conversation_id: "c1", message_id: "m9" },
    ]);
  });
});
