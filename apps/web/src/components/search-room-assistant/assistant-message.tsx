import { AssistantMessageOut } from "./types";
import { AssistantBlockRenderer } from "./blocks/renderer";
import { AnswerFeedback } from "./answer-feedback";
import { AssistantGlyph } from "@/components/assistant-glyph";
import { AssistantWorkingLine } from "@/components/assistant-working-line";

export function AssistantMessage({
  message,
  hiringGoalId,
  pending = null,
  onSend,
}: {
  message: AssistantMessageOut;
  hiringGoalId?: string;
  /** While this reply is being worked on: what the assistant is doing. */
  pending?: string | null;
  /** Sends a message in this chat, for a choice the assistant offers. */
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
          <div className="chat-user-bubble" style={{ maxWidth: "none" }}>
            {message.content}
          </div>
        ) : (
          // The assistant's turn: its tag, then its words. The working line runs only while the reply is written.
          <div className="assistant-turn">
            <AssistantGlyph />
            <div className="assistant-turn-body">
              <AssistantWorkingLine working={Boolean(pending)} className="assistant-reply-working" />
              {waiting ? (
                <div role="status" aria-live="polite" className="assistant-waiting">
                  {pending}
                </div>
              ) : (
                <div className="assistant-reply">
                  <AssistantBlockRenderer blocks={message.blocks || []} hiringGoalId={hiringGoalId} messageId={rateable ? message.id : null} onSend={onSend} />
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
