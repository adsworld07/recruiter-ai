import { createContext, createElement, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { AnswerRating, AssistantMessageOut } from "../types";
import { streamAssistantMessage, getConversation, listConversations } from "@/lib/search-room-api";

export interface ChatState {
  messages: AssistantMessageOut[];
  isStreaming: boolean;
  isHydrating: boolean;
  error: string | null;
  /** What the assistant is doing right now ("Reading 214 evaluations…"), while it works. */
  progress: string | null;
}

interface AssistantChatStore {
  state: ChatState;
  send: (content: string, selectedCandidateId?: string | null) => Promise<void>;
  loadConversation: (id: string) => Promise<void>;
  startNewChat: () => void;
  /** Record a rating on an answer everywhere it is shown (chat audit 2.2). */
  setRating: (messageId: string, rating: AnswerRating) => void;
}

const EMPTY: ChatState = { messages: [], isStreaming: false, isHydrating: false, error: null, progress: null };

/**
 * One conversation per Search Room page (chat audit 1.2). The assistant tab and
 * the side panel used to keep separate copies, each hydrated once: a
 * question asked in one never appeared in the other, while the server's
 * history (which resolves "the second one") included it.
 */
function useAssistantChatStore(hiringGoalId: string | null): AssistantChatStore {
  const [state, setState] = useState<ChatState>({ ...EMPTY, isHydrating: Boolean(hiringGoalId) });
  // Read at send time, never from a stale closure: two quick sends used to
  // start two conversations.
  const conversationIdRef = useRef<string | null>(null);
  const streamingRef = useRef(false);

  const loadConversation = useCallback(async (id: string) => {
    try {
      const detail = await getConversation(id);
      conversationIdRef.current = id;
      setState({ ...EMPTY, messages: detail.messages });
    } catch (err: any) {
      setState((s) => ({ ...s, error: err.message, isHydrating: false }));
    }
  }, []);

  useEffect(() => {
    if (!hiringGoalId) return;
    let isMounted = true;
    (async () => {
      try {
        const conversations = await listConversations(hiringGoalId);
        if (!isMounted) return;
        if (conversations.length > 0) {
          const latest = [...conversations].sort(
            (a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
          )[0];
          await loadConversation(latest.id);
        } else {
          setState((s) => ({ ...s, isHydrating: false }));
        }
      } catch (err: any) {
        if (isMounted) setState((s) => ({ ...s, isHydrating: false, error: err.message }));
      }
    })();
    return () => {
      isMounted = false;
    };
  }, [hiringGoalId, loadConversation]);

  const startNewChat = useCallback(() => {
    conversationIdRef.current = null;
    setState({ ...EMPTY });
  }, []);

  const hydratingRef = useRef(state.isHydrating);
  hydratingRef.current = state.isHydrating;

  const send = useCallback(
    async (content: string, selectedCandidateId?: string | null) => {
      const text = content.trim();
      if (!hiringGoalId || !text || hydratingRef.current || streamingRef.current) return;
      streamingRef.current = true;

      const now = new Date().toISOString();
      const userMessage: AssistantMessageOut = {
        id: crypto.randomUUID(), role: "user", content: text, message_type: "text",
        intent: null, blocks: null, sources: null, latency_ms: null, created_at: now,
      };
      const assistantId = crypto.randomUUID();
      const assistantMessage: AssistantMessageOut = {
        id: assistantId, role: "assistant", content: "", message_type: "structured",
        intent: null, blocks: [], sources: [], latency_ms: null, created_at: now,
      };
      setState((s) => ({
        ...s, messages: [...s.messages, userMessage, assistantMessage], isStreaming: true, error: null, progress: null,
      }));

      const update = (fn: (m: AssistantMessageOut) => AssistantMessageOut, patch: Partial<ChatState> = {}) =>
        setState((s) => ({ ...s, ...patch, messages: s.messages.map((m) => (m.id === assistantId ? fn(m) : m)) }));

      try {
        for await (const event of streamAssistantMessage(hiringGoalId, {
          content: text,
          conversation_id: conversationIdRef.current || undefined,
          selected_candidate_id: selectedCandidateId || undefined,
        })) {
          switch (event.type) {
            case "message.started":
              if (event.conversation_id) conversationIdRef.current = event.conversation_id;
              break;
            case "message.progress":
              setState((s) => ({ ...s, progress: event.text }));
              break;
            case "message.text.delta":
              update((m) => {
                const content = m.content + event.text;
                const blocks = [...(m.blocks || [])];
                const at = blocks.findIndex((b) => b.type === "text");
                if (at >= 0) blocks[at] = { type: "text", content };
                else blocks.unshift({ type: "text", content });
                return { ...m, content, blocks };
              });
              break;
            case "message.block.created":
              update(
                (m) => ({
                  ...m,
                  blocks: [...(m.blocks || []), event.block],
                  sources: event.block.type === "source_list" ? event.block.sources : m.sources,
                  content:
                    event.block.type === "text"
                      ? m.content ? `${m.content}\n${event.block.content}` : event.block.content
                      : m.content,
                }),
                { progress: null }
              );
              break;
            case "message.completed":
              if (event.conversation_id) conversationIdRef.current = event.conversation_id;
              // The saved answer's id: what a rating refers to. It is the
              // last event for this reply, so nothing looks the old id up after.
              update(
                (m) => ({ ...m, id: event.message_id || m.id, intent: event.intent, latency_ms: event.latency_ms }),
                { progress: null }
              );
              break;
            case "message.error":
              if (event.conversation_id) conversationIdRef.current = event.conversation_id;
              update(
                (m) => ({
                  ...m,
                  id: event.message_id || m.id,
                  intent: event.message_id ? "error" : m.intent,
                  blocks: [...(m.blocks || []), { type: "error", message: event.message, recoverable: true }],
                }),
                { progress: null }
              );
              break;
          }
        }
      } catch (err: any) {
        update(
          (m) => ({ ...m, blocks: [...(m.blocks || []), { type: "error", message: err.message, recoverable: true }] }),
          { error: err.message, progress: null }
        );
      } finally {
        streamingRef.current = false;
        setState((s) => ({ ...s, isStreaming: false, progress: null }));
      }
    },
    [hiringGoalId]
  );

  const setRating = useCallback((messageId: string, rating: AnswerRating) => {
    setState((s) => ({
      ...s,
      messages: s.messages.map((m) => (m.id === messageId ? { ...m, feedback_rating: rating } : m)),
    }));
  }, []);

  return { state, send, loadConversation, startNewChat, setRating };
}

const AssistantChatContext = createContext<AssistantChatStore | null>(null);

/** Shares one Assistant conversation between every chat view on a Search Room page. */
export function AssistantChatProvider({ hiringGoalId, children }: { hiringGoalId: string; children: ReactNode }) {
  const store = useAssistantChatStore(hiringGoalId);
  return createElement(AssistantChatContext.Provider, { value: store }, children);
}

/** The shared store's rating setter, when there is one (outside a provider, a no-op). */
export function useSetAnswerRating(): (messageId: string, rating: AnswerRating) => void {
  return useContext(AssistantChatContext)?.setRating ?? noop;
}

function noop() {}

export function useAssistantChat(hiringGoalId: string, selectedCandidateId?: string | null) {
  const shared = useContext(AssistantChatContext);
  // Outside a provider (a standalone view), the view keeps its own conversation.
  const own = useAssistantChatStore(shared ? null : hiringGoalId);
  const store = shared ?? own;

  // Each view scrolls its own container.
  const scrollRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    scrollRef.current?.scrollTo?.({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [store.state.messages, store.state.isStreaming, store.state.progress]);

  const sendMessage = useCallback(
    (content: string) => store.send(content, selectedCandidateId),
    [store, selectedCandidateId]
  );

  return {
    state: store.state,
    sendMessage,
    scrollRef,
    loadConversation: store.loadConversation,
    startNewChat: store.startNewChat,
  };
}
