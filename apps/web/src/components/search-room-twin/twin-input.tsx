import { useEffect, useRef, useState } from "react";
import { ArrowUp } from "lucide-react";

export function TwinInput({
  onSend,
  disabled,
  autoFocus = false,
}: {
  onSend: (text: string) => void;
  /** The Twin is still answering: the next question can be written, and waits. */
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
    <div className="twin-composer-wrap">
      <form onSubmit={handleSubmit} className="twin-composer">
        <textarea
          ref={ref}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask about this role or its candidates…"
          aria-label="Ask your Twin"
          rows={1}
        />
        {/* The composer's button is Ask your Twin's: ink inside a 2px Twin Light ring (D59). */}
        <button type="submit" aria-label="Send" disabled={!canSend} className="twin-send twin-ask">
          <ArrowUp size={16} aria-hidden="true" />
        </button>
      </form>
      <p className="twin-composer-note">Your Twin can be wrong. Open the candidate to check the evidence.</p>
    </div>
  );
}
