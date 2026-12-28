import { useState } from "react";
import * as api from "@/lib/api";
import { announcePeopleChanged } from "@/lib/messages-events";
import type { ActionConfirmationBlock as ActionConfirmationBlockType } from "../types";
import { inputStyle } from "@/components/journey/message-card";
import { Check, Loader2 } from "lucide-react";

const DECISIONS: Record<string, { verb: string; done: (name: string) => string }> = {
  advance: { verb: "Shortlist", done: (n) => `Shortlisted ${n}.` },
  hold: { verb: "Put on hold:", done: (n) => `Put ${n} on hold.` },
  reject: { verb: "Mark as not progressing (internal only):", done: (n) => `Marked ${n} not progressing. They haven't been told.` },
};

export function ActionConfirmationBlock({
  block,
  hiringGoalId,
  messageId,
  index = 0,
  onActionComplete,
}: {
  block: ActionConfirmationBlockType;
  hiringGoalId: string;
  /** The saved message this card sits in (null until it is saved), and its place in it. */
  messageId?: string | null;
  index?: number;
  onActionComplete?: () => void;
}) {
  const [status, setStatus] = useState<"pending" | "executing" | "success" | "error">(block.outcome === "recorded" ? "success" : "pending");
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const decision = block.action_type === "update_stage" ? DECISIONS[String(block.action_payload.action)] : undefined;
  const asksWhy = block.action_type === "update_stage" && !block.action_payload.reason;

  const handleConfirm = async () => {
    setStatus("executing");
    setError(null);
    try {
      // G-17: records a recruiter decision (G-05 path); nothing is sent to the candidate.
      await api.executeTwinAction(hiringGoalId, {
        candidate_id: block.candidate_id,
        application_id: block.application_id,
        action_type: block.action_type,
        action_payload: asksWhy && reason.trim() ? { ...block.action_payload, reason: reason.trim() } : block.action_payload,
        ...(messageId ? { message_id: messageId, block_index: index } : {}),
      });
      setStatus("success");
      announcePeopleChanged();
      if (onActionComplete) onActionComplete();
    } catch (e: any) {
      setError(e.message);
      setStatus("error");
    }
  };

  const [dismissed, setDismissed] = useState(block.outcome === "dismissed");
  const handleDismiss = () => {
    setDismissed(true);
    // Only remembers the answer; if that fails, the card simply asks again next time.
    if (messageId) api.dismissTwinAction(hiringGoalId, messageId, index).catch(() => {});
  };

  if (dismissed) {
    return (
      <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-tertiary)" }}>
        Not done. Nothing was recorded for {block.candidate_name}.
      </p>
    );
  }

  if (status === "success") {
    return (
      <div style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "14px", color: "var(--color-text-secondary)" }}>
        <Check size={15} style={{ color: "var(--color-success)" }} aria-hidden />
        <span>
          {block.action_type === "add_note"
            ? `Note saved. Your team will find it under Interviews for ${block.candidate_name}.`
            : `${decision?.done(block.candidate_name) ?? `Decision recorded for ${block.candidate_name}.`}${
                block.outcome === "recorded" ? "" : " You can undo it from their page for 72 hours."}`}
        </span>
      </div>
    );
  }

  const verb =
    block.action_type === "add_note"
      ? "Add a note for"
      : decision?.verb ?? "Update";

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "10px",
        padding: "14px 16px",
        background: "var(--color-surface)",
        border: "1px solid var(--color-border)",
        borderRadius: "var(--radius-lg)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "6px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
        <span aria-hidden style={{ width: 6, height: 6, borderRadius: "50%", background: "var(--color-warning)" }} />
        Needs your confirmation
      </div>

      <div style={{ fontSize: "14px", fontWeight: 500, color: "var(--color-text-primary)", lineHeight: 1.45 }}>
        {verb} <strong style={{ fontWeight: 500 }}>{block.candidate_name}</strong>
      </div>
      {block.action_type === "update_stage" && block.action_payload.reason ? (
        <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
          <span style={{ color: "var(--color-text-tertiary)" }}>Reason on record: </span>
          &ldquo;{String(block.action_payload.reason)}&rdquo;
        </p>
      ) : null}
      {asksWhy && (
        <label style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>
          Why? Optional, internal only.
          <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={2000} disabled={status === "executing"} style={{ ...inputStyle, marginTop: "4px" }} />
        </label>
      )}
      {block.action_type === "add_note" && block.action_payload.note ? (
        <div style={{ fontSize: "14px", color: "var(--color-text-primary)", padding: "8px 10px", background: "var(--color-surface-sunken)", borderRadius: "var(--radius-md)" }}>
          {String(block.action_payload.note)}
        </div>
      ) : null}

      <p style={{ margin: 0, fontSize: "13px", lineHeight: 1.5, color: "var(--color-text-tertiary)" }}>
        {block.reasoning}
      </p>

      {status === "error" && error && (
        <p role="alert" style={{ margin: 0, fontSize: "13px", color: "var(--color-danger)" }}>{error}</p>
      )}

      <div style={{ display: "flex", gap: "8px", marginTop: "2px" }}>
        <button type="button" className="btn btn-primary btn-sm" onClick={handleConfirm} disabled={status === "executing" || messageId === null}>
          {status === "executing" ? (
            <>
              <Loader2 size={14} style={{ animation: "spin 1s linear infinite" }} aria-hidden /> Recording…
            </>
          ) : (
            "Confirm"
          )}
        </button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={handleDismiss} disabled={status === "executing"}>
          Not now
        </button>
      </div>
    </div>
  );
}
