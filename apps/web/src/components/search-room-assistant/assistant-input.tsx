import { useEffect, useRef, useState } from "react";
import { ArrowUp } from "lucide-react";

export function AssistantInput({
  onSend,
  disabled,
  autoFocus = false,
}: {
  onSend: (text: string) => void;
  /** The assistant is still answering: the next question can be written, and waits. */
  disabled: boolean;
  /** Put the cursor here when the box appears. */
  autoFocus?: boolean;
}) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  const canSend = text.trim().length > 0 && !disabled;

  useEffect(() => {
    if (autoFocus) ref.current?.focus();
  }, [autoFocus]);

  // Grow with the text, up to a few lines, then scroll.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [text]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (canSend) {
      onSend(text);
      setText("");
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSubmit(e);
    }
  };

  return (
    <div className="assistant-composer-wrap">
      <form onSubmit={handleSubmit} className="assistant-composer">
        <textarea
          ref={ref}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask about this role or its candidates…"
          aria-label="Ask the assistant"
          rows={1}
        />
        <button type="submit" aria-label="Send" disabled={!canSend} className="assistant-send">
          <ArrowUp size={16} aria-hidden="true" />
        </button>
      </form>
      <p className="assistant-composer-note">The assistant can be wrong. Open the candidate to check the evidence.</p>
    </div>
  );
}
