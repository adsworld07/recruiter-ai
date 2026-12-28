import { useEffect, useRef, useState } from "react";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import { TwinEmptyState } from "./twin-empty-state";
import { TwinInput } from "./twin-input";
import { TwinMessage } from "./twin-message";
import { useTwinChat } from "./hooks/use-twin-chat";
import { Sparkles, X, Plus } from "lucide-react";

export function TwinPanel({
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
  const { state, sendMessage, scrollRef, startNewChat } = useTwinChat(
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
        className="twin-ai-fab twin-ask"
        aria-label="Ask your Twin about this role"
        title="Ask your Twin about this role"
      >
        <span className="twin-ai-fab-sparkle" aria-hidden="true">
          <Sparkles size={16} />
        </span>
        <span className="twin-ai-fab-label">Ask your Twin</span>
      </button>
    );
  }

  return (
    <div
      style={{
        width: "min(420px, 100vw)",
        height: "100dvh",
        position: "fixed",
        right: 0,
        top: 0,
        background: "var(--color-surface)",
        borderLeft: "1px solid var(--border-subtle)",
        display: "flex",
        flexDirection: "column",
        boxShadow: "var(--shadow-xl)",
        zIndex: 100,
        transition: "transform 0.3s ease",
      }}
      ref={sheetRef}
      role={covers ? "dialog" : "complementary"}
      aria-modal={covers ? true : undefined}
      aria-label="Ask your Twin"
    >
      <div
        style={{
          padding: "16px 20px",
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          background: "var(--color-surface)",
          borderBottom: "1px solid var(--border-subtle)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          <div
            style={{
              width: "32px",
              height: "32px",
              borderRadius: "var(--radius-lg)",
              background: "var(--color-ink)",
              color: "var(--white)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              flexShrink: 0,
            }}
          >
            <Sparkles size={16} style={{ color: "var(--color-accent-border)" }} />
          </div>
          <div>
            <h2
              style={{
                fontSize: "15px",
                fontWeight: 500,
                color: "var(--text-primary)",
                margin: 0,
                lineHeight: 1.2,
              }}
            >
              Ask your Twin
            </h2>
            <span
              style={{
                fontSize: "12px",
                color: "var(--text-secondary)",
              }}
            >
              About this role and its candidates
            </span>
          </div>
        </div>

        <div
          style={{
            display: "flex",
            gap: "6px",
            alignItems: "center",
            color: "var(--text-secondary)",
          }}
        >
          <button
            onClick={startNewChat}
            title="Start new conversation"
            aria-label="New chat"
            style={{
              background: "transparent",
              border: "1px solid var(--border-subtle)",
              borderRadius: "var(--radius-md)",
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              gap: "4px",
              padding: "5px 8px",
              fontSize: "12px",
              fontWeight: 500,
              color: "var(--text-secondary)",
              transition: "all 0.15s ease",
            }}
            onMouseOver={(e) => {
              e.currentTarget.style.background = "var(--color-surface-hover)";
              e.currentTarget.style.color = "var(--text-primary)";
            }}
            onMouseOut={(e) => {
              e.currentTarget.style.background = "transparent";
              e.currentTarget.style.color = "var(--text-secondary)";
            }}
          >
            <Plus size={14} />
            <span>New</span>
          </button>
          <button
            onClick={() => setIsOpen(false)}
            title="Close"
            aria-label="Close Twin chat"
            style={{
              background: "transparent",
              border: "none",
              color: "var(--text-secondary)",
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              padding: "6px",
              borderRadius: "var(--radius-md)",
              transition: "all 0.15s ease",
            }}
            onMouseOver={(e) => {
              e.currentTarget.style.background = "var(--color-surface-hover)";
              e.currentTarget.style.color = "var(--text-primary)";
            }}
            onMouseOut={(e) => {
              e.currentTarget.style.background = "transparent";
              e.currentTarget.style.color = "var(--text-secondary)";
            }}
          >
            <X size={18} />
          </button>
        </div>
      </div>

      <div
        ref={scrollRef}
        tabIndex={0}
        role="log"
        aria-label="Conversation with your Twin"
        style={{
          flex: 1,
          overflowY: "auto",
          padding: "20px 16px",
          display: "flex",
          flexDirection: "column",
          gap: "20px",
          background: "var(--bg-root)",
        }}
      >
        {state.isHydrating ? (
          <div
            style={{
              display: "flex",
              justifyContent: "center",
              alignItems: "center",
              height: "100%",
              color: "var(--text-secondary)",
              fontSize: "14px",
            }}
          >
            Loading conversation...
          </div>
        ) : state.messages.length === 0 ? (
          <TwinEmptyState onSuggest={sendMessage} hasCandidates={hasCandidates} />
        ) : (
          state.messages.map((msg, i) => (
            <TwinMessage
                  key={msg.id}
                  message={msg}
                  hiringGoalId={hiringGoalId}
                  pending={state.isStreaming && i === state.messages.length - 1 ? state.progress || "Working on it…" : null}
                  onSend={sendMessage}
                />
          ))
        )}
      </div>

      <TwinInput
        onSend={sendMessage}
        disabled={state.isStreaming || state.isHydrating}
        // The cursor goes to the box: outside it, S, N and H are decisions. A phone's
        // keyboard would cover the conversation, so there the box waits to be tapped.
        autoFocus={!covers}
      />
    </div>
  );
}
