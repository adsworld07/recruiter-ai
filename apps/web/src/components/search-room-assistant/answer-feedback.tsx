"use client";

import { FormEvent, useEffect, useState } from "react";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { rateAssistantAnswer } from "@/lib/search-room-api";
import { useSetAnswerRating } from "./hooks/use-assistant-chat";
import type { AnswerRating } from "./types";

/**
 * "Helpful" / "Something's wrong" under one of the assistant's answers (chat audit
 * 2.2). "Something's wrong" asks what, optionally, and reaches the Recruiter AI team
 * like "Report a problem". Pressing "Helpful" again takes the rating back.
 */
export function AnswerFeedback({
  hiringGoalId,
  messageId,
  rating: initial = null,
}: {
  hiringGoalId: string;
  messageId: string;
  rating?: AnswerRating;
}) {
  const setShared = useSetAnswerRating();
  const [rating, setRating] = useState<AnswerRating>(initial);
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [sending, setSending] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setRating(initial), [initial]);

  const save = async (next: AnswerRating, why?: string) => {
    setSending(true);
    setError(null);
    try {
      const res = await rateAssistantAnswer(hiringGoalId, messageId, next, why);
      setRating(next);
      setShared(messageId, next);
      setNote(res.message || null);
      setAsking(false);
      setReason("");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not save that. Try again in a moment.");
    } finally {
      setSending(false);
    }
  };

  const submitWrong = (e: FormEvent) => {
    e.preventDefault();
    void save("wrong", reason.trim());
  };

  const muted = { fontSize: "13px", color: "var(--text-2)" } as const;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
      <div style={{ display: "flex", alignItems: "center", gap: "4px" }}>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          aria-pressed={rating === "helpful"}
          disabled={sending}
          onClick={() => void save(rating === "helpful" ? null : "helpful")}
        >
          <ThumbsUp aria-hidden="true" size={14} />
          <span>Helpful</span>
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          aria-pressed={rating === "wrong"}
          aria-expanded={asking}
          disabled={sending || rating === "wrong"}
          onClick={() => {
            setNote(null);
            setAsking(true);
          }}
        >
          <ThumbsDown aria-hidden="true" size={14} />
          <span>Something&apos;s wrong</span>
        </button>
      </div>
      {asking && (
        <form onSubmit={submitWrong} style={{ display: "flex", flexDirection: "column", gap: "6px", maxWidth: "32rem" }}>
          <label htmlFor={`answer-wrong-${messageId}`} style={muted}>
            What&apos;s wrong with this answer? (optional)
          </label>
          <textarea
            id={`answer-wrong-${messageId}`}
            className="form-input"
            rows={2}
            maxLength={2000}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="For example: the resume does mention Python."
          />
          <div style={{ display: "flex", gap: "6px" }}>
            <button type="submit" className="btn btn-primary btn-sm" disabled={sending}>
              Send to the Recruiter AI team
            </button>
            <button type="button" className="btn btn-ghost btn-sm" disabled={sending} onClick={() => setAsking(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {note && (
        <p role="status" style={{ ...muted, margin: 0 }}>
          {note}
        </p>
      )}
      {error && (
        <p role="alert" style={{ ...muted, color: "var(--danger)", margin: 0 }}>
          {error}
        </p>
      )}
    </div>
  );
}
