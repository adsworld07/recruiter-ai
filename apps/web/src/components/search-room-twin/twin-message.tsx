import { TwinMessageOut } from "./types";
import { TwinBlockRenderer } from "./blocks/renderer";
import { AnswerFeedback } from "./answer-feedback";
import { TwinGlyph } from "@/components/twin-glyph";
import { TwinWorkingLine } from "@/components/twin-working-line";

export function TwinMessage({
  message,
  hiringGoalId,
  pending = null,
  onSend,
}: {
  message: TwinMessageOut;
  hiringGoalId?: string;
  /** While this reply is being worked on: what the Twin is doing. */
  pending?: string | null;
  /** Sends a message in this chat, for a choice the Twin offers. */
  onSend?: (text: string) => void;
}) {
  const isUser = message.role === "user";
  const waiting = !isUser && pending && !(message.blocks && message.blocks.length);
  // Only a finished, saved answer can be rated: the intent arrives with the save.
  const rateable = message.role === "assistant" && !pending && Boolean(message.intent) && Boolean(hiringGoalId);

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: isUser ? "flex-end" : "flex-start",
        width: "100%",
        marginBottom: "8px",
      }}
    >
      <div
        style={{
          maxWidth: isUser ? "85%" : "100%",
          display: "flex",
          flexDirection: "column",
          gap: "12px",
        }}
      >
        {isUser ? (
          <div
            style={{
              background: "var(--color-surface-sunken)",
              padding: "10px 16px",
              borderRadius: "var(--radius-lg)",
              color: "var(--color-text-primary)",
              fontSize: "15px",
              lineHeight: 1.5,
              whiteSpace: "pre-wrap",
            }}
          >
            {message.content}
          </div>
        ) : (
          // The Twin's turn: its glyph in the gutter, ink words (D59). While the reply is
          // being written (`pending`, the real stream), the working line runs above it.
          <div className="twin-turn">
            <TwinGlyph size={16} />
            <div className="twin-turn-body">
              <TwinWorkingLine working={Boolean(pending)} className="twin-reply-working" />
              {waiting ? (
                <div role="status" aria-live="polite" className="twin-waiting">
                  {pending}
                </div>
              ) : (
                <div className="twin-reply">
                  <TwinBlockRenderer blocks={message.blocks || []} hiringGoalId={hiringGoalId} messageId={rateable ? message.id : null} onSend={onSend} />
                </div>
              )}
            </div>
          </div>
        )}
        {rateable && hiringGoalId && (
          <AnswerFeedback hiringGoalId={hiringGoalId} messageId={message.id} rating={message.feedback_rating ?? null} />
        )}
      </div>
    </div>
  );
}
