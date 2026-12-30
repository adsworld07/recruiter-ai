import { useEffect, useRef, useState } from "react";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import { AssistantEmptyState } from "./assistant-empty-state";
import { AssistantInput } from "./assistant-input";
import { AssistantMessage } from "./assistant-message";
import { useAssistantChat } from "./hooks/use-assistant-chat";
import { MessageSquareQuote, X, Plus } from "lucide-react";

export function AssistantPanel({
  hiringGoalId,
  selectedCandidateId,
  hideLauncher = false,
  hasCandidates = true,
}: {
  hiringGoalId: string;
  selectedCandidateId?: string | null;
  /** Hide the floating button where the conversation is already on screen. */
  hideLauncher?: boolean;
  /** False while the role has no candidates, so suggestions stay answerable. */
  hasCandidates?: boolean;
}) {
  const [isOpen, setIsOpen] = useState(false);
  // Where the sheet is as wide as the screen it covers the page, so it is a modal dialog there:
  // focus moves in, stays in, and goes back to the button on close. Wider, it sits beside the work.
  const [covers, setCovers] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia?.("(max-width: 420px)");
    if (!mq) return;
    const update = () => setCovers(mq.matches);
    update();
    mq.addEventListener?.("change", update);
    return () => mq.removeEventListener?.("change", update);
  }, []);
  const sheetRef = useRef<HTMLDivElement>(null);
  useDialogFocus(sheetRef, isOpen && covers);
  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setIsOpen(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [isOpen]);
  const { state, sendMessage, scrollRef, startNewChat } = useAssistantChat(
    hiringGoalId,
    selectedCandidateId
  );

  // Opened again, it shows the newest message, not the first one ever sent.
  useEffect(() => {
    if (isOpen && scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [isOpen, scrollRef]);

  if (!isOpen) {
    if (hideLauncher) return null;
    return (
      <button
        type="button"
        onClick={() => setIsOpen(true)}
        className="assistant-ai-fab"
        aria-label="Ask the assistant about this role"
        title="Ask the assistant about this role"
      >
        <span className="assistant-ai-fab-icon" aria-hidden="true">
          <MessageSquareQuote size={17} />
        </span>
        <span className="assistant-ai-fab-label">Ask the assistant</span>
      </button>
    );
  }

  return (
    <div
      className="assistant-sheet"
      ref={sheetRef}
      role={covers ? "dialog" : "complementary"}
      aria-modal={covers ? true : undefined}
      aria-label="Ask the assistant"
    >
      <div className="assistant-sheet-head">
        <div>
          <h2>Ask the assistant</h2>
          <p>About this role and its candidates</p>
        </div>
        <div className="assistant-sheet-actions">
          <button type="button" className="btn btn-ghost btn-sm" onClick={startNewChat} title="Start new conversation" aria-label="New chat">
            <Plus size={14} aria-hidden="true" />
            <span>New</span>
          </button>
          <button type="button" className="icon-button" onClick={() => setIsOpen(false)} title="Close" aria-label="Close Assistant chat">
            <X size={18} aria-hidden="true" />
          </button>
        </div>
      </div>

      <div
        ref={scrollRef}
        className="assistant-sheet-log"
        tabIndex={0}
        role="log"
        aria-label="Conversation with the assistant"
      >
        {state.isHydrating ? (
          <div
            style={{
              display: "flex",
              justifyContent: "center",
              alignItems: "center",
              height: "100%",
              color: "var(--text-2)",
              fontSize: "14px",
            }}
          >
            Loading conversation...
          </div>
        ) : state.messages.length === 0 ? (
          <AssistantEmptyState onSuggest={sendMessage} hasCandidates={hasCandidates} />
        ) : (
          state.messages.map((msg, i) => (
            <AssistantMessage
                  key={msg.id}
                  message={msg}
                  hiringGoalId={hiringGoalId}
                  pending={state.isStreaming && i === state.messages.length - 1 ? state.progress || "Working on it…" : null}
                  onSend={sendMessage}
                />
          ))
        )}
      </div>

      <AssistantInput
        onSend={sendMessage}
        disabled={state.isStreaming || state.isHydrating}
        // The cursor goes to the box: outside it, S, N and H are decisions. A phone's
        // keyboard would cover the conversation, so there the box waits to be tapped.
        autoFocus={!covers}
      />
    </div>
  );
}
