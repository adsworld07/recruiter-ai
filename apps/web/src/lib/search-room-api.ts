/**
 * Search Room Assistant API client.
 *
 * Uses the same proxy pattern as the rest of the V2 API client.
 */

import type {
  AnswerRating,
  ChatResponse,
  ConversationDetail,
  ConversationSummary,
  AssistantStreamEvent,
} from "@/components/search-room-assistant/types";

import { apiFetch, failureMessage } from "./api";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await apiFetch(path, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const err = new Error(failureMessage(path, res.status, body)) as Error & { status: number };
    err.status = res.status;
    throw err;
  }

  return res.json();
}

/* ── Chat ──────────────────────────────────────────────── */

export function sendAssistantMessage(
  hiringGoalId: string,
  data: { content: string; conversation_id?: string; selected_candidate_id?: string }
): Promise<ChatResponse> {
  return request(`/v1/hiring-goals/${hiringGoalId}/search-room/twin/chat`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/* ── Streaming ─────────────────────────────────────────── */

export async function* streamAssistantMessage(
  hiringGoalId: string,
  data: { content: string; conversation_id?: string; selected_candidate_id?: string }
): AsyncGenerator<AssistantStreamEvent> {
  const path = `/v1/hiring-goals/${hiringGoalId}/search-room/twin/chat/stream`;
  const res = await apiFetch(
    path,
    {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }
  );

  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    yield { type: "message.error", message: failureMessage(path, res.status, body) };
    return;
  }

  const reader = res.body?.getReader();
  if (!reader) {
    yield { type: "message.error", message: "This browser can't show my answer as it arrives. Try again in a current version of Chrome, Edge, Safari or Firefox." };
    return;
  }

  const decoder = new TextDecoder();
  let buffer = "";
  // Kept across network chunks: an event's "event:" and "data:" lines can
  // arrive in different chunks (chat audit 1.3).
  let eventType = "";
  let eventData = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";

    for (const line of lines) {
      if (line.startsWith("event: ")) {
        eventType = line.slice(7).trim();
      } else if (line.startsWith("data: ")) {
        eventData = line.slice(6).trim();
      } else if (line === "" && eventType && eventData) {
        try {
          const parsed = JSON.parse(eventData);
          switch (eventType) {
            case "message.started":
              yield { type: "message.started", conversation_id: parsed.conversation_id || undefined };
              break;
            case "message.progress":
              yield { type: "message.progress", text: parsed.text || "" };
              break;
            case "message.text.delta":
              yield { type: "message.text.delta", text: parsed.text || "" };
              break;
            case "message.block.created":
              yield { type: "message.block.created", block: parsed };
              break;
            case "message.completed":
              yield {
                type: "message.completed",
                intent: parsed.intent || "",
                latency_ms: parsed.latency_ms || 0,
                conversation_id: parsed.conversation_id || "",
                message_id: parsed.message_id || undefined,
              };
              break;
            case "message.error":
              yield {
                type: "message.error",
                message: parsed.message || "An error occurred.",
                conversation_id: parsed.conversation_id || undefined,
                message_id: parsed.message_id || undefined,
              };
              break;
          }
        } catch {
          // Skip malformed events
        }
        eventType = "";
        eventData = "";
      }
    }
  }
}

/* ── Feedback on one answer (chat audit 2.2) ───────────── */

export function rateAssistantAnswer(
  hiringGoalId: string,
  messageId: string,
  rating: AnswerRating,
  reason?: string
): Promise<{ rating: AnswerRating; message: string; report_id?: string }> {
  return request(`/v1/hiring-goals/${hiringGoalId}/search-room/twin/messages/${messageId}/feedback`, {
    method: "POST",
    body: JSON.stringify({ rating, reason: reason || undefined }),
  });
}

/* ── Conversations ─────────────────────────────────────── */

export function listConversations(
  hiringGoalId: string
): Promise<ConversationSummary[]> {
  return request(
    `/v1/hiring-goals/${hiringGoalId}/search-room/twin/conversations`
  );
}

export function getConversation(
  conversationId: string
): Promise<ConversationDetail> {
  return request(`/v1/search-room/twin/conversations/${conversationId}`);
}
